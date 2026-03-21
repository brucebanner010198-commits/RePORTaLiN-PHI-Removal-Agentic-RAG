"""Step 6 — Strengthen evaluation: Variable edge cases.

Tests for (main.instructions.md §6):
  * Ambiguous variable names (substrings, short tokens, overlapping names).
  * Dictionary-only variables (in_dictionary=True, in_dataset=False, in_pdf=False).
  * Dataset + PDF but missing dictionary.
  * Dictionary + PDF but missing dataset.
  * Dataset-only variables.
  * Exact warning generation for every Trio-source combination.
  * Determinism: identical inputs → identical outputs across runs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.variables.registry_builder import build_variable_registry
from scripts.variables.variable_matcher import (
    _compute_warnings,
    match_variables,
)

# =========================================================================
# Helpers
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


# =========================================================================
# Ambiguous variable names
# =========================================================================


class TestAmbiguousVariableNames:
    """Word-boundary matching must avoid substring false positives."""

    def test_age_not_matched_by_stage(self) -> None:
        """'AGE' must not match inside 'STAGE'."""
        reg = [_reg("AGE", True, True, True)]
        result = match_variables(["STAGE is III"], reg)
        assert result == []

    def test_age_not_matched_by_triage(self) -> None:
        """'AGE' must not match inside 'TRIAGE'."""
        reg = [_reg("AGE", True, True, True)]
        result = match_variables(["TRIAGE category: urgent"], reg)
        assert result == []

    def test_age_not_matched_by_dosage(self) -> None:
        """'AGE' must not match inside 'DOSAGE'."""
        reg = [_reg("AGE", True, True, True)]
        result = match_variables(["DOSAGE was 100mg daily"], reg)
        assert result == []

    def test_sex_not_matched_by_bisexual(self) -> None:
        """'SEX' must not match inside longer words containing 'sex'."""
        reg = [_reg("SEX", True, True, True)]
        result = match_variables(["bisexual identity reported"], reg)
        assert result == []

    def test_hr_not_matched_by_hours(self) -> None:
        """Short var 'HR' must not match inside 'hours' or 'HR-positive'."""
        reg = [_reg("HR", True, True, True)]
        # 'hours' has HR at start but is a longer word
        result = match_variables(["Elapsed hours: 48"], reg)
        assert result == []

    def test_short_var_matched_when_standalone(self) -> None:
        """Short vars matched when surrounded by word boundaries."""
        reg = [_reg("HR", True, True, True)]
        result = match_variables(["HR was 85 bpm."], reg)
        assert len(result) == 1
        assert result[0].name == "HR"

    def test_overlapping_var_names_both_matched(self) -> None:
        """Two distinct vars that share common substrings are both matched."""
        reg = [
            _reg("WEIGHT", True, True, True),
            _reg("BODYWEIGHT", True, True, True),
        ]
        result = match_variables(["WEIGHT was 70kg, BODYWEIGHT measured."], reg)
        names = {m.name for m in result}
        assert "WEIGHT" in names
        assert "BODYWEIGHT" in names

    def test_case_insensitive_match(self) -> None:
        """Variable 'ENROLLDT' matches 'enrolldt' in evidence."""
        reg = [_reg("ENROLLDT", True, True, True)]
        result = match_variables(["enrolldt was 2024-01-15"], reg)
        assert len(result) == 1
        assert result[0].name == "ENROLLDT"

    def test_numeric_suffix_variables(self) -> None:
        """Vars like 'VISIT1' vs 'VISIT10' must not cross-match."""
        reg = [
            _reg("VISIT1", True, True, True),
            _reg("VISIT10", True, True, True),
        ]
        # Only VISIT1 present
        result = match_variables(["VISIT1 was completed."], reg)
        names = {m.name for m in result}
        assert "VISIT1" in names
        # VISIT10 should NOT match since "VISIT1" followed by space is not "VISIT10"
        # (word boundary after '1' before space prevents VISIT10 match)
        assert "VISIT10" not in names

    def test_hyphenated_variable(self) -> None:
        """Variables with hyphens should match correctly."""
        reg = [_reg("BP-SYS", True, True, True)]
        result = match_variables(["BP-SYS reading was 120 mmHg."], reg)
        assert len(result) == 1
        assert result[0].name == "BP-SYS"

    def test_underscore_variable(self) -> None:
        """Variables with underscores should match correctly."""
        reg = [_reg("HEART_RATE", True, True, True)]
        result = match_variables(["HEART_RATE was 72 bpm."], reg)
        assert len(result) == 1

    def test_many_variables_in_dense_text(self) -> None:
        """Performance: matching many variables in dense text."""
        # Create 100 synthetic variables
        regs = [_reg(f"VAR{i:03d}", True, True, True) for i in range(100)]
        text = " ".join(f"VAR{i:03d}" for i in range(50))  # mention first 50
        result = match_variables([text], regs)
        assert len(result) == 50


# =========================================================================
# Dictionary-only variables
# =========================================================================


class TestDictionaryOnlyVariables:
    """Variables in dictionary but not in dataset or PDF."""

    def test_dictionary_only_has_two_warnings(self) -> None:
        w = _compute_warnings(_reg("BPDIA", True, False, False))
        assert len(w) == 2
        assert "Not part of dataset" in w
        assert "Not found in PDF" in w

    def test_dictionary_only_not_best_case(self) -> None:
        reg = [_reg("BPDIA", True, False, False)]
        result = match_variables(["BPDIA appears in the codebook."], reg)
        m = result[0]
        assert m.best_case is False
        assert m.in_dictionary is True
        assert m.in_dataset is False
        assert m.in_pdf is False

    def test_dictionary_only_via_registry_builder(self, tmp_path: Path) -> None:
        """Build a registry with a dictionary-only variable and verify flags."""
        d = tmp_path / "dict"
        d.mkdir()
        (d / "vars.jsonl").write_text(
            json.dumps(
                {
                    "Variable": "BPDIA",
                    "Label": "Diastolic Blood Pressure",
                    "Type": "num",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        ds = tmp_path / "ds"
        ds.mkdir()
        pdf = tmp_path / "pdf"
        pdf.mkdir()
        out = tmp_path / "out"
        result = build_variable_registry(d, ds, pdf, out)
        assert len(result) == 1
        assert result[0]["variable"] == "BPDIA"
        assert result[0]["in_dictionary"] is True
        assert result[0]["in_dataset"] is False
        assert result[0]["in_pdf"] is False


# =========================================================================
# Dataset + PDF but missing dictionary
# =========================================================================


class TestDatasetPdfMissingDictionary:
    def test_warnings(self) -> None:
        w = _compute_warnings(_reg("CUSTOM_VAR", False, True, True))
        assert w == ("Not found in dictionary",)

    def test_matched_variable(self) -> None:
        reg = [_reg("CUSTOM_VAR", False, True, True)]
        result = match_variables(["CUSTOM_VAR was recorded."], reg)
        m = result[0]
        assert m.best_case is False
        assert m.warnings == ("Not found in dictionary",)


# =========================================================================
# Dictionary + PDF but missing dataset
# =========================================================================


class TestDictionaryPdfMissingDataset:
    def test_warnings(self) -> None:
        w = _compute_warnings(_reg("LBTEST", True, False, True))
        assert w == ("Not part of dataset",)

    def test_matched_variable(self) -> None:
        reg = [_reg("LBTEST", True, False, True)]
        result = match_variables(["LBTEST documented in CRF."], reg)
        m = result[0]
        assert m.best_case is False
        assert m.warnings == ("Not part of dataset",)
        assert m.in_dictionary is True
        assert m.in_pdf is True


# =========================================================================
# Dataset-only variables
# =========================================================================


class TestDatasetOnlyVariables:
    def test_warnings(self) -> None:
        w = _compute_warnings(_reg("COL_EXTRA", False, True, False))
        assert len(w) == 2
        assert "Not found in dictionary" in w
        assert "Not found in PDF" in w

    def test_matched_variable(self) -> None:
        reg = [_reg("COL_EXTRA", False, True, False)]
        result = match_variables(["COL_EXTRA column present."], reg)
        m = result[0]
        assert m.best_case is False
        assert m.in_dataset is True
        assert m.in_dictionary is False
        assert m.in_pdf is False


# =========================================================================
# Parametric: all 8 flag combos → exact warning strings
# =========================================================================


class TestAllEightCombosExactWarnings:
    """Parametric test ensuring exact warning strings for every combination."""

    @pytest.mark.parametrize(
        "d,ds,p,expected_warnings",
        [
            (True, True, True, ()),
            (True, True, False, ("Not found in PDF",)),
            (True, False, True, ("Not part of dataset",)),
            (False, True, True, ("Not found in dictionary",)),
            (True, False, False, ("Not part of dataset", "Not found in PDF")),
            (False, True, False, ("Not found in dictionary", "Not found in PDF")),
            (False, False, True, ("Not found in dictionary", "Not part of dataset")),
            (
                False,
                False,
                False,
                ("Not found in dictionary", "Not part of dataset", "Not found in PDF"),
            ),
        ],
        ids=[
            "all-three",
            "dict+ds-missing-pdf",
            "dict+pdf-missing-ds",
            "ds+pdf-missing-dict",
            "dict-only",
            "ds-only",
            "pdf-only",
            "none",
        ],
    )
    def test_exact_warnings(
        self,
        d: bool,
        ds: bool,
        p: bool,
        expected_warnings: tuple[str, ...],
    ) -> None:
        result = _compute_warnings(_reg("X", d, ds, p))
        assert result == expected_warnings

    @pytest.mark.parametrize(
        "d,ds,p,is_best",
        [
            (True, True, True, True),
            (True, True, False, False),
            (True, False, True, False),
            (False, True, True, False),
            (True, False, False, False),
            (False, True, False, False),
            (False, False, True, False),
            (False, False, False, False),
        ],
    )
    def test_best_case_flag(self, d: bool, ds: bool, p: bool, is_best: bool) -> None:
        reg = [_reg("X", d, ds, p)]
        result = match_variables(["Check X value."], reg)
        assert len(result) == 1
        assert result[0].best_case is is_best


# =========================================================================
# Determinism
# =========================================================================


class TestDeterminism:
    """Variable matching and warnings must be deterministic across runs."""

    def test_same_input_same_output(self) -> None:
        reg = [
            _reg("AGE", True, True, True),
            _reg("SEX", True, True, False),
            _reg("SITE", False, True, True),
        ]
        evidence = ["AGE and SEX and SITE mentioned."]
        r1 = match_variables(evidence, reg)
        r2 = match_variables(evidence, reg)
        assert r1 == r2

    def test_order_independence_of_evidence(self) -> None:
        """Evidence order should not change matched variables or warnings."""
        reg = [_reg("AGE", True, True, True), _reg("SEX", True, False, True)]
        e1 = ["AGE mentioned here", "SEX mentioned there"]
        e2 = ["SEX mentioned there", "AGE mentioned here"]
        r1 = match_variables(e1, reg)
        r2 = match_variables(e2, reg)
        assert r1 == r2

    def test_registry_builder_determinism(self, tmp_path: Path) -> None:
        """Two runs of build_variable_registry produce identical output."""
        d = tmp_path / "dict"
        d.mkdir()
        (d / "vars.jsonl").write_text(
            "\n".join(
                json.dumps({"Variable": v, "Label": v.lower(), "Type": "char"})
                for v in ("SUBJID", "AGE", "SEX")
            )
            + "\n",
            encoding="utf-8",
        )
        ds = tmp_path / "ds"
        ds.mkdir()
        (ds / "data.jsonl").write_text(
            json.dumps({"SUBJID": "S1", "AGE": 30, "source_file": "f.xlsx"}) + "\n",
            encoding="utf-8",
        )
        pdf = tmp_path / "pdf"
        pdf.mkdir()
        out1 = tmp_path / "out1"
        out2 = tmp_path / "out2"
        r1 = build_variable_registry(d, ds, pdf, out1)
        r2 = build_variable_registry(d, ds, pdf, out2)
        assert r1 == r2
