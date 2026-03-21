"""Query-pipeline tests for the active RePORTaLiN retrieval-backed flow.

These tests verify:
- JSON parsing behavior for plain and fenced JSON
- Natural-mode response parsing (markdown + JSON metadata)
- Allowed-variable filtering behavior
- End-to-end query execution order with mocked PHI gate, retrieval, and LLM
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.api.models import QueryResponse
from scripts.api.query_pipeline import (
    _parse_llm_json,
    _parse_natural_response,
    _validate_variables,
    execute_query,
)

# =========================================================================
# Unit: JSON parsing (legacy mode)
# =========================================================================


class TestParseLLMJson:
    def test_plain_json(self) -> None:
        raw = '{"answer": "hello", "citations": []}'
        parsed = _parse_llm_json(raw)
        assert parsed.answer == "hello"

    def test_fenced_json(self) -> None:
        raw = '```json\n{"answer": "x"}\n```'
        assert _parse_llm_json(raw).answer == "x"

    def test_fenced_no_lang(self) -> None:
        raw = '```\n{"answer": "y"}\n```'
        assert _parse_llm_json(raw).answer == "y"

    def test_invalid_raises(self) -> None:
        with pytest.raises((json.JSONDecodeError, ValueError)):
            _parse_llm_json("not json at all")


# =========================================================================
# Unit: Natural response parsing
# =========================================================================


class TestParseNaturalResponse:
    def test_markdown_plus_json_block(self) -> None:
        raw = (
            "## Answer\nThe AGE variable shows a distribution [c1].\n\n"
            "```json\n"
            '{"citations": [{"chunk_id": "c1", "reason": "has age"}], '
            '"variables_used": ["AGE"], '
            '"plot_table_suggestions": []}\n'
            "```"
        )
        answer, meta = _parse_natural_response(raw)
        assert "AGE variable" in answer
        assert len(meta.citations) == 1
        assert meta.citations[0].chunk_id == "c1"
        assert "AGE" in meta.variables_used

    def test_no_json_block_still_returns_answer(self) -> None:
        raw = "The data shows AGE ranges from 18 to 65 [c1]."
        answer, meta = _parse_natural_response(raw)
        assert answer == raw
        # Should extract inline [c1] citation
        assert any(c.chunk_id == "c1" for c in meta.citations)

    def test_inline_citation_extraction(self) -> None:
        raw = "Based on [chunk_abc] and [chunk_def], the study shows..."
        answer, meta = _parse_natural_response(raw)
        chunk_ids = {c.chunk_id for c in meta.citations}
        assert "chunk_abc" in chunk_ids
        assert "chunk_def" in chunk_ids


# =========================================================================
# Unit: Variable validation
# =========================================================================


class TestValidateVariables:
    def test_filters_to_allowed(self) -> None:
        assert _validate_variables(["AGE", "FAKE"], {"AGE", "SEX"}) == ["AGE"]

    def test_preserves_order(self) -> None:
        assert _validate_variables(["SEX", "AGE"], {"AGE", "SEX"}) == ["SEX", "AGE"]

    def test_empty(self) -> None:
        assert _validate_variables([], {"AGE"}) == []


# =========================================================================
# Integration: Full pipeline with mocks
# =========================================================================


class TestExecuteQuery:
    """Test the full pipeline with mocked retrieval and LLM behavior."""

    @pytest.fixture()
    def mock_env(self, tmp_path: Path) -> Path:
        """Create a minimal variable registry directory for pipeline tests."""
        reg_dir = tmp_path / "registry"
        reg_dir.mkdir()
        registry = [
            {
                "variable": "AGE",
                "label": "Age",
                "type": "num",
                "table": "Enrollment",
                "in_dictionary": True,
                "in_dataset": True,
                "in_pdf": True,
                "description": "Age at Enrollment",
                "allowed_values": None,
                "notes": "Type: num",
            },
            {
                "variable": "SEX",
                "label": "Sex",
                "type": "char",
                "table": "Enrollment",
                "in_dictionary": True,
                "in_dataset": True,
                "in_pdf": False,
                "description": "Sex",
                "allowed_values": ["Male", "Female"],
                "notes": "Type: char",
            },
        ]
        (reg_dir / "variables.jsonl").write_text(
            "\n".join(json.dumps(record) for record in registry) + "\n",
            encoding="utf-8",
        )
        return reg_dir

    @staticmethod
    def _fake_evidence():
        from scripts.rag.evidence_retriever import EvidenceBlock, EvidenceChunk

        return EvidenceBlock(
            chunks=(
                EvidenceChunk(
                    chunk_id="c1",
                    text="AGE: 45, SEX: M",
                    score=0.95,
                    source_file="f.jsonl",
                    source_type="dataset",
                    record_index=0,
                    chunk_seq=0,
                    doc_id="P001",
                ),
                EvidenceChunk(
                    chunk_id="c2",
                    text="Enrollment AGE and SEX fields",
                    score=0.85,
                    source_file="p.jsonl",
                    source_type="pdf",
                    record_index=0,
                    chunk_seq=0,
                    doc_id="",
                ),
            ),
            query="test",
        )

    @staticmethod
    def _fake_natural_llm_response() -> str:
        """Simulate a natural-mode LLM response with markdown + JSON block."""
        return (
            "## Age Distribution\n\n"
            "The AGE variable shows patient ages. Based on the data [c1], "
            "the SEX variable is also collected [c2].\n\n"
            "```json\n"
            '{"citations": [{"chunk_id": "c1", "reason": "contains AGE data"}], '
            '"variables_used": ["AGE", "SEX", "FAKE_VAR"], '
            '"plot_table_suggestions": [{"type": "plot", "variables": ["AGE", "FAKE_VAR"], '
            '"description": "Age distribution"}]}\n'
            "```"
        )

    @staticmethod
    def _fake_json_strict_llm_response() -> str:
        """Simulate a json_strict mode response."""
        return json.dumps(
            {
                "answer": "The AGE variable shows...[c1]",
                "citations": [{"chunk_id": "c1", "reason": "contains AGE data"}],
                "variables_used": ["AGE", "SEX", "FAKE_VAR"],
                "plot_table_suggestions": [
                    {
                        "type": "plot",
                        "variables": ["AGE", "FAKE_VAR"],
                        "description": "Age distribution",
                    }
                ],
            }
        )

    @patch("scripts.api.query_pipeline.retrieve_evidence")
    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_full_pipeline_natural_mode(
        self,
        mock_phi,
        mock_retrieve,
        mock_env: Path,
    ) -> None:
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.return_value = PHIGateResult(blocked=False, findings=())
        mock_retrieve.return_value = self._fake_evidence()

        llm_fn = MagicMock(return_value=self._fake_natural_llm_response())

        result = execute_query(
            "What is the age distribution?",
            index_dir=mock_env,
            registry_path=mock_env,
            llm_generate=llm_fn,
            prompt_mode="natural",
        )

        assert isinstance(result, QueryResponse)
        assert "AGE" in result.answer_markdown
        assert "FAKE_VAR" not in result.variables_used
        assert "AGE" in result.variables_used
        assert "SEX" in result.variables_used

        sex_warning = next(
            (item for item in result.variable_warnings if item.variable == "SEX"), None
        )
        assert sex_warning is not None
        assert "Not found in PDF" in sex_warning.warnings

        assert any("FAKE_VAR" in warning for warning in result.warnings)
        assert len(result.citations) == 1
        assert result.citations[0].chunk_id == "c1"
        assert len(result.plot_table_suggestions) == 1
        assert result.plot_table_suggestions[0].variables == ["AGE"]

    @patch("scripts.api.query_pipeline.retrieve_evidence")
    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_full_pipeline_json_strict_mode(
        self,
        mock_phi,
        mock_retrieve,
        mock_env: Path,
    ) -> None:
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.return_value = PHIGateResult(blocked=False, findings=())
        mock_retrieve.return_value = self._fake_evidence()

        llm_fn = MagicMock(return_value=self._fake_json_strict_llm_response())

        result = execute_query(
            "What is the age distribution?",
            index_dir=mock_env,
            registry_path=mock_env,
            llm_generate=llm_fn,
            prompt_mode="json_strict",
        )

        assert isinstance(result, QueryResponse)
        assert "AGE" in result.answer_markdown
        assert "FAKE_VAR" not in result.variables_used
        assert "AGE" in result.variables_used

    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_phi_blocks_question(self, mock_phi, mock_env: Path) -> None:
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.return_value = PHIGateResult(blocked=True, findings=("SSN",))

        result = execute_query(
            "What about SSN 123-45-6789?",
            index_dir=mock_env,
            registry_path=mock_env,
            llm_generate=lambda system_prompt, user_prompt: "",
        )
        assert "blocked" in result.answer_markdown.lower()
        assert any("PHI" in warning for warning in result.warnings)

    @patch("scripts.api.query_pipeline.retrieve_evidence")
    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_empty_evidence(self, mock_phi, mock_retrieve, mock_env: Path) -> None:
        from scripts.rag.evidence_retriever import EvidenceBlock
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.return_value = PHIGateResult(blocked=False, findings=())
        mock_retrieve.return_value = EvidenceBlock(chunks=(), query="test")

        result = execute_query(
            "Q?",
            index_dir=mock_env,
            registry_path=mock_env,
            llm_generate=lambda system_prompt, user_prompt: "",
        )
        assert "don't have enough" in result.answer_markdown.lower()

    @patch("scripts.api.query_pipeline.retrieve_evidence")
    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_unparseable_llm_response_natural_mode(
        self,
        mock_phi,
        mock_retrieve,
        mock_env: Path,
    ) -> None:
        """In natural mode, raw text is always a valid answer (no JSON required)."""
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.return_value = PHIGateResult(blocked=False, findings=())
        mock_retrieve.return_value = self._fake_evidence()

        result = execute_query(
            "test",
            index_dir=mock_env,
            registry_path=mock_env,
            llm_generate=lambda system_prompt, user_prompt: "Just a plain text answer.",
            prompt_mode="natural",
        )
        assert "Just a plain text answer" in result.answer_markdown

    @patch("scripts.api.query_pipeline.retrieve_evidence")
    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_phi_blocks_evidence(
        self,
        mock_phi,
        mock_retrieve,
        mock_env: Path,
    ) -> None:
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.side_effect = [
            PHIGateResult(blocked=False, findings=()),
            PHIGateResult(blocked=True, findings=("PERSON_NAME",)),
        ]
        mock_retrieve.return_value = self._fake_evidence()

        result = execute_query(
            "test",
            index_dir=mock_env,
            registry_path=mock_env,
            llm_generate=lambda system_prompt, user_prompt: "",
        )
        assert "blocked" in result.answer_markdown.lower()
        assert any("evidence" in warning.lower() for warning in result.warnings)
