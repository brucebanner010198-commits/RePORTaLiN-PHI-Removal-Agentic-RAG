"""Prompt-pack tests for the active RePORTaLiN JSON-only prompt contract.

These tests verify that the system prompt explicitly requires JSON output and
that the user prompt serializes question, evidence, and allowed variables in
its current structured form.

Why this shape is correct:
- OpenAI recommends Structured Outputs over plain JSON mode when possible.
- If JSON mode is used, the prompt must explicitly instruct the model to output JSON.
- The tests should match the live prompt contract, not the retired Phase 7 text format.
"""

from __future__ import annotations

import json

from scripts.llm.prompt_pack import SYSTEM_PROMPT, system_prompt, user_prompt


class TestPromptPack:
    def test_system_prompt_non_empty(self) -> None:
        prompt = system_prompt()
        assert len(prompt) > 100
        assert prompt == SYSTEM_PROMPT

    def test_system_prompt_requires_json(self) -> None:
        prompt = system_prompt()
        assert "JSON" in prompt
        assert "Return EXACTLY one JSON object" in prompt
        assert "answer" in prompt
        assert "citations" in prompt
        assert "variables_used" in prompt
        assert "plot_table_suggestions" in prompt

    def test_system_prompt_mentions_evidence_and_allowed_variables(self) -> None:
        prompt = system_prompt()
        assert "EVIDENCE" in prompt
        assert "ALLOWED_VARIABLES" in prompt

    def test_user_prompt_contains_evidence_block(self) -> None:
        prompt = user_prompt("What is AGE?", "[chunk_id=abc123] chunk text", ["AGE", "SEX"])
        assert "EVIDENCE:\n" in prompt
        assert "[chunk_id=abc123] chunk text" in prompt

    def test_user_prompt_contains_question_in_request_payload(self) -> None:
        prompt = user_prompt("What is TB?", "ev", [])
        assert '"question": "What is TB?"' in prompt

    def test_user_prompt_serializes_allowed_variables_as_json(self) -> None:
        prompt = user_prompt("Q?", "evidence", ["AGE", "SEX"])
        assert '"allowed_variables": ["AGE", "SEX"]' in prompt

    def test_user_prompt_handles_empty_allowed_variables(self) -> None:
        prompt = user_prompt("Q?", "evidence", [])
        assert '"allowed_variables": []' in prompt

    def test_user_prompt_contains_valid_json_request_payload(self) -> None:
        prompt = user_prompt("Q?", "evidence", ["AGE"])
        request_prefix = "REQUEST:\n"
        request_suffix = "\n\nReturn exactly one JSON object that follows the system instructions."
        assert request_prefix in prompt
        assert prompt.endswith(request_suffix)

        payload_text = prompt.split(request_prefix, maxsplit=1)[1]
        payload_text = payload_text[: -len(request_suffix)]
        payload = json.loads(payload_text)

        assert payload["question"] == "Q?"
        assert payload["allowed_variables"] == ["AGE"]
        assert payload["response_rules"]["json_only"] is True
        assert payload["response_rules"]["no_markdown_fences"] is True
        assert payload["response_rules"]["all_keys_required"] is True
        assert payload["response_rules"]["no_extra_keys"] is True
