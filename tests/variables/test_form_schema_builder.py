"""Tests for form schema enrichment — now integrated into the variable registry.

Form schemas are intermediate data used only during registry construction.
They are NOT persisted as separate output files. This test validates that
the rich metadata (description, allowed_values, notes) that form schemas
used to provide is now available directly in the registry.

The form_schema_builder module still exists as internal utility code but
is no longer a public API or a standalone pipeline step.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.variables.registry_builder import build_variable_registry

# ============================================================================
# Fixtures
# ============================================================================

_DICT_RECORDS = [
    {"Variable": "SUBJID", "Label": "Subject Identifier", "Type": "char", "Table": "Enrollment"},
    {"Variable": "AGE", "Label": "Age at Enrollment", "Type": "num", "Table": "Enrollment"},
    {"Variable": "SEX", "Label": "Sex", "Type": "char", "Table": "Enrollment"},
]

_DATASET_RECORDS = [
    {
        "SUBJID": "SUBJ-001",
        "AGE": 45,
        "SEX": "M",
        "source_file": "test.xlsx",
    },
]

_PDF_TEXT = (
    "CRF-ENR: Enrollment Form\n"
    "SUBJID: Subject Identifier (text, required)\n"
    "AGE: Age at enrollment in years (numeric)\n"
    "SEX: Sex of subject Male / Female (coded)"
)

_PDF_RECORD = {
    "source": "CRF-ENR_Enrollment.pdf",
    "form_code": "ENR",
    "form_title": "Enrollment Form",
    "text": _PDF_TEXT,
    "metadata": {"source_type": "pdf"},
}


@pytest.fixture()
def trio_dirs(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Create dictionary JSONL + dataset JSONL + PDF JSONL dirs."""
    dict_dir = tmp_path / "dictionary" / "Enrollment"
    dict_dir.mkdir(parents=True)
    (dict_dir / "Enrollment.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _DICT_RECORDS) + "\n",
        encoding="utf-8",
    )

    dataset_dir = tmp_path / "dataset"
    dataset_dir.mkdir(parents=True)
    (dataset_dir / "test.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _DATASET_RECORDS) + "\n",
        encoding="utf-8",
    )

    pdf_dir = tmp_path / "pdf_extractions"
    pdf_dir.mkdir(parents=True)
    (pdf_dir / "CRF-ENR_Enrollment.jsonl").write_text(
        json.dumps(_PDF_RECORD) + "\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "variables"
    return dict_dir.parent, dataset_dir, pdf_dir, out_dir


# ============================================================================
# Tests — rich metadata from registry replaces form schemas
# ============================================================================


class TestFormSchemaEnrichmentInRegistry:
    """Validates that form schema enrichment is now part of the registry."""

    def test_registry_has_description(self, trio_dirs: tuple[Path, Path, Path, Path]) -> None:
        dict_dir, dataset_dir, pdf_dir, out_dir = trio_dirs
        registry = build_variable_registry(dict_dir, dataset_dir, pdf_dir, out_dir)
        by_name = {r["variable"]: r for r in registry}
        assert by_name["SUBJID"]["description"] == "Subject Identifier"
        assert by_name["AGE"]["description"] == "Age at Enrollment"
        assert by_name["SEX"]["description"] == "Sex"

    def test_registry_has_allowed_values_from_pdf(
        self, trio_dirs: tuple[Path, Path, Path, Path]
    ) -> None:
        """SEX field should pick up Male/Female from PDF text."""
        dict_dir, dataset_dir, pdf_dir, out_dir = trio_dirs
        registry = build_variable_registry(dict_dir, dataset_dir, pdf_dir, out_dir)
        sex = next(r for r in registry if r["variable"] == "SEX")
        assert sex["allowed_values"] == ["Male", "Female"]

    def test_registry_has_notes_with_type(self, trio_dirs: tuple[Path, Path, Path, Path]) -> None:
        dict_dir, dataset_dir, pdf_dir, out_dir = trio_dirs
        registry = build_variable_registry(dict_dir, dataset_dir, pdf_dir, out_dir)
        by_name = {r["variable"]: r for r in registry}
        assert "Type: char" in (by_name["SUBJID"]["notes"] or "")
        assert "Type: num" in (by_name["AGE"]["notes"] or "")

    def test_no_separate_schema_files(self, trio_dirs: tuple[Path, Path, Path, Path]) -> None:
        """No .schema.json files should be generated."""
        dict_dir, dataset_dir, pdf_dir, out_dir = trio_dirs
        build_variable_registry(dict_dir, dataset_dir, pdf_dir, out_dir)
        schema_files = list(out_dir.rglob("*.schema.json"))
        assert schema_files == []

    def test_deterministic_output(self, trio_dirs: tuple[Path, Path, Path, Path]) -> None:
        dict_dir, dataset_dir, pdf_dir, out_dir = trio_dirs
        run1 = build_variable_registry(dict_dir, dataset_dir, pdf_dir, out_dir)
        out2 = out_dir.parent / "variables2"
        run2 = build_variable_registry(dict_dir, dataset_dir, pdf_dir, out2)
        assert run1 == run2

    def test_empty_pdf_still_works(self, tmp_path: Path) -> None:
        """Registry with no PDFs still produces description and notes from dictionary."""
        dict_dir = tmp_path / "dict"
        dict_dir.mkdir()
        (dict_dir / "vars.jsonl").write_text(
            json.dumps({"Variable": "BPDIA", "Label": "Diastolic BP", "Type": "num"}) + "\n",
            encoding="utf-8",
        )
        ds = tmp_path / "ds"
        ds.mkdir()
        pdf = tmp_path / "pdf"
        pdf.mkdir()
        out = tmp_path / "out"
        result = build_variable_registry(dict_dir, ds, pdf, out)
        assert result[0]["description"] == "Diastolic BP"
        assert "Type: num" in (result[0]["notes"] or "")
        assert result[0]["allowed_values"] is None

    def test_dataset_only_var_has_null_description(self, tmp_path: Path) -> None:
        """Variables only in datasets have null description."""
        d = tmp_path / "dict"
        d.mkdir()
        ds = tmp_path / "ds"
        ds.mkdir()
        (ds / "data.jsonl").write_text(
            json.dumps({"CUSTOM_COL": "val", "source_file": "f.xlsx"}) + "\n",
            encoding="utf-8",
        )
        pdf = tmp_path / "pdf"
        pdf.mkdir()
        out = tmp_path / "out"
        result = build_variable_registry(d, ds, pdf, out)
        r = next(x for x in result if x["variable"] == "CUSTOM_COL")
        assert r["description"] is None
        assert r["allowed_values"] is None
        assert r["notes"] is None
