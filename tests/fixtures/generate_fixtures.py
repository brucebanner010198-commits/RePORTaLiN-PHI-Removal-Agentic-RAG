#!/usr/bin/env python3
"""Generate synthetic Trio fixture files for regression testing.

Creates minimal Excel datasets, a data dictionary, and a PDF in tests/fixtures/trio_min/.
All data is synthetic — NO real PHI. Run once to regenerate fixtures.

Usage:
    uv run python tests/fixtures/generate_fixtures.py
"""

from pathlib import Path

import pandas as pd
from fpdf import FPDF  # type: ignore[import-untyped]

FIXTURE_DIR = Path(__file__).parent / "trio_min"
GOLDEN_DIR = Path(__file__).parent / "golden"


def create_dataset_excel() -> None:
    """Create test_enrollment.xlsx with 3 rows, including a duplicate column."""
    df = pd.DataFrame(
        {
            "SUBJID": ["SUBJ-001", "SUBJ-002", "SUBJ-003"],
            "AGE": [45, 62, 38],
            "SEX": ["M", "F", "M"],
            "ENROLLDT": pd.to_datetime(["2024-01-15", "2024-02-20", "2024-03-10"]),
            "SITE": ["Site_A", "Site_B", "Site_A"],
            # Duplicate column — identical to SUBJID, should be removed in cleaned output
            "SUBJID2": ["SUBJ-001", "SUBJ-002", "SUBJ-003"],
        }
    )
    out = FIXTURE_DIR / "datasets" / "test_enrollment.xlsx"
    df.to_excel(out, index=False, engine="openpyxl")
    print(f"✓ Created {out}")


def create_dictionary_excel() -> None:
    """Create RePORT_DEB_to_Tables_mapping.xlsx with one sheet, one table."""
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
    out = FIXTURE_DIR / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx"
    df.to_excel(out, sheet_name="Enrollment", index=False, engine="openpyxl")
    print(f"✓ Created {out}")


def create_annotated_pdf() -> None:
    """Create a minimal 1-page PDF simulating an annotated clinical form."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "CRF-ENR: Enrollment Form", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 11)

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

    out = FIXTURE_DIR / "annotated_pdfs" / "CRF-ENR_Enrollment.pdf"
    pdf.output(str(out))
    print(f"✓ Created {out}")


if __name__ == "__main__":
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    create_dataset_excel()
    create_dictionary_excel()
    create_annotated_pdf()
    print("\n✓ All fixtures generated in", FIXTURE_DIR)
