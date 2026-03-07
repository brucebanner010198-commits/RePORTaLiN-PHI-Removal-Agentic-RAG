#!/usr/bin/env python3
"""Generate golden JSONL outputs by running extractors against trio_min fixtures.

Drives the three extractors with explicit paths so we don't mutate real data.
Outputs land in tests/fixtures/golden/ for regression comparison.

Usage:
    uv run python tests/fixtures/generate_golden.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure project root is on sys.path for imports
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

FIXTURE_DIR = Path(__file__).resolve().parent / "trio_min"
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"


def generate_excel_golden() -> None:
    """Run extract_data.process_excel_file against fixture → golden/excel/."""
    from scripts.extract_data import process_excel_file

    xlsx = FIXTURE_DIR / "datasets" / "test_enrollment.xlsx"
    out = GOLDEN_DIR / "excel"
    out.mkdir(parents=True, exist_ok=True)

    success, count, err = process_excel_file(xlsx, str(out))
    if not success:
        raise RuntimeError(f"Excel extraction failed: {err}")
    print(f"✓ Excel golden: {count} records → {out}")


def generate_dictionary_golden() -> None:
    """Run load_dictionary.process_excel_file against fixture → golden/dictionary/."""
    from scripts.load_dictionary import process_excel_file as process_dict

    xlsx = str(FIXTURE_DIR / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")
    out = str(GOLDEN_DIR / "dictionary")
    Path(out).mkdir(parents=True, exist_ok=True)

    success = process_dict(xlsx, out, preserve_na=True)
    if not success:
        raise RuntimeError("Dictionary extraction failed")
    print(f"✓ Dictionary golden → {out}")


def generate_pdf_golden() -> None:
    """Run extract_pdf_data.extract_pdfs_to_jsonl against fixture → golden/pdf/."""
    from scripts.extract_pdf_data import extract_pdfs_to_jsonl

    pdf_dir = FIXTURE_DIR / "annotated_pdfs"
    out = GOLDEN_DIR / "pdf"
    out.mkdir(parents=True, exist_ok=True)

    result = extract_pdfs_to_jsonl(pdf_dir=pdf_dir, output_dir=out, force=True)
    if result.get("errors"):
        raise RuntimeError(f"PDF extraction errors: {result['errors']}")
    print(f"✓ PDF golden: {result.get('total_chunks', 0)} chunks → {out}")


if __name__ == "__main__":
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    generate_excel_golden()
    generate_dictionary_golden()
    generate_pdf_golden()
    print(f"\n✓ All golden outputs generated in {GOLDEN_DIR}")
