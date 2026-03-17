"""Tests for Phase 7: Query pipeline execution order.

Verifies the exact 9-step execution order from §7.2:
  1. PHI gate on user question → blocks PHI
  2. Retrieve evidence (mocked — real retriever in scripts/rag/evidence_retriever.py)
  3. PHI gate on evidence → blocks PHI
  4. Compute ALLOWED_VARIABLES
  5. Call LLM with Prompt Pack
  6. Parse JSON result
  7. Validate variables against ALLOWED_VARIABLES
  8. Compute variable warnings
  9. Return response
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.api.models import QueryResponse
from scripts.api.query_pipeline import _parse_llm_json, _validate_variables, execute_query

# =========================================================================
# Unit: JSON parsing
# =========================================================================


class TestParseLLMJson:
    def test_plain_json(self) -> None:
        raw = '{"answer": "hello", "citations": []}'
        parsed = _parse_llm_json(raw)
        assert parsed["answer"] == "hello"

    def test_fenced_json(self) -> None:
        raw = '```json\n{"answer": "x"}\n```'
        assert _parse_llm_json(raw)["answer"] == "x"

    def test_fenced_no_lang(self) -> None:
        raw = '```\n{"answer": "y"}\n```'
        assert _parse_llm_json(raw)["answer"] == "y"

    def test_invalid_raises(self) -> None:
        with pytest.raises((json.JSONDecodeError, ValueError)):
            _parse_llm_json("not json at all")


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
    """Test the full pipeline with mocked retrieval/LLM."""

    @pytest.fixture()
    def mock_env(self, tmp_path: Path):
        """Set up mock index, registry, and LLM."""
        # Registry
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
            },
            {
                "variable": "SEX",
                "label": "Sex",
                "type": "char",
                "table": "Enrollment",
                "in_dictionary": True,
                "in_dataset": True,
                "in_pdf": False,
            },
        ]
        (reg_dir / "variables.jsonl").write_text(
            "\n".join(json.dumps(r) for r in registry) + "\n",
            encoding="utf-8",
        )
        return reg_dir

    def _fake_evidence(self):
        from scripts.rag.evidence_retriever import EvidenceBlock, EvidenceChunk

        return EvidenceBlock(
            chunks=(
                EvidenceChunk("c1", "AGE: 45, SEX: M", 0.95, "f.jsonl", "dataset", 0, 0, "P001"),
                EvidenceChunk(
                    "c2", "Enrollment AGE and SEX fields", 0.85, "p.jsonl", "pdf", 0, 0, ""
                ),
            ),
            query="test",
        )

    def _fake_llm_response(self):
        return json.dumps(
            {
                "answer": "The AGE variable shows...[c1]",
                "citations": [{"chunk_id": "c1", "reason": "contains AGE data"}],
                "variables_used": ["AGE", "SEX", "FAKE_VAR"],
                "plot_table_suggestions": [
                    {"type": "plot", "variables": ["AGE", "FAKE_VAR"], "description": "Age dist"},
                ],
            }
        )

    @patch("scripts.api.query_pipeline.retrieve_evidence")
    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_full_pipeline_happy_path(
        self,
        mock_phi,
        mock_retrieve,
        mock_env: Path,
    ) -> None:
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.return_value = PHIGateResult(blocked=False, findings=())
        mock_retrieve.return_value = self._fake_evidence()

        llm_fn = MagicMock(return_value=self._fake_llm_response())

        result = execute_query(
            "What is the age distribution?",
            index_dir=mock_env,  # doesn't matter — retrieve is mocked
            registry_path=mock_env,
            llm_generate=llm_fn,
        )

        assert isinstance(result, QueryResponse)
        assert "AGE" in result.answer_markdown
        # FAKE_VAR should be stripped
        assert "FAKE_VAR" not in result.variables_used
        assert "AGE" in result.variables_used
        assert "SEX" in result.variables_used
        # SEX should have warning (missing PDF)
        sex_warning = next((w for w in result.variable_warnings if w.variable == "SEX"), None)
        assert sex_warning is not None
        assert "Not found in PDF" in sex_warning.warnings
        # AGE should NOT have warnings (best case)
        age_warning = next((w for w in result.variable_warnings if w.variable == "AGE"), None)
        assert age_warning is None
        # Hallucinated FAKE_VAR reported in warnings
        assert any("FAKE_VAR" in w for w in result.warnings)
        # Valid citation kept
        assert len(result.citations) == 1
        assert result.citations[0].chunk_id == "c1"
        # Suggestion should only have AGE (FAKE_VAR filtered)
        assert len(result.plot_table_suggestions) == 1
        assert result.plot_table_suggestions[0].variables == ["AGE"]

    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_phi_blocks_question(self, mock_phi, mock_env: Path) -> None:
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.return_value = PHIGateResult(blocked=True, findings=("SSN",))

        result = execute_query(
            "What about SSN 123-45-6789?",
            index_dir=mock_env,
            registry_path=mock_env,
            llm_generate=lambda s, u: "",
        )
        assert "blocked" in result.answer_markdown.lower()
        assert any("PHI" in w for w in result.warnings)

    @patch("scripts.api.query_pipeline.retrieve_evidence")
    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_empty_evidence(self, mock_phi, mock_retrieve, mock_env: Path) -> None:
        from scripts.rag.evidence_retriever import EvidenceBlock
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.return_value = PHIGateResult(blocked=False, findings=())
        mock_retrieve.return_value = EvidenceBlock(chunks=(), query="test")

        result = execute_query("Q?", mock_env, mock_env, lambda s, u: "")
        assert "don't have enough" in result.answer_markdown.lower()

    @patch("scripts.api.query_pipeline.retrieve_evidence")
    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_unparseable_llm_response(
        self,
        mock_phi,
        mock_retrieve,
        mock_env: Path,
    ) -> None:
        from scripts.security.phi_gate import PHIGateResult

        mock_phi.return_value = PHIGateResult(blocked=False, findings=())
        mock_retrieve.return_value = self._fake_evidence()

        result = execute_query(
            "test",
            mock_env,
            mock_env,
            lambda s, u: "NOT JSON",
        )
        assert "NOT JSON" in result.answer_markdown
        assert any("not valid JSON" in w for w in result.warnings)

    @patch("scripts.api.query_pipeline.retrieve_evidence")
    @patch("scripts.api.query_pipeline.phi_gate_check")
    def test_phi_blocks_evidence(
        self,
        mock_phi,
        mock_retrieve,
        mock_env: Path,
    ) -> None:
        from scripts.security.phi_gate import PHIGateResult

        # First call (question) passes, second call (evidence) blocks
        mock_phi.side_effect = [
            PHIGateResult(blocked=False, findings=()),
            PHIGateResult(blocked=True, findings=("PERSON_NAME",)),
        ]
        mock_retrieve.return_value = self._fake_evidence()

        result = execute_query("test", mock_env, mock_env, lambda s, u: "")
        assert "blocked" in result.answer_markdown.lower()
        assert any("evidence" in w.lower() for w in result.warnings)
