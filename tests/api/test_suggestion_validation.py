"""Step 6 — Strengthen evaluation: Plot/table suggestion validation.

Tests for (main.instructions.md §6, §7, §8.2):
  * Plot/table suggestions must be validated against the registry.
  * Suggestions with all-hallucinated variables are dropped entirely.
  * Suggestions with mixed real/fake variables keep only real ones.
  * Warning generation for suggestions with insufficient variables.
  * Deterministic variable warning computation in full pipeline context.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from scripts.api.query_pipeline import execute_query
from scripts.security.phi_gate import PHIGateResult

# =========================================================================
# Helpers
# =========================================================================


def _reg(var: str, d: bool = True, ds: bool = True, p: bool = True) -> dict:
    return {
        "variable": var,
        "label": var.lower(),
        "type": "",
        "table": "",
        "in_dictionary": d,
        "in_dataset": ds,
        "in_pdf": p,
    }


def _make_registry(tmp_path: Path, regs: list[dict]) -> Path:
    reg_dir = tmp_path / "registry"
    reg_dir.mkdir(exist_ok=True)
    (reg_dir / "variables.jsonl").write_text(
        "\n".join(json.dumps(r) for r in regs) + "\n",
        encoding="utf-8",
    )
    return reg_dir


def _fake_evidence(text: str = "AGE and SEX data.", chunk_id: str = "c1"):
    from scripts.rag.evidence_retriever import EvidenceBlock, EvidenceChunk

    return EvidenceBlock(
        chunks=(EvidenceChunk(chunk_id, text, 0.9, "f.jsonl", "dataset", 0, 0, ""),),
        query="test",
    )


# =========================================================================
# Plot/table suggestion validation
# =========================================================================


class TestSuggestionValidation:
    """Suggestions must be validated against the variable registry."""

    def test_valid_suggestion_kept(self, tmp_path: Path) -> None:
        """Suggestion with all-real variables is kept."""
        mock_env = _make_registry(tmp_path, [_reg("AGE"), _reg("SEX")])
        llm_response = json.dumps(
            {
                "answer": "Result. [c1]",
                "citations": [{"chunk_id": "c1", "reason": "data"}],
                "variables_used": ["AGE"],
                "plot_table_suggestions": [
                    {"type": "plot", "variables": ["AGE", "SEX"], "description": "Age by sex"},
                ],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        assert len(result.plot_table_suggestions) == 1
        assert set(result.plot_table_suggestions[0].variables) == {"AGE", "SEX"}

    def test_hallucinated_suggestion_variables_stripped(self, tmp_path: Path) -> None:
        """Suggestion with mix of real/fake vars → fake stripped, real kept."""
        mock_env = _make_registry(tmp_path, [_reg("AGE"), _reg("SEX")])
        llm_response = json.dumps(
            {
                "answer": "Result.",
                "citations": [],
                "variables_used": ["AGE"],
                "plot_table_suggestions": [
                    {
                        "type": "plot",
                        "variables": ["AGE", "FAKE_VAR", "ANOTHER_FAKE"],
                        "description": "Mixed suggestion",
                    },
                ],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        assert len(result.plot_table_suggestions) == 1
        assert result.plot_table_suggestions[0].variables == ["AGE"]

    def test_all_hallucinated_suggestion_dropped(self, tmp_path: Path) -> None:
        """Suggestion with ONLY fake vars → entire suggestion dropped."""
        mock_env = _make_registry(tmp_path, [_reg("AGE"), _reg("SEX")])
        llm_response = json.dumps(
            {
                "answer": "Result.",
                "citations": [],
                "variables_used": ["AGE"],
                "plot_table_suggestions": [
                    {
                        "type": "plot",
                        "variables": ["FAKE_VAR1", "FAKE_VAR2"],
                        "description": "All fake",
                    },
                ],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        assert len(result.plot_table_suggestions) == 0

    def test_multiple_suggestions_mixed_validity(self, tmp_path: Path) -> None:
        """Multiple suggestions: valid kept, all-fake dropped."""
        mock_env = _make_registry(tmp_path, [_reg("AGE"), _reg("SEX")])
        llm_response = json.dumps(
            {
                "answer": "Result.",
                "citations": [],
                "variables_used": ["AGE", "SEX"],
                "plot_table_suggestions": [
                    {"type": "plot", "variables": ["AGE"], "description": "Valid"},
                    {"type": "table", "variables": ["FAKE"], "description": "Invalid"},
                    {"type": "plot", "variables": ["SEX", "NOPE"], "description": "Partial"},
                ],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        # Valid and partial kept, all-fake dropped
        assert len(result.plot_table_suggestions) == 2
        descs = [s.description for s in result.plot_table_suggestions]
        assert "Valid" in descs
        assert "Partial" in descs
        assert "Invalid" not in descs

    def test_empty_suggestions_list(self, tmp_path: Path) -> None:
        """LLM returns no suggestions → empty list."""
        mock_env = _make_registry(tmp_path, [_reg("AGE")])
        llm_response = json.dumps(
            {
                "answer": "Result.",
                "citations": [],
                "variables_used": ["AGE"],
                "plot_table_suggestions": [],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        assert result.plot_table_suggestions == []


# =========================================================================
# Variable warning generation in pipeline context
# =========================================================================


class TestPipelineWarningGeneration:
    """Warnings computed in the full pipeline must match §6.3 rules."""

    def test_best_case_no_warning(self, tmp_path: Path) -> None:
        """Variable in all three sources → no warning in pipeline output."""
        mock_env = _make_registry(tmp_path, [_reg("AGE", d=True, ds=True, p=True)])
        llm_response = json.dumps(
            {
                "answer": "AGE info.",
                "citations": [],
                "variables_used": ["AGE"],
                "plot_table_suggestions": [],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        # AGE is best-case → no variable warning
        age_warnings = [w for w in result.variable_warnings if w.variable == "AGE"]
        assert age_warnings == []

    def test_missing_pdf_warning(self, tmp_path: Path) -> None:
        """Variable missing from PDF → 'Not found in PDF' warning."""
        mock_env = _make_registry(tmp_path, [_reg("SEX", d=True, ds=True, p=False)])
        llm_response = json.dumps(
            {
                "answer": "SEX info.",
                "citations": [],
                "variables_used": ["SEX"],
                "plot_table_suggestions": [],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch(
                "scripts.api.query_pipeline.retrieve_evidence",
                return_value=_fake_evidence("SEX data."),
            ),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        sex_warnings = [w for w in result.variable_warnings if w.variable == "SEX"]
        assert len(sex_warnings) == 1
        assert "Not found in PDF" in sex_warnings[0].warnings

    def test_missing_dictionary_warning(self, tmp_path: Path) -> None:
        """Variable missing from dictionary → 'Not found in dictionary' warning."""
        mock_env = _make_registry(tmp_path, [_reg("CUSTOM", d=False, ds=True, p=True)])
        llm_response = json.dumps(
            {
                "answer": "CUSTOM info.",
                "citations": [],
                "variables_used": ["CUSTOM"],
                "plot_table_suggestions": [],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch(
                "scripts.api.query_pipeline.retrieve_evidence",
                return_value=_fake_evidence("CUSTOM data."),
            ),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        custom_w = [w for w in result.variable_warnings if w.variable == "CUSTOM"]
        assert len(custom_w) == 1
        assert "Not found in dictionary" in custom_w[0].warnings

    def test_missing_dataset_warning(self, tmp_path: Path) -> None:
        """Variable missing from dataset → 'Not part of dataset' warning."""
        mock_env = _make_registry(tmp_path, [_reg("LBTEST", d=True, ds=False, p=True)])
        llm_response = json.dumps(
            {
                "answer": "LBTEST info.",
                "citations": [],
                "variables_used": ["LBTEST"],
                "plot_table_suggestions": [],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch(
                "scripts.api.query_pipeline.retrieve_evidence",
                return_value=_fake_evidence("LBTEST data."),
            ),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        w = [w for w in result.variable_warnings if w.variable == "LBTEST"]
        assert len(w) == 1
        assert "Not part of dataset" in w[0].warnings

    def test_dict_only_multiple_warnings(self, tmp_path: Path) -> None:
        """Dictionary-only variable → both 'Not part of dataset' and 'Not found in PDF'."""
        mock_env = _make_registry(tmp_path, [_reg("BPDIA", d=True, ds=False, p=False)])
        llm_response = json.dumps(
            {
                "answer": "BPDIA info.",
                "citations": [],
                "variables_used": ["BPDIA"],
                "plot_table_suggestions": [],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch(
                "scripts.api.query_pipeline.retrieve_evidence",
                return_value=_fake_evidence("BPDIA data."),
            ),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        w = [w for w in result.variable_warnings if w.variable == "BPDIA"]
        assert len(w) == 1
        assert "Not part of dataset" in w[0].warnings
        assert "Not found in PDF" in w[0].warnings

    def test_hallucinated_variable_warning(self, tmp_path: Path) -> None:
        """Hallucinated variables are reported in general warnings."""
        mock_env = _make_registry(tmp_path, [_reg("AGE")])
        llm_response = json.dumps(
            {
                "answer": "Info.",
                "citations": [],
                "variables_used": ["AGE", "HALLUCINATED"],
                "plot_table_suggestions": [],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: llm_response)

        assert "HALLUCINATED" not in result.variables_used
        assert any("HALLUCINATED" in w for w in result.warnings)

    def test_insufficient_evidence_response(self, tmp_path: Path) -> None:
        """When no evidence is retrieved, pipeline returns appropriate message."""
        from scripts.rag.evidence_retriever import EvidenceBlock

        mock_env = _make_registry(tmp_path, [_reg("AGE")])
        empty_evidence = EvidenceBlock(chunks=(), query="test")

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check", return_value=PHIGateResult(False, ())
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=empty_evidence),
        ):
            result = execute_query("test", mock_env, mock_env, lambda s, u: "")

        assert "don't have enough" in result.answer_markdown.lower()
