#!/usr/bin/env python3
"""Generate golden outputs from the synthetic Trio fixture set.

This script runs the active extraction modules against
``tests/fixtures/trio_min/`` and writes deterministic golden outputs under
``tests/fixtures/golden/`` for regression comparison.

Generated golden directories:
- ``golden/excel/``
- ``golden/dictionary/``
- ``golden/pdf/``

Design rules:
- Fixture inputs are synthetic and isolated from real project data.
- Golden outputs are regenerated only from explicit fixture paths.
- The script uses the current extraction package layout under
  ``scripts.extraction.*``.
- Output directories are created explicitly before generation.

Usage:
    uv run python tests/fixtures/generate_golden.py
"""

from __future__ import annotations

from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parent / "trio_min"
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"
EXCEL_GOLDEN_DIR = GOLDEN_DIR / "excel"
DICTIONARY_GOLDEN_DIR = GOLDEN_DIR / "dictionary"
PDF_GOLDEN_DIR = GOLDEN_DIR / "pdf"


def ensure_golden_directories() -> None:
    """Create the canonical golden-output directory structure."""
    for directory in (GOLDEN_DIR, EXCEL_GOLDEN_DIR, DICTIONARY_GOLDEN_DIR, PDF_GOLDEN_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def generate_excel_golden() -> Path:
    """Run the dataset extractor against the fixture workbook."""
    from scripts.extraction.extract_dataset import process_excel_file

    workbook_path = FIXTURE_DIR / "datasets" / "test_enrollment.xlsx"
    success, record_count, error_message = process_excel_file(workbook_path, str(EXCEL_GOLDEN_DIR))
    if not success:
        raise RuntimeError(f"Excel extraction failed: {error_message}")

    print(f"✓ Excel golden: {record_count} records → {EXCEL_GOLDEN_DIR}")
    return EXCEL_GOLDEN_DIR


def generate_dictionary_golden() -> Path:
    """Run the dictionary extractor against the fixture workbook."""
    from scripts.extraction.load_dictionary import process_excel_file as process_dictionary_file

    workbook_path = FIXTURE_DIR / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx"
    success = process_dictionary_file(
        str(workbook_path), str(DICTIONARY_GOLDEN_DIR), preserve_na=True
    )
    if not success:
        raise RuntimeError("Dictionary extraction failed")

    print(f"✓ Dictionary golden → {DICTIONARY_GOLDEN_DIR}")
    return DICTIONARY_GOLDEN_DIR


def generate_pdf_golden() -> Path:
    """Run the PDF extractor against the fixture PDF directory."""
    from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

    pdf_dir = FIXTURE_DIR / "annotated_pdfs"
    result = extract_pdfs_to_jsonl(pdf_dir=pdf_dir, output_dir=PDF_GOLDEN_DIR, force=True)
    if result.get("errors"):
        raise RuntimeError(f"PDF extraction errors: {result['errors']}")

    print(f"✓ PDF golden: {result.get('total_chunks', 0)} chunks → {PDF_GOLDEN_DIR}")
    return PDF_GOLDEN_DIR


def main() -> None:
    """Generate all golden outputs from the synthetic Trio fixture set."""
    ensure_golden_directories()
    generate_excel_golden()
    generate_dictionary_golden()
    generate_pdf_golden()
    print(f"\n✓ All golden outputs generated in {GOLDEN_DIR}")


if __name__ == "__main__":
    main()
