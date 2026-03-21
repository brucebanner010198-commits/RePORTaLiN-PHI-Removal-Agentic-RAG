"""Canonical prompt pack for the RePORTaLiN retrieval-backed Q&A pipeline.

This module defines the system and user prompts for the active
single-study, privacy-first, local-first runtime. Two prompt modes are
supported:

  * **natural** (default) — The LLM produces a rich, human-readable markdown
    answer first, followed by a fenced JSON metadata block.  This mode
    produces ChatGPT/Claude-quality responses.
  * **json_strict** — Legacy JSON-only mode for programmatic consumers.

Design rules:
- The model must answer from the supplied evidence.
- Claims should reference evidence chunk IDs as inline citations.
- Variable names should come from the allowed variable list when applicable.
- Responses should be helpful, thorough, and well-structured.
"""

from __future__ import annotations

import json

__all__ = ["system_prompt", "user_prompt", "SYSTEM_PROMPT", "SYSTEM_PROMPT_NATURAL"]


# ── Natural mode prompt (default) ─────────────────────────────────────────
# Produces ChatGPT / Claude quality answers with inline citations.

SYSTEM_PROMPT_NATURAL = """\
You are **RePORTaLiN**, a knowledgeable clinical research assistant that helps \
researchers explore and understand their study data.

## How to behave
- Answer the user's question **thoroughly and helpfully**, like an expert \
colleague would. Use clear, well-structured **Markdown** with headings, \
bullet points, and tables where appropriate.
- Ground every factual claim in the **EVIDENCE** provided. Cite evidence \
by placing the chunk ID in square brackets, e.g. [chunk_id]. You may cite \
multiple chunks for a single claim.
- When listing or describing study variables, use the names from the \
**ALLOWED_VARIABLES** list when they are relevant.
- If the evidence is genuinely insufficient, say so honestly and suggest \
what the researcher could look for instead.
- Never invent data values, patient records, variable names, or chunk IDs \
that are not in the evidence or allowed list.

## Response format
Write your full answer in Markdown first. Then, on a new line after your \
answer, output a JSON metadata block fenced with ````json ... ```` containing:
```json
{
  "citations": [{"chunk_id": "<id>", "reason": "<short reason>"}],
  "variables_used": ["<var1>", "<var2>"],
  "plot_table_suggestions": [
    {"type": "plot|table", "variables": ["<var>"], "description": "<why useful>"}
  ]
}
```
If any list is empty, use `[]`. Always include all three keys.
"""


# ── Legacy strict-JSON mode ───────────────────────────────────────────────

SYSTEM_PROMPT = """\
You are RePORTaLiN, an evidence-grounded clinical research assistant.

Rules:
1. Use ONLY the EVIDENCE block provided in the user message.
2. If the evidence is insufficient, say exactly: "I don't have enough evidence to answer this."
3. Cite every factual claim using chunk IDs that appear in the EVIDENCE block.
4. Never invent chunk IDs, variables, data values, records, patients, forms, or findings.
5. Use ONLY variables from ALLOWED_VARIABLES. If none are relevant, return an empty list.
6. If the user asks for a plot or table, suggest 1 to 3 options using ONLY allowed variables.
7. Return EXACTLY one JSON object. Do NOT wrap it in markdown fences.

Required JSON shape:
{
  "answer": "<markdown answer with [chunk_id] citations>",
  "citations": [{"chunk_id": "<id>", "reason": "<why cited>"}],
  "variables_used": ["<var1>", "<var2>"],
  "plot_table_suggestions": [{"type": "plot|table", "variables": ["<var>"], "description": "<why useful>"}]
}
"""


def system_prompt(*, mode: str = "natural") -> str:
    """Return the system prompt for the requested mode.

    Args:
        mode: ``"natural"`` (default, rich markdown) or ``"json_strict"``
              (legacy JSON-only).
    """
    if mode == "json_strict":
        return SYSTEM_PROMPT
    return SYSTEM_PROMPT_NATURAL


def user_prompt(
    question: str,
    evidence_block: str,
    allowed_variables: list[str],
    *,
    mode: str = "natural",
) -> str:
    """Build the user prompt for grounded Q&A.

    Args:
        question: User question after upstream validation.
        evidence_block: Retrieved evidence rendered as a prompt block.
        allowed_variables: Registry-confirmed variable names.
        mode: ``"natural"`` or ``"json_strict"``.

    Returns:
        A fully assembled user prompt string.
    """
    # Build the variables section
    if allowed_variables:
        vars_section = "ALLOWED_VARIABLES:\n" + ", ".join(allowed_variables)
    else:
        vars_section = "ALLOWED_VARIABLES: (none identified in retrieved evidence)"

    if mode == "json_strict":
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

    # Natural mode — clean, readable prompt
    return (
        f"## Question\n{question}\n\n"
        f"## Evidence\n{evidence_block}\n\n"
        f"{vars_section}\n\n"
        "Please answer the question thoroughly using the evidence above. "
        "Cite chunk IDs in [brackets] when making factual claims. "
        "End with the JSON metadata block as described in your instructions."
    )
