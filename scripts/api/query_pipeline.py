"""Query pipeline — the exact execution order per §7.2.

Steps (each must complete before the next):
  1. PHI gate on user question
  2. Retrieve evidence chunks from FAISS (clean-only)
  3. PHI gate on evidence chunks
  4. Compute ALLOWED_VARIABLES from registry + evidence
  5. Call LLM using the Prompt Pack
  6. Parse JSON result
  7. Validate variables_used and suggestion variables against ALLOWED_VARIABLES
  8. Compute variable warnings deterministically
  9. Return response
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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


def _parse_llm_json(raw: str) -> dict[str, Any]:
    """Extract JSON from LLM response (handles markdown fences)."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        if text.endswith("```"):
            text = text[:-3]
        # strip optional json lang tag
        if text.startswith("json"):
            text = text[4:]
    return json.loads(text.strip())


def _validate_variables(
    vars_list: list[str],
    allowed: set[str],
) -> list[str]:
    """Filter to only registry-confirmed variables."""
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
    """Execute the full query pipeline per §7.2.

    Args:
        question: Raw user question.
        index_dir: Path to FAISS index directory (clean zone).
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

    # ── Step 2: Retrieve evidence from FAISS ──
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

    # ── Step 6: Parse JSON result ──
    try:
        parsed = _parse_llm_json(raw_response)
    except (json.JSONDecodeError, ValueError):
        logger.error("LLM returned unparseable response (len=%d)", len(raw_response))
        return QueryResponse(
            answer_markdown=raw_response,
            warnings=["LLM response was not valid JSON; raw text returned."],
        )

    # ── Step 7: Validate variables against ALLOWED_VARIABLES ──
    raw_vars = parsed.get("variables_used", [])
    validated_vars = _validate_variables(raw_vars, allowed)
    rejected_vars = set(raw_vars) - allowed
    if rejected_vars:
        logger.warning("LLM hallucinated variables: %s", rejected_vars)

    raw_suggestions = parsed.get("plot_table_suggestions", [])
    suggestions: list[PlotTableSuggestion] = []
    for s in raw_suggestions:
        valid_vars = _validate_variables(s.get("variables", []), allowed)
        if valid_vars:
            suggestions.append(
                PlotTableSuggestion(
                    type=s.get("type", "table"),
                    variables=valid_vars,
                    description=s.get("description", ""),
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
    raw_citations = parsed.get("citations", [])
    valid_chunk_ids = {c.chunk_id for c in evidence.chunks}
    citations = [
        Citation(chunk_id=c["chunk_id"], reason=c.get("reason", ""))
        for c in raw_citations
        if c.get("chunk_id") in valid_chunk_ids
    ]

    # ── Step 9: Return response ──
    warnings: list[str] = []
    if rejected_vars:
        warnings.append(f"Removed hallucinated variables: {', '.join(sorted(rejected_vars))}")

    return QueryResponse(
        answer_markdown=parsed.get("answer", raw_response),
        citations=citations,
        variables_used=validated_vars,
        variable_warnings=var_warnings,
        plot_table_suggestions=suggestions,
        warnings=warnings,
    )
