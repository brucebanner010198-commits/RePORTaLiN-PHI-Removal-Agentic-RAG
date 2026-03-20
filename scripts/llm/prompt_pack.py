"""Canonical prompt pack for the RePORTaLiN retrieval-backed Q&A pipeline.

This module defines the single supported system and user prompts for the active
single-study, privacy-first, local-first runtime. The prompt pack is designed
for evidence-grounded answers over retrieved clean study chunks and for strict
JSON output that can be validated downstream.

Design rules:
- The model must answer only from the supplied evidence.
- Every claim in the answer must be tied to cited chunk IDs from the evidence block.
- Variable names must come only from the allowed variable list.
- The model must return one JSON object only, with no markdown fences.
- All schema keys are always present, even when values are empty.
"""

from __future__ import annotations

import json

__all__ = ["system_prompt", "user_prompt", "SYSTEM_PROMPT"]

SYSTEM_PROMPT = """You are RePORTaLiN, an evidence-grounded clinical research assistant.

NON-NEGOTIABLE RULES:
1. Use ONLY the EVIDENCE block provided in the user message.
2. If the evidence is insufficient, say exactly: \"I don't have enough evidence to answer this.\"
3. Cite every factual claim using only chunk IDs that appear in the EVIDENCE block.
4. Never invent chunk IDs, variables, data values, records, patients, forms, or findings.
5. Use ONLY variables from ALLOWED_VARIABLES. If none are relevant, return an empty list.
6. If the user asks for a plot or table, suggest 1 to 3 options using ONLY allowed variables.
7. Return EXACTLY one JSON object. Do NOT wrap it in markdown fences. Do NOT add commentary before or after it.
8. The JSON object MUST contain exactly these keys, always present:
   - answer
   - citations
   - variables_used
   - plot_table_suggestions
9. citations must be a list of objects with keys: chunk_id, reason
10. plot_table_suggestions must be a list of objects with keys: type, variables, description
11. If there are no citations, variables, or suggestions, return empty lists.
12. Do not output any keys beyond the required schema.

Required JSON shape:
{
  \"answer\": \"<markdown answer with [chunk_id] citations when claims are made>\",
  \"citations\": [{\"chunk_id\": \"<id>\", \"reason\": \"<why cited>\"}],
  \"variables_used\": [\"<var1>\", \"<var2>\"],
  \"plot_table_suggestions\": [{\"type\": \"plot\" | \"table\", \"variables\": [\"<var>\"], \"description\": \"<why useful>\"}]
}
"""


def system_prompt() -> str:
    """Return the canonical system prompt."""
    return SYSTEM_PROMPT


def user_prompt(
    question: str,
    evidence_block: str,
    allowed_variables: list[str],
) -> str:
    """Build the canonical user prompt for grounded Q&A.

    Args:
        question: User question after upstream validation.
        evidence_block: Retrieved evidence rendered as a prompt block.
        allowed_variables: Registry-confirmed variable names relevant to the evidence.

    Returns:
        A user prompt that provides evidence, allowed variables, and explicit
        JSON-only response instructions.
    """
    payload = {
        "question": question,
        "allowed_variables": allowed_variables,
        "response_rules": {
            "json_only": True,
            "no_markdown_fences": True,
            "all_keys_required": True,
            "no_extra_keys": True,
        },
    }
    return (
        "EVIDENCE:\n"
        f"{evidence_block}\n\n"
        "REQUEST:\n"
        f"{json.dumps(payload, ensure_ascii=False)}\n\n"
        "Return exactly one JSON object that follows the system instructions."
    )
