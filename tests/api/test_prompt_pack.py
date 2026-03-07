"""Tests for LLM prompt pack (Phase 7)."""

from __future__ import annotations

from scripts.llm.prompt_pack import system_prompt, user_prompt


class TestPromptPack:
    def test_system_prompt_non_empty(self) -> None:
        s = system_prompt()
        assert len(s) > 100
        assert "EVIDENCE" in s
        assert "ALLOWED_VARIABLES" in s

    def test_system_prompt_requires_json(self) -> None:
        assert "JSON" in system_prompt()

    def test_user_prompt_contains_evidence(self) -> None:
        p = user_prompt("What is AGE?", "[1] chunk text", ["AGE", "SEX"])
        assert "EVIDENCE:" in p
        assert "[1] chunk text" in p

    def test_user_prompt_contains_variables(self) -> None:
        p = user_prompt("Q?", "evidence", ["AGE", "SEX"])
        assert "AGE, SEX" in p

    def test_user_prompt_no_vars(self) -> None:
        p = user_prompt("Q?", "evidence", [])
        assert "(none detected)" in p

    def test_user_prompt_contains_question(self) -> None:
        p = user_prompt("What is TB?", "ev", [])
        assert "What is TB?" in p
