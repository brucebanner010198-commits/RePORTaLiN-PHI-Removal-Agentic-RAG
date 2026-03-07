"""Regression tests: extractor outputs must match golden files exactly.

Any change to extractor behavior that alters JSONL output will fail these tests.
Golden files live in tests/fixtures/golden/ and are regenerated intentionally only.

Rule: No functional changes to extractors unless these tests still pass.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.schemas import (
    DictionaryRecord,
    ExcelCleanedRecord,
    ExcelOriginalRecord,
    PDFOriginalRecord,
    PDFSectionRecord,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TRIO_MIN = FIXTURES / "trio_min"
GOLDEN = FIXTURES / "golden"

# Keys in PDF records that change between runs (timestamps, etc.)
PDF_VOLATILE_KEYS = {"CreationDate", "ModDate"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSONL file and return list of parsed dicts."""
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines]


def _strip_volatile(record: dict[str, Any], keys: set[str]) -> dict[str, Any]:
    """Recursively remove volatile keys from a record for stable comparison."""
    out: dict[str, Any] = {}
    for k, v in record.items():
        if k in keys:
            continue
        out[k] = _strip_volatile(v, keys) if isinstance(v, dict) else v
    return out


# ---------------------------------------------------------------------------
# Excel extractor regression
# ---------------------------------------------------------------------------


class TestExcelExtractor:
    """Lock extract_data output against golden/excel/."""

    def test_original_matches_golden(self, tmp_path: Path) -> None:
        from scripts.extract_data import process_excel_file

        xlsx = TRIO_MIN / "datasets" / "test_enrollment.xlsx"
        success, count, err = process_excel_file(xlsx, str(tmp_path))
        assert success, f"Extraction failed: {err}"
        assert count == 3

        actual = _load_jsonl(tmp_path / "original" / "test_enrollment.jsonl")
        golden = _load_jsonl(GOLDEN / "excel" / "original" / "test_enrollment.jsonl")
        assert actual == golden

    def test_cleaned_matches_golden(self, tmp_path: Path) -> None:
        from scripts.extract_data import process_excel_file

        xlsx = TRIO_MIN / "datasets" / "test_enrollment.xlsx"
        process_excel_file(xlsx, str(tmp_path))

        actual = _load_jsonl(tmp_path / "cleaned" / "test_enrollment.jsonl")
        golden = _load_jsonl(GOLDEN / "excel" / "cleaned" / "test_enrollment.jsonl")
        assert actual == golden

    def test_cleaned_removes_duplicate_column(self, tmp_path: Path) -> None:
        """Cleaned output must NOT contain the SUBJID2 duplicate column."""
        from scripts.extract_data import process_excel_file

        xlsx = TRIO_MIN / "datasets" / "test_enrollment.xlsx"
        process_excel_file(xlsx, str(tmp_path))

        for record in _load_jsonl(tmp_path / "cleaned" / "test_enrollment.jsonl"):
            assert "SUBJID2" not in record, "Duplicate column SUBJID2 not removed"

    def test_schema_validation(self, tmp_path: Path) -> None:
        from scripts.extract_data import process_excel_file

        xlsx = TRIO_MIN / "datasets" / "test_enrollment.xlsx"
        process_excel_file(xlsx, str(tmp_path))

        for rec in _load_jsonl(tmp_path / "original" / "test_enrollment.jsonl"):
            ExcelOriginalRecord.model_validate(rec)
        for rec in _load_jsonl(tmp_path / "cleaned" / "test_enrollment.jsonl"):
            ExcelCleanedRecord.model_validate(rec)


# ---------------------------------------------------------------------------
# Dictionary extractor regression
# ---------------------------------------------------------------------------


class TestDictionaryExtractor:
    """Lock load_dictionary output against golden/dictionary/."""

    def test_output_matches_golden(self, tmp_path: Path) -> None:
        from scripts.load_dictionary import process_excel_file as process_dict

        xlsx = str(TRIO_MIN / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")
        success = process_dict(xlsx, str(tmp_path), preserve_na=True)
        assert success

        actual = _load_jsonl(tmp_path / "Enrollment" / "Enrollment_table.jsonl")
        golden = _load_jsonl(GOLDEN / "dictionary" / "Enrollment" / "Enrollment_table.jsonl")
        assert actual == golden

    def test_expected_variables_present(self, tmp_path: Path) -> None:
        from scripts.load_dictionary import process_excel_file as process_dict

        xlsx = str(TRIO_MIN / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")
        process_dict(xlsx, str(tmp_path), preserve_na=True)

        records = _load_jsonl(tmp_path / "Enrollment" / "Enrollment_table.jsonl")
        variables = {r["Variable"] for r in records}
        assert variables == {"SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"}

    def test_schema_validation(self, tmp_path: Path) -> None:
        from scripts.load_dictionary import process_excel_file as process_dict

        xlsx = str(TRIO_MIN / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")
        process_dict(xlsx, str(tmp_path), preserve_na=True)

        for rec in _load_jsonl(tmp_path / "Enrollment" / "Enrollment_table.jsonl"):
            DictionaryRecord.model_validate(rec)


# ---------------------------------------------------------------------------
# PDF extractor regression
# ---------------------------------------------------------------------------


class TestPDFExtractor:
    """Lock extract_pdf_data output against golden/pdf/."""

    def test_original_matches_golden(self, tmp_path: Path) -> None:
        from scripts.extract_pdf_data import extract_pdfs_to_jsonl

        result = extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )
        assert not result.get("errors"), f"Errors: {result['errors']}"

        actual = _load_jsonl(tmp_path / "original" / "CRF-ENR_Enrollment.jsonl")
        golden = _load_jsonl(GOLDEN / "pdf" / "original" / "CRF-ENR_Enrollment.jsonl")

        # Strip volatile metadata (CreationDate changes per-run)
        actual_stable = [_strip_volatile(r, PDF_VOLATILE_KEYS) for r in actual]
        golden_stable = [_strip_volatile(r, PDF_VOLATILE_KEYS) for r in golden]
        assert actual_stable == golden_stable

    def test_by_section_matches_golden(self, tmp_path: Path) -> None:
        from scripts.extract_pdf_data import extract_pdfs_to_jsonl

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )

        actual = _load_jsonl(tmp_path / "by_section" / "CRF-ENR_Enrollment.jsonl")
        golden = _load_jsonl(GOLDEN / "pdf" / "by_section" / "CRF-ENR_Enrollment.jsonl")
        assert actual == golden

    def test_schema_validation(self, tmp_path: Path) -> None:
        from scripts.extract_pdf_data import extract_pdfs_to_jsonl

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )

        for rec in _load_jsonl(tmp_path / "original" / "CRF-ENR_Enrollment.jsonl"):
            PDFOriginalRecord.model_validate(rec)
        for rec in _load_jsonl(tmp_path / "by_section" / "CRF-ENR_Enrollment.jsonl"):
            PDFSectionRecord.model_validate(rec)

    def test_text_contains_expected_variables(self, tmp_path: Path) -> None:
        """Verify the PDF extraction captured all expected variable names."""
        from scripts.extract_pdf_data import extract_pdfs_to_jsonl

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )

        records = _load_jsonl(tmp_path / "original" / "CRF-ENR_Enrollment.jsonl")
        all_text = " ".join(r["text"] for r in records)
        for var in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
            assert var in all_text, f"Variable {var} not found in PDF text"
