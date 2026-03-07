"""LLM prompt templates for RePORTaLiN Q&A pipeline.

Phase 7 (main.instructions.md §7):
  * System prompt constrains the LLM to evidence-only answers.
  * User prompt injects EVIDENCE block + ALLOWED_VARIABLES.
  * Output must be parseable JSON with citations and variables_used.
"""

from __future__ import annotations

__all__ = ["system_prompt", "user_prompt"]

SYSTEM_PROMPT = """\
You are RePORTaLiN, an evidence-grounded clinical research assistant.

RULES (non-negotiable):
1. Answer ONLY from the EVIDENCE block provided. If evidence is insufficient, say "I don't have enough evidence to answer this."
2. Cite every claim using [chunk_id] from the evidence.
3. Reference ONLY variables from the ALLOWED_VARIABLES list. Never invent variable names.
4. If the user asks for a plot or table, suggest 1–3 using ONLY allowed variables. Format as {"type": "plot"|"table", "variables": [...], "description": "..."}.
5. Respond in JSON with this exact schema:
{
  "answer": "<markdown answer with [chunk_id] citations>",
  "citations": [{"chunk_id": "<id>", "reason": "<why cited>"}],
  "variables_used": ["<var1>", "<var2>"],
  "plot_table_suggestions": [{"type": "plot|table", "variables": [...], "description": "..."}]
}
6. Do NOT hallucinate variables, data values, or citations.
"""


def system_prompt() -> str:
    """Return the system prompt for the LLM."""
    return SYSTEM_PROMPT


def user_prompt(
    question: str,
    evidence_block: str,
    allowed_variables: list[str],
) -> str:
    """Build the user prompt with evidence + allowed variables.

    Args:
        question: User question (already PHI-gated).
        evidence_block: Formatted evidence from EvidenceBlock.to_prompt_block().
        allowed_variables: Registry-confirmed variable names from evidence.

    Returns:
        Formatted user prompt string.
    """
    vars_str = ", ".join(allowed_variables) if allowed_variables else "(none detected)"
    return (
        f"EVIDENCE:\n{evidence_block}\n\n"
        f"ALLOWED_VARIABLES: {vars_str}\n\n"
        f"QUESTION: {question}\n\n"
        "Respond with the JSON schema described in your instructions."
    )
