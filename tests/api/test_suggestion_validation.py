"""Suggestion-validation and warning-generation tests for the active query pipeline.

These tests verify:
- plot/table suggestions are filtered against the registry
- all-hallucinated suggestions are dropped entirely
- mixed suggestions keep only real variables
- variable warnings reflect the live registry-driven contract
- insufficient-evidence behavior remains deterministic

Why this shape is correct:
- ``unittest.mock.patch`` must target the namespace where the object is looked up.
- Pipeline behavior should be tested separately from FastAPI endpoint wiring.
- The test contract must match the live query pipeline, not the retired Step 6 wording.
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
    """Create one minimal registry record."""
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
    """Create a temporary registry directory with variables.jsonl."""
    reg_dir = tmp_path / "registry"
    reg_dir.mkdir(exist_ok=True)
    (reg_dir / "variables.jsonl").write_text(
        "\n".join(json.dumps(record) for record in regs) + "\n",
        encoding="utf-8",
    )
    return reg_dir


def _fake_evidence(text: str = "AGE and SEX data.", chunk_id: str = "c1"):
    """Create a deterministic one-chunk evidence block for pipeline tests."""
    from scripts.rag.evidence_retriever import EvidenceBlock, EvidenceChunk

    return EvidenceBlock(
        chunks=(
            EvidenceChunk(
                chunk_id=chunk_id,
                text=text,
                score=0.9,
                source_file="f.jsonl",
                source_type="dataset",
                record_index=0,
                chunk_seq=0,
                doc_id="",
            ),
        ),
        query="test",
    )


# =========================================================================
# Plot/table suggestion validation
# =========================================================================


class TestSuggestionValidation:
    """Suggestions must be validated against the variable registry."""

    def test_valid_suggestion_kept(self, tmp_path: Path) -> None:
        mock_env = _make_registry(tmp_path, [_reg("AGE"), _reg("SEX")])
        llm_response = json.dumps(
            {
                "answer": "Result. [c1]",
                "citations": [{"chunk_id": "c1", "reason": "data"}],
                "variables_used": ["AGE"],
                "plot_table_suggestions": [
                    {"type": "plot", "variables": ["AGE", "SEX"], "description": "Age by sex"}
                ],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        assert len(result.plot_table_suggestions) == 1
        assert set(result.plot_table_suggestions[0].variables) == {"AGE", "SEX"}

    def test_hallucinated_suggestion_variables_stripped(self, tmp_path: Path) -> None:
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
                    }
                ],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        assert len(result.plot_table_suggestions) == 1
        assert result.plot_table_suggestions[0].variables == ["AGE"]

    def test_all_hallucinated_suggestion_dropped(self, tmp_path: Path) -> None:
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
                    }
                ],
            }
        )

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        assert result.plot_table_suggestions == []

    def test_multiple_suggestions_mixed_validity(self, tmp_path: Path) -> None:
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
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        assert len(result.plot_table_suggestions) == 2
        descriptions = [suggestion.description for suggestion in result.plot_table_suggestions]
        assert "Valid" in descriptions
        assert "Partial" in descriptions
        assert "Invalid" not in descriptions

    def test_empty_suggestions_list(self, tmp_path: Path) -> None:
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
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        assert result.plot_table_suggestions == []


# =========================================================================
# Variable warning generation in pipeline context
# =========================================================================


class TestPipelineWarningGeneration:
    """Warnings computed in the full pipeline must match the live registry contract."""

    def test_best_case_no_warning(self, tmp_path: Path) -> None:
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
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        age_warnings = [
            warning for warning in result.variable_warnings if warning.variable == "AGE"
        ]
        assert age_warnings == []

    def test_missing_pdf_warning(self, tmp_path: Path) -> None:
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
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch(
                "scripts.api.query_pipeline.retrieve_evidence",
                return_value=_fake_evidence("SEX data."),
            ),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        sex_warnings = [
            warning for warning in result.variable_warnings if warning.variable == "SEX"
        ]
        assert len(sex_warnings) == 1
        assert "Not found in PDF" in sex_warnings[0].warnings

    def test_missing_dictionary_warning(self, tmp_path: Path) -> None:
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
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch(
                "scripts.api.query_pipeline.retrieve_evidence",
                return_value=_fake_evidence("CUSTOM data."),
            ),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        custom_warnings = [
            warning for warning in result.variable_warnings if warning.variable == "CUSTOM"
        ]
        assert len(custom_warnings) == 1
        assert "Not found in dictionary" in custom_warnings[0].warnings

    def test_missing_dataset_warning(self, tmp_path: Path) -> None:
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
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch(
                "scripts.api.query_pipeline.retrieve_evidence",
                return_value=_fake_evidence("LBTEST data."),
            ),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        warnings = [warning for warning in result.variable_warnings if warning.variable == "LBTEST"]
        assert len(warnings) == 1
        assert "Not part of dataset" in warnings[0].warnings

    def test_dict_only_multiple_warnings(self, tmp_path: Path) -> None:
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
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch(
                "scripts.api.query_pipeline.retrieve_evidence",
                return_value=_fake_evidence("BPDIA data."),
            ),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        warnings = [warning for warning in result.variable_warnings if warning.variable == "BPDIA"]
        assert len(warnings) == 1
        assert "Not part of dataset" in warnings[0].warnings
        assert "Not found in PDF" in warnings[0].warnings

    def test_hallucinated_variable_warning(self, tmp_path: Path) -> None:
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
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=_fake_evidence()),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: llm_response,
                prompt_mode="json_strict",
            )

        assert "HALLUCINATED" not in result.variables_used
        assert any("HALLUCINATED" in warning for warning in result.warnings)

    def test_insufficient_evidence_response(self, tmp_path: Path) -> None:
        from scripts.rag.evidence_retriever import EvidenceBlock

        mock_env = _make_registry(tmp_path, [_reg("AGE")])
        empty_evidence = EvidenceBlock(chunks=(), query="test")

        with (
            patch(
                "scripts.api.query_pipeline.phi_gate_check",
                return_value=PHIGateResult(blocked=False, findings=()),
            ),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=empty_evidence),
        ):
            result = execute_query(
                "test",
                index_dir=mock_env,
                registry_path=mock_env,
                llm_generate=lambda system_prompt, user_prompt: "",
            )

        assert "don't have enough" in result.answer_markdown.lower()
