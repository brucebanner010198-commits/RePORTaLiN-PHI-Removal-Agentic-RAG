"""Canonical retrieval-backed query pipeline for RePORTaLiN.

This module executes the active chat/query flow for the single-study,
privacy-first, local-first system. It is the only supported runtime path for
turning a user question into a grounded answer over clean study evidence.

Execution order:
  1. PHI gate on the user question
  2. Retrieve clean evidence chunks from the study index
  3. PHI gate on retrieved evidence
  4. Compute allowed variables from registry + retrieved evidence
  5. Build prompt-pack inputs and call the selected LLM
  6. Parse the LLM response (natural markdown + JSON metadata)
  7. Reject hallucinated variables and invalid suggestion variables
  8. Compute variable warnings deterministically from matched registry entries
  9. Return the final response object

Design rules:
  - Retrieval is authoritative for evidence.
  - Registry matching is authoritative for variable access.
  - The LLM may explain and summarize, but it does not decide truth.
  - Raw study data and keyvault artifacts are outside this path.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from scripts.api.models import (
    Citation,
    PlotTableSuggestion,
    QueryResponse,
    VariableWarning,
)
from scripts.llm.prompt_pack import system_prompt, user_prompt
from scripts.rag.evidence_retriever import EvidenceBlock, retrieve_evidence
from scripts.security.phi_gate import PHIGateResult, phi_gate_check
from scripts.utils import logging_system as log
from scripts.variables.variable_matcher import (
    MatchedVariable,
    load_registry,
    match_variables,
)

__all__ = ["execute_query"]

logger = log.get_logger(__name__)

MAX_LLM_RESPONSE_CHARS = 200_000
"""Hard upper bound for raw LLM JSON payload size before parsing."""

# Rough chars-per-token estimate for budget calculations.
# Conservative (3.5 chars/token) to avoid overflowing the context window.
_CHARS_PER_TOKEN = 3.5
# Default max prompt budget in characters.  Computed from config/config.yaml
# context_window (default 16384 tokens) minus response headroom (max_tokens 2048).
_DEFAULT_MAX_PROMPT_CHARS = int((16384 - 2048) * _CHARS_PER_TOKEN)


class _LLMCitationPayload(BaseModel):
    """Validated citation item emitted by the LLM."""

    model_config = ConfigDict(extra="ignore")

    chunk_id: str
    reason: str = ""


class _LLMSuggestionPayload(BaseModel):
    """Validated plot/table suggestion emitted by the LLM."""

    model_config = ConfigDict(extra="ignore")

    type: str = "table"
    variables: list[str] = Field(default_factory=list)
    description: str = ""


class _LLMResponsePayload(BaseModel):
    """Validated top-level LLM response payload (legacy JSON-strict mode)."""

    model_config = ConfigDict(extra="ignore")

    answer: str
    variables_used: list[str] = Field(default_factory=list)
    plot_table_suggestions: list[_LLMSuggestionPayload] = Field(default_factory=list)
    citations: list[_LLMCitationPayload] = Field(default_factory=list)


class _NaturalMetadata(BaseModel):
    """Validated metadata block from natural-mode responses."""

    model_config = ConfigDict(extra="ignore")

    citations: list[_LLMCitationPayload] = Field(default_factory=list)
    variables_used: list[str] = Field(default_factory=list)
    plot_table_suggestions: list[_LLMSuggestionPayload] = Field(default_factory=list)


def _strip_markdown_fences(raw: str) -> str:
    """Remove optional markdown fences from an LLM response."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        if text.endswith("```"):
            text = text[:-3]
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


def _truncate_evidence_to_budget(
    evidence_block: str,
    system_p: str,
    user_overhead: str,
    *,
    max_prompt_chars: int = _DEFAULT_MAX_PROMPT_CHARS,
) -> str:
    """Truncate *evidence_block* so the total prompt fits within the token budget."""
    overhead = len(system_p) + len(user_overhead)
    budget = max_prompt_chars - overhead
    if budget < 500:
        budget = 500
    if len(evidence_block) <= budget:
        return evidence_block
    logger.warning(
        "Evidence (%d chars) exceeds prompt budget (%d chars) — truncating",
        len(evidence_block),
        budget,
    )
    truncated = evidence_block[:budget]
    last_double_newline = truncated.rfind("\n\n")
    if last_double_newline > budget // 2:
        truncated = truncated[:last_double_newline]
    return truncated + "\n\n[... additional evidence truncated to fit context window ...]"


# ---------------------------------------------------------------------------
# Response parsing — supports both natural and JSON-strict modes
# ---------------------------------------------------------------------------

# Regex to find the last ```json ... ``` block in a response
_JSON_FENCE_RE = re.compile(
    r"```json\s*\n(.*?)```",
    re.DOTALL,
)


def _parse_natural_response(
    raw: str,
) -> tuple[str, _NaturalMetadata]:
    """Parse a natural-mode response into markdown answer + metadata.

    The LLM writes a markdown answer followed by a fenced JSON block.
    If no JSON block is found, we still return the full text as the answer
    with empty metadata — this ensures robustness.
    """
    raw = raw.strip()

    # Find the last ```json ... ``` block
    matches = list(_JSON_FENCE_RE.finditer(raw))
    if matches:
        last_match = matches[-1]
        json_text = last_match.group(1).strip()
        # Everything before the JSON fence is the answer
        answer_md = raw[: last_match.start()].strip()
        if not answer_md:
            # Edge case: JSON was at the start
            answer_md = raw[last_match.end() :].strip()

        try:
            meta = _NaturalMetadata.model_validate_json(json_text)
            return answer_md, meta
        except (ValidationError, ValueError, json.JSONDecodeError):
            logger.warning("JSON metadata block found but could not be parsed")

    # No valid JSON fence — try to extract inline citations from [chunk_id] refs
    inline_citations = _extract_inline_citations(raw)
    meta = _NaturalMetadata(citations=inline_citations)
    return raw, meta


def _extract_inline_citations(text: str) -> list[_LLMCitationPayload]:
    """Extract [chunk_id] style inline citations from markdown text."""
    # Match patterns like [chunk_id_here] but not markdown links [text](url)
    pattern = re.compile(r"\[([a-zA-Z0-9_\-:.]+)\](?!\()")
    seen: set[str] = set()
    citations: list[_LLMCitationPayload] = []
    for match in pattern.finditer(text):
        chunk_id = match.group(1)
        # Skip common markdown-like false positives
        if chunk_id.lower() in {"image", "link", "note", "warning", "tip", "info"}:
            continue
        if chunk_id not in seen:
            seen.add(chunk_id)
            citations.append(_LLMCitationPayload(chunk_id=chunk_id, reason="Referenced in answer"))
    return citations


def _parse_llm_json(raw: str) -> _LLMResponsePayload:
    """Validate the LLM JSON payload after removing optional markdown fences."""
    text = _strip_markdown_fences(raw)
    if len(text) > MAX_LLM_RESPONSE_CHARS:
        raise ValueError("LLM response JSON exceeds maximum allowed size")
    return _LLMResponsePayload.model_validate_json(text)


def _validate_variables(
    vars_list: list[str],
    allowed: set[str],
) -> list[str]:
    """Filter a variable list to registry-confirmed allowed variables only."""
    return [v for v in vars_list if v in allowed]


def execute_query(
    question: str,
    index_dir: str | Path,
    registry_path: str | Path,
    llm_generate: Any,  # callable(system: str, user: str) -> str
    *,
    top_k: int = 15,
    presidio: bool = False,
    prompt_mode: str = "natural",
) -> QueryResponse:
    """Execute the canonical retrieval-backed query pipeline.

    Args:
        question: Raw user question.
        index_dir: Path to index directory (clean zone).
        registry_path: Path to variables.jsonl or its directory.
        llm_generate: Callable that takes (system_prompt, user_prompt) and returns str.
        top_k: Number of evidence chunks to retrieve (default 15).
        presidio: Enable Presidio in PHI gate (default False for speed).
        prompt_mode: ``"natural"`` (rich markdown, default) or ``"json_strict"``
                     (legacy JSON-only).

    Returns:
        :class:`QueryResponse` with answer, citations, variables, warnings.
    """
    # ── Step 1: PHI gate on user question ──
    gate_q: PHIGateResult = phi_gate_check(question, presidio=presidio)
    if gate_q.blocked:
        logger.warning("PHI gate blocked query: findings=%s", gate_q.findings)
        return QueryResponse(
            answer_markdown="⚠️ Your question was blocked by the PHI safety gate.",
            warnings=[f"PHI detected in question: {', '.join(gate_q.findings)}"],
        )

    # ── Step 2: Retrieve evidence ──
    evidence: EvidenceBlock = retrieve_evidence(question, index_dir, top_k=top_k)
    if not evidence.chunks:
        return QueryResponse(
            answer_markdown="I don't have enough evidence to answer this question. "
            "This could mean the study index hasn't been built yet, or the "
            "question is outside the scope of the indexed study data.",
            warnings=["No evidence chunks retrieved from index."],
        )

    # ── Step 3: PHI gate on evidence chunks ──
    gate_e: PHIGateResult = phi_gate_check(evidence.texts, presidio=presidio)
    if gate_e.blocked:
        logger.warning("PHI gate blocked evidence: findings=%s", gate_e.findings)
        return QueryResponse(
            answer_markdown="⚠️ Retrieved evidence was blocked by the PHI safety gate.",
            warnings=[f"PHI detected in evidence: {', '.join(gate_e.findings)}"],
        )

    # ── Step 4: Compute ALLOWED_VARIABLES ──
    registry = load_registry(registry_path)
    matched: list[MatchedVariable] = match_variables(evidence.texts, registry)
    allowed: set[str] = {m.name for m in matched}

    # ── Step 5: Call LLM ──
    sys_p = system_prompt(mode=prompt_mode)
    evidence_text = evidence.to_prompt_block()
    # Build a user prompt skeleton to measure overhead, then truncate evidence
    usr_skeleton = user_prompt(question, "", sorted(allowed), mode=prompt_mode)
    evidence_text = _truncate_evidence_to_budget(evidence_text, sys_p, usr_skeleton)
    usr_p = user_prompt(question, evidence_text, sorted(allowed), mode=prompt_mode)

    raw_response: str = llm_generate(sys_p, usr_p)
    if not isinstance(raw_response, str):
        logger.error("LLM generator returned non-string response: %s", type(raw_response).__name__)
        return QueryResponse(
            answer_markdown="⚠️ LLM returned an invalid response type.",
            warnings=["LLM response was not a string."],
        )

    # ── Step 6: Parse response ──
    if prompt_mode == "natural":
        answer_text, metadata = _parse_natural_response(raw_response)
        raw_vars = metadata.variables_used
        raw_citations = metadata.citations
        raw_suggestions = metadata.plot_table_suggestions
    else:
        # Legacy JSON-strict parsing
        try:
            parsed = _parse_llm_json(raw_response)
        except (ValidationError, ValueError, TypeError):
            logger.error("LLM returned unparseable JSON response (len=%d)", len(raw_response))
            # Graceful fallback: treat raw response as the answer
            answer_text = raw_response
            raw_vars = []
            raw_citations = list(_extract_inline_citations(raw_response))
            raw_suggestions = []
        else:
            answer_text = parsed.answer
            raw_vars = parsed.variables_used
            raw_citations = parsed.citations
            raw_suggestions = parsed.plot_table_suggestions

    # ── Step 7: Validate variables against ALLOWED_VARIABLES ──
    validated_vars = _validate_variables(raw_vars, allowed)
    rejected_vars = set(raw_vars) - allowed

    if rejected_vars:
        logger.warning("LLM hallucinated variables: %s", rejected_vars)

    suggestions: list[PlotTableSuggestion] = []
    rejected_suggestion_vars: set[str] = set()
    for s in raw_suggestions:
        original_vars = s.variables
        valid_vars = _validate_variables(original_vars, allowed)
        rejected_suggestion_vars.update(v for v in original_vars if v not in allowed)
        if valid_vars:
            suggestions.append(
                PlotTableSuggestion(
                    type=s.type,
                    variables=valid_vars,
                    description=s.description,
                )
            )

    # ── Step 8: Compute variable warnings deterministically ──
    matched_by_name = {m.name: m for m in matched}
    var_warnings: list[VariableWarning] = []
    for v in validated_vars:
        m = matched_by_name.get(v)
        if m and m.warnings:
            var_warnings.append(VariableWarning(variable=v, warnings=list(m.warnings)))

    # Build validated citations
    valid_chunk_ids = {c.chunk_id for c in evidence.chunks}
    citations: list[Citation] = []
    for c in raw_citations:
        if c.chunk_id in valid_chunk_ids:
            citations.append(Citation(chunk_id=c.chunk_id, reason=c.reason))

    # ── Step 9: Return response ──
    warnings: list[str] = []
    if rejected_vars:
        warnings.append(f"Removed hallucinated variables: {', '.join(sorted(rejected_vars))}")
    if rejected_suggestion_vars:
        warnings.append(
            f"Removed hallucinated suggestion variables: {', '.join(sorted(rejected_suggestion_vars))}"
        )

    return QueryResponse(
        answer_markdown=answer_text,
        citations=citations,
        variables_used=validated_vars,
        variable_warnings=var_warnings,
        plot_table_suggestions=suggestions,
        warnings=warnings,
    )
