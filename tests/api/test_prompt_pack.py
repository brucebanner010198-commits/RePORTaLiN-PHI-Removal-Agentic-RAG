"""Prompt-pack tests for the active RePORTaLiN prompt contract.

These tests verify that:
- The natural (default) system prompt produces markdown-first responses.
- The json_strict mode preserves the legacy JSON-only contract.
- The user prompt assembles evidence and variables correctly in both modes.
"""

from __future__ import annotations

import json

from scripts.llm.prompt_pack import (
    SYSTEM_PROMPT,
    SYSTEM_PROMPT_NATURAL,
    system_prompt,
    user_prompt,
)


class TestPromptPack:
    # ── Natural mode (default) ────────────────────────────────────────────

    def test_system_prompt_default_is_natural(self) -> None:
        prompt = system_prompt()
        assert prompt == SYSTEM_PROMPT_NATURAL

    def test_natural_prompt_non_empty(self) -> None:
        prompt = system_prompt(mode="natural")
        assert len(prompt) > 100

    def test_natural_prompt_mentions_evidence_and_variables(self) -> None:
        prompt = system_prompt(mode="natural")
        assert "EVIDENCE" in prompt
        assert "ALLOWED_VARIABLES" in prompt

    def test_natural_prompt_mentions_markdown_and_json(self) -> None:
        prompt = system_prompt(mode="natural")
        assert "Markdown" in prompt
        assert "json" in prompt.lower()

    def test_natural_user_prompt_contains_evidence(self) -> None:
        prompt = user_prompt("What is AGE?", "chunk text here", ["AGE", "SEX"])
        assert "chunk text here" in prompt

    def test_natural_user_prompt_contains_question(self) -> None:
        prompt = user_prompt("What is TB?", "ev", [])
        assert "What is TB?" in prompt

    def test_natural_user_prompt_lists_allowed_variables(self) -> None:
        prompt = user_prompt("Q?", "evidence", ["AGE", "SEX"])
        assert "AGE" in prompt
        assert "SEX" in prompt

    # ── JSON-strict mode (legacy) ─────────────────────────────────────────

    def test_json_strict_system_prompt(self) -> None:
        prompt = system_prompt(mode="json_strict")
        assert prompt == SYSTEM_PROMPT
        assert "JSON" in prompt

    def test_json_strict_user_prompt_contains_request_payload(self) -> None:
        prompt = user_prompt("Q?", "evidence", ["AGE"], mode="json_strict")
        assert "REQUEST:\n" in prompt
        assert '"question": "Q?"' in prompt

    def test_json_strict_user_prompt_serializes_variables(self) -> None:
        prompt = user_prompt("Q?", "evidence", ["AGE", "SEX"], mode="json_strict")
        assert '"allowed_variables": ["AGE", "SEX"]' in prompt

    def test_json_strict_user_prompt_valid_json_payload(self) -> None:
        prompt = user_prompt("Q?", "evidence", ["AGE"], mode="json_strict")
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
