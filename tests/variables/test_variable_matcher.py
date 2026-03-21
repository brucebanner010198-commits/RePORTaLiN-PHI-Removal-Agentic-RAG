"""Tests for Phase 6: Variable matching + warning computation.

Acceptance criteria (main.instructions.md §6.2, §6.3):
  * Variables shown must come from registry matches only (never invented).
  * No warning only if variable is in all three (dictionary, dataset, PDF).
  * Otherwise ALWAYS show a warning listing exactly what is missing.
  * Tests cover all 8 presence-flag combinations.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.variables.variable_matcher import (
    MatchedVariable,
    _compute_warnings,
    load_registry,
    match_variables,
)

# =========================================================================
# Fixtures — minimal registry covering all 8 flag combos
# =========================================================================


def _reg(var: str, d: bool, ds: bool, p: bool, label: str = "") -> dict:
    return {
        "variable": var,
        "label": label,
        "type": "",
        "table": "",
        "in_dictionary": d,
        "in_dataset": ds,
        "in_pdf": p,
        "description": label or None,
        "allowed_values": None,
        "notes": None,
    }


ALL_COMBOS_REGISTRY: list[dict] = [
    _reg("ALL3", True, True, True, "Best case"),  # 0 warnings
    _reg("DICT_DS", True, True, False),  # missing PDF
    _reg("DICT_PDF", True, False, True),  # missing dataset
    _reg("DS_PDF", False, True, True),  # missing dictionary
    _reg("DICT_ONLY", True, False, False),  # missing dataset + PDF
    _reg("DS_ONLY", False, True, False),  # missing dictionary + PDF
    _reg("PDF_ONLY", False, False, True),  # missing dictionary + dataset
    _reg("NONE_FLAGS", False, False, False),  # all missing
]

EVIDENCE_MENTIONING_ALL = [
    "Results for ALL3 and DICT_DS show significance.",
    "The variable DICT_PDF was documented. DS_PDF appears in forms.",
    "DICT_ONLY noted in codebook. DS_ONLY is a column. PDF_ONLY in text.",
    "NONE_FLAGS also referenced.",
]


# =========================================================================
# §6.3 — Warning computation (deterministic, code-only)
# =========================================================================


class TestComputeWarnings:
    """Test _compute_warnings for all 8 combinations."""

    def test_all_three_no_warnings(self) -> None:
        assert _compute_warnings(_reg("X", True, True, True)) == ()

    def test_missing_pdf(self) -> None:
        w = _compute_warnings(_reg("X", True, True, False))
        assert w == ("Not found in PDF",)

    def test_missing_dataset(self) -> None:
        w = _compute_warnings(_reg("X", True, False, True))
        assert w == ("Not part of dataset",)

    def test_missing_dictionary(self) -> None:
        w = _compute_warnings(_reg("X", False, True, True))
        assert w == ("Not found in dictionary",)

    def test_dict_only(self) -> None:
        w = _compute_warnings(_reg("X", True, False, False))
        assert "Not part of dataset" in w
        assert "Not found in PDF" in w
        assert len(w) == 2

    def test_dataset_only(self) -> None:
        w = _compute_warnings(_reg("X", False, True, False))
        assert "Not found in dictionary" in w
        assert "Not found in PDF" in w

    def test_pdf_only(self) -> None:
        w = _compute_warnings(_reg("X", False, False, True))
        assert "Not found in dictionary" in w
        assert "Not part of dataset" in w

    def test_none_flags_all_warnings(self) -> None:
        w = _compute_warnings(_reg("X", False, False, False))
        assert len(w) == 3


# =========================================================================
# §6.2 — Variable matching (exact word-boundary, no false positives)
# =========================================================================


class TestMatchVariables:
    """Test match_variables against evidence texts."""

    def test_all_registry_vars_matched(self) -> None:
        result = match_variables(EVIDENCE_MENTIONING_ALL, ALL_COMBOS_REGISTRY)
        names = {m.name for m in result}
        expected = {r["variable"] for r in ALL_COMBOS_REGISTRY}
        assert names == expected

    def test_no_match_if_not_in_evidence(self) -> None:
        result = match_variables(["No known variables here."], ALL_COMBOS_REGISTRY)
        assert result == []

    def test_empty_evidence(self) -> None:
        assert match_variables([], ALL_COMBOS_REGISTRY) == []

    def test_empty_registry(self) -> None:
        assert match_variables(["AGE is 45"], []) == []

    def test_sorted_by_name(self) -> None:
        result = match_variables(EVIDENCE_MENTIONING_ALL, ALL_COMBOS_REGISTRY)
        names = [m.name for m in result]
        assert names == sorted(names)

    def test_best_case_has_no_warnings(self) -> None:
        result = match_variables(["The ALL3 variable."], ALL_COMBOS_REGISTRY)
        m = next(v for v in result if v.name == "ALL3")
        assert m.best_case is True
        assert m.warnings == ()

    def test_non_best_case_has_warnings(self) -> None:
        result = match_variables(["Check DICT_DS value."], ALL_COMBOS_REGISTRY)
        m = next(v for v in result if v.name == "DICT_DS")
        assert m.best_case is False
        assert "Not found in PDF" in m.warnings

    def test_case_insensitive_match(self) -> None:
        """Variable names matched case-insensitively."""
        reg = [_reg("AGE", True, True, True)]
        result = match_variables(["The age of the patient."], reg)
        assert len(result) == 1
        assert result[0].name == "AGE"

    def test_word_boundary_prevents_substring_match(self) -> None:
        """'AGE' must not match 'STAGE' or 'TRIAGE'."""
        reg = [_reg("AGE", True, True, True)]
        result = match_variables(["STAGE and TRIAGE values."], reg)
        assert result == []

    def test_no_false_positives_from_unlisted_tokens(self) -> None:
        """Only registry variables are returned; random tokens ignored."""
        reg = [_reg("SUBJID", True, True, True)]
        result = match_variables(["SUBJID is set. RANDOM_TOKEN too."], reg)
        names = {m.name for m in result}
        assert "RANDOM_TOKEN" not in names
        assert "SUBJID" in names


# =========================================================================
# §6.3 — Full integration: all 8 combos matched with correct warnings
# =========================================================================


class TestAllPresenceCombinations:
    """Verify every flag combination produces the correct warnings."""

    @pytest.fixture()
    def matched(self) -> list[MatchedVariable]:
        return match_variables(EVIDENCE_MENTIONING_ALL, ALL_COMBOS_REGISTRY)

    def test_all3_best_case(self, matched: list[MatchedVariable]) -> None:
        m = next(v for v in matched if v.name == "ALL3")
        assert m.warnings == ()
        assert m.best_case

    def test_dict_ds_missing_pdf(self, matched: list[MatchedVariable]) -> None:
        m = next(v for v in matched if v.name == "DICT_DS")
        assert m.warnings == ("Not found in PDF",)

    def test_dict_pdf_missing_dataset(self, matched: list[MatchedVariable]) -> None:
        m = next(v for v in matched if v.name == "DICT_PDF")
        assert m.warnings == ("Not part of dataset",)

    def test_ds_pdf_missing_dictionary(self, matched: list[MatchedVariable]) -> None:
        m = next(v for v in matched if v.name == "DS_PDF")
        assert m.warnings == ("Not found in dictionary",)

    def test_dict_only(self, matched: list[MatchedVariable]) -> None:
        m = next(v for v in matched if v.name == "DICT_ONLY")
        assert set(m.warnings) == {"Not part of dataset", "Not found in PDF"}

    def test_ds_only(self, matched: list[MatchedVariable]) -> None:
        m = next(v for v in matched if v.name == "DS_ONLY")
        assert set(m.warnings) == {"Not found in dictionary", "Not found in PDF"}

    def test_pdf_only(self, matched: list[MatchedVariable]) -> None:
        m = next(v for v in matched if v.name == "PDF_ONLY")
        assert set(m.warnings) == {"Not found in dictionary", "Not part of dataset"}

    def test_none_flags(self, matched: list[MatchedVariable]) -> None:
        m = next(v for v in matched if v.name == "NONE_FLAGS")
        assert len(m.warnings) == 3


# =========================================================================
# Registry I/O
# =========================================================================


class TestLoadRegistry:
    def test_load_from_file(self, tmp_path: Path) -> None:
        out = tmp_path / "variables.jsonl"
        out.write_text(
            "\n".join(json.dumps(r) for r in ALL_COMBOS_REGISTRY[:2]) + "\n",
            encoding="utf-8",
        )
        loaded = load_registry(out)
        assert len(loaded) == 2
        assert loaded[0]["variable"] == "ALL3"

    def test_load_from_dir(self, tmp_path: Path) -> None:
        (tmp_path / "variables.jsonl").write_text(
            json.dumps(_reg("X", True, True, True)) + "\n",
            encoding="utf-8",
        )
        loaded = load_registry(tmp_path)
        assert len(loaded) == 1

    def test_missing_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_registry(tmp_path / "nonexistent")
