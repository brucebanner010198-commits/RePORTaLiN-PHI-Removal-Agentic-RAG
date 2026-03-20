#!/usr/bin/env python3
"""Generate synthetic Trio fixture files for regression testing.

This script generates the canonical synthetic Trio fixture set under
``tests/fixtures/trio_min/`` for regression and integration tests.

Generated artifacts:
- ``datasets/test_enrollment.xlsx``
- ``data_dictionary/RePORT_DEB_to_Tables_mapping.xlsx``
- ``annotated_pdfs/CRF-ENR_Enrollment.pdf``

Design rules:
- All fixture data is synthetic. No real PHI is allowed.
- The directory structure is created explicitly before files are written.
- The dataset fixture includes one duplicate column so extraction/cleanup tests
  can verify duplicate-column removal behavior.
- The PDF fixture stays small and deterministic.

Usage:
    uv run python tests/fixtures/generate_fixtures.py
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from fpdf import FPDF  # type: ignore[import-untyped]

FIXTURE_DIR = Path(__file__).resolve().parent / "trio_min"
DATASETS_DIR = FIXTURE_DIR / "datasets"
DATA_DICTIONARY_DIR = FIXTURE_DIR / "data_dictionary"
ANNOTATED_PDFS_DIR = FIXTURE_DIR / "annotated_pdfs"

DATASET_FILENAME = "test_enrollment.xlsx"
DICTIONARY_FILENAME = "RePORT_DEB_to_Tables_mapping.xlsx"
PDF_FILENAME = "CRF-ENR_Enrollment.pdf"


def ensure_fixture_directories() -> None:
    """Create the canonical Trio fixture directory structure."""
    for directory in (FIXTURE_DIR, DATASETS_DIR, DATA_DICTIONARY_DIR, ANNOTATED_PDFS_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def create_dataset_excel() -> Path:
    """Create a small enrollment dataset fixture with one duplicate column."""
    df = pd.DataFrame(
        {
            "SUBJID": ["SUBJ-001", "SUBJ-002", "SUBJ-003"],
            "AGE": [45, 62, 38],
            "SEX": ["M", "F", "M"],
            "ENROLLDT": pd.to_datetime(["2024-01-15", "2024-02-20", "2024-03-10"]),
            "SITE": ["Site_A", "Site_B", "Site_A"],
            "SUBJID2": ["SUBJ-001", "SUBJ-002", "SUBJ-003"],
        }
    )
    output_path = DATASETS_DIR / DATASET_FILENAME
    df.to_excel(output_path, index=False, engine="openpyxl")
    print(f"✓ Created {output_path}")
    return output_path


def create_dictionary_excel() -> Path:
    """Create a minimal study dictionary fixture workbook."""
    df = pd.DataFrame(
        {
            "Variable": ["SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"],
            "Label": [
                "Subject Identifier",
                "Age at Enrollment",
                "Sex",
                "Enrollment Date",
                "Study Site",
            ],
            "Type": ["char", "num", "char", "date", "char"],
            "Table": ["Enrollment"] * 5,
        }
    )
    output_path = DATA_DICTIONARY_DIR / DICTIONARY_FILENAME
    df.to_excel(output_path, sheet_name="Enrollment", index=False, engine="openpyxl")
    print(f"✓ Created {output_path}")
    return output_path


def create_annotated_pdf() -> Path:
    """Create a deterministic one-page PDF simulating an annotated CRF."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "CRF-ENR: Enrollment Form", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)

    lines = [
        "Section: Demographics",
        "SUBJID: Subject Identifier (text, required)",
        "AGE: Age at enrollment in years (numeric, required)",
        "SEX: Sex of subject M/F (coded, required)",
        "",
        "Section: Study Information",
        "ENROLLDT: Date of enrollment (date, required)",
        "SITE: Study site identifier (text, required)",
    ]
    for line in lines:
        pdf.cell(0, 7, line, new_x="LMARGIN", new_y="NEXT")

    output_path = ANNOTATED_PDFS_DIR / PDF_FILENAME
    pdf.output(str(output_path))
    print(f"✓ Created {output_path}")
    return output_path


def main() -> None:
    """Generate the full synthetic Trio fixture set."""
    ensure_fixture_directories()
    create_dataset_excel()
    create_dictionary_excel()
    create_annotated_pdf()
    print(f"\n✓ All fixtures generated in {FIXTURE_DIR}")


if __name__ == "__main__":
    main()
