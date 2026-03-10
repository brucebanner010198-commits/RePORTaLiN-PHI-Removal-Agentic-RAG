"""Tests for form schema builder — per-form enriched schema artifacts.

Validates:
  * Schema files created for each PDF with matching dictionary table.
  * Output JSON has required structure: form, version, fields[].
  * Field entries contain name, description, allowed_values, notes.
  * Unmatched PDFs produce schemas with empty field lists.
  * Output is deterministic across runs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.variables.form_schema_builder import build_form_schemas

# ============================================================================
# Fixtures
# ============================================================================

_DICT_RECORDS = [
    {"Variable": "SUBJID", "Label": "Subject Identifier", "Type": "char", "Table": "Enrollment"},
    {"Variable": "AGE", "Label": "Age at Enrollment", "Type": "num", "Table": "Enrollment"},
    {"Variable": "SEX", "Label": "Sex", "Type": "char", "Table": "Enrollment"},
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
def schema_dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Create dictionary JSONL + PDF JSONL dirs for form schema building."""
    dict_dir = tmp_path / "dictionary" / "Enrollment"
    dict_dir.mkdir(parents=True)
    (dict_dir / "Enrollment.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _DICT_RECORDS) + "\n",
        encoding="utf-8",
    )

    pdf_dir = tmp_path / "pdf_extractions"
    pdf_dir.mkdir(parents=True)
    (pdf_dir / "CRF-ENR_Enrollment.jsonl").write_text(
        json.dumps(_PDF_RECORD) + "\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "form_schemas"
    return dict_dir.parent, pdf_dir, out_dir


# ============================================================================
# Tests
# ============================================================================


class TestFormSchemaBuilder:
    """Form schema builder acceptance tests."""

    def test_creates_schema_file(self, schema_dirs: tuple[Path, Path, Path]) -> None:
        dict_dir, pdf_dir, out_dir = schema_dirs
        created = build_form_schemas(dict_dir, pdf_dir, out_dir)
        assert len(created) == 1
        assert created[0].exists()
        assert created[0].suffix == ".json"

    def test_schema_structure(self, schema_dirs: tuple[Path, Path, Path]) -> None:
        dict_dir, pdf_dir, out_dir = schema_dirs
        created = build_form_schemas(dict_dir, pdf_dir, out_dir)
        schema = json.loads(created[0].read_text(encoding="utf-8"))

        assert "form" in schema
        assert "version" in schema
        assert "fields" in schema
        assert isinstance(schema["fields"], list)

    def test_fields_from_dictionary(self, schema_dirs: tuple[Path, Path, Path]) -> None:
        dict_dir, pdf_dir, out_dir = schema_dirs
        created = build_form_schemas(dict_dir, pdf_dir, out_dir)
        schema = json.loads(created[0].read_text(encoding="utf-8"))
        field_names = {f["name"] for f in schema["fields"]}
        assert "SUBJID" in field_names
        assert "AGE" in field_names
        assert "SEX" in field_names

    def test_field_has_required_keys(self, schema_dirs: tuple[Path, Path, Path]) -> None:
        dict_dir, pdf_dir, out_dir = schema_dirs
        created = build_form_schemas(dict_dir, pdf_dir, out_dir)
        schema = json.loads(created[0].read_text(encoding="utf-8"))
        for field in schema["fields"]:
            assert "name" in field
            assert "description" in field
            assert "allowed_values" in field
            assert "notes" in field

    def test_sex_allowed_values_from_pdf(self, schema_dirs: tuple[Path, Path, Path]) -> None:
        """SEX field should pick up Male/Female from PDF text."""
        dict_dir, pdf_dir, out_dir = schema_dirs
        created = build_form_schemas(dict_dir, pdf_dir, out_dir)
        schema = json.loads(created[0].read_text(encoding="utf-8"))
        sex = next(f for f in schema["fields"] if f["name"] == "SEX")
        assert sex["allowed_values"] == ["Male", "Female"]

    def test_deterministic_output(self, schema_dirs: tuple[Path, Path, Path]) -> None:
        dict_dir, pdf_dir, out_dir = schema_dirs
        build_form_schemas(dict_dir, pdf_dir, out_dir)
        run1 = list(out_dir.glob("*.json"))[0].read_text(encoding="utf-8")

        # Second run to different output
        out2 = out_dir.parent / "form_schemas2"
        build_form_schemas(dict_dir, pdf_dir, out2)
        run2 = list(out2.glob("*.json"))[0].read_text(encoding="utf-8")
        assert run1 == run2

    def test_unmatched_pdf_produces_empty_fields(self, tmp_path: Path) -> None:
        """A PDF with no matching dictionary table → schema with empty fields."""
        dict_dir = tmp_path / "dictionary"
        dict_dir.mkdir()
        # No dictionary JSONL files at all

        pdf_dir = tmp_path / "pdf"
        pdf_dir.mkdir()
        (pdf_dir / "UnknownForm.jsonl").write_text(
            json.dumps({"text": "some text", "source": "Unknown.pdf"}) + "\n",
            encoding="utf-8",
        )

        out_dir = tmp_path / "out"
        created = build_form_schemas(dict_dir, pdf_dir, out_dir)
        assert len(created) == 1
        schema = json.loads(created[0].read_text(encoding="utf-8"))
        assert schema["fields"] == []

    def test_no_pdfs_returns_empty(self, tmp_path: Path) -> None:
        """No PDF JSONL files → empty list, no crash."""
        dict_dir = tmp_path / "dict"
        dict_dir.mkdir()
        pdf_dir = tmp_path / "pdf"
        pdf_dir.mkdir()
        out_dir = tmp_path / "out"
        assert build_form_schemas(dict_dir, pdf_dir, out_dir) == []
