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
  6. Parse structured JSON output from the LLM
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
    """Validated top-level LLM response payload."""

    model_config = ConfigDict(extra="ignore")

    answer: str
    variables_used: list[str] = Field(default_factory=list)
    plot_table_suggestions: list[_LLMSuggestionPayload] = Field(default_factory=list)
    citations: list[_LLMCitationPayload] = Field(default_factory=list)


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
    top_k: int = 5,
    presidio: bool = False,
) -> QueryResponse:
    """Execute the canonical retrieval-backed query pipeline.

    Args:
        question: Raw user question.
        index_dir: Path to index directory (clean zone).
        registry_path: Path to variables.jsonl or its directory.
        llm_generate: Callable that takes (system_prompt, user_prompt) and returns str.
        top_k: Number of evidence chunks to retrieve.
        presidio: Enable Presidio in PHI gate (default False for speed).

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
            answer_markdown="I don't have enough evidence to answer this question.",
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
    sys_p = system_prompt()
    usr_p = user_prompt(question, evidence.to_prompt_block(), sorted(allowed))
    raw_response: str = llm_generate(sys_p, usr_p)
    if not isinstance(raw_response, str):
        logger.error("LLM generator returned non-string response: %s", type(raw_response).__name__)
        return QueryResponse(
            answer_markdown="⚠️ LLM returned an invalid response type.",
            warnings=["LLM response was not a string."],
        )

    # ── Step 6: Parse JSON result ──
    try:
        parsed = _parse_llm_json(raw_response)
    except (ValidationError, ValueError, TypeError):
        logger.error("LLM returned unparseable response (len=%d)", len(raw_response))
        return QueryResponse(
            answer_markdown=raw_response,
            warnings=["LLM response was not valid JSON; raw text returned."],
        )

    # ── Step 7: Validate variables against ALLOWED_VARIABLES ──
    raw_vars = parsed.variables_used
    validated_vars = _validate_variables(raw_vars, allowed)
    rejected_vars = set(raw_vars) - allowed

    if rejected_vars:
        logger.warning("LLM hallucinated variables: %s", rejected_vars)

    raw_suggestions = parsed.plot_table_suggestions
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

    # Build citations
    raw_citations = parsed.citations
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
        answer_markdown=parsed.answer,
        citations=citations,
        variables_used=validated_vars,
        variable_warnings=var_warnings,
        plot_table_suggestions=suggestions,
        warnings=warnings,
    )
