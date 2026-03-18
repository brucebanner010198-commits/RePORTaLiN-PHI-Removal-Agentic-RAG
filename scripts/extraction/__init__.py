"""Unified extraction package for RePORTaLiN.

This package consolidates all extraction logic into a single namespace:

- ``load_dictionary``: Parse and validate data dictionary Excel files
- ``extract_dataset``: Canonical dataset extraction (secure temp dir)
- ``extract_pdf_data``: Convert annotated PDFs to JSONL format

Public API:
    - load_study_dictionary: Parse data dictionary Excel → JSON
    - extract_datasets_to_session_tmp: Extract datasets to secure OS temp dir
    - extract_excel_to_jsonl: Legacy shim (deprecated)
    - extract_pdfs_to_jsonl: Convert annotated PDFs → JSONL records

Example:
    >>> from scripts.extraction import load_study_dictionary
    >>> from scripts.extraction.extract_dataset import extract_datasets_to_session_tmp
"""


def __getattr__(name):
    """Lazy import for extraction functions."""
    if name == "load_study_dictionary":
        from .load_dictionary import load_study_dictionary

        return load_study_dictionary
    elif name == "extract_datasets_to_session_tmp":
        from .extract_dataset import extract_datasets_to_session_tmp

        return extract_datasets_to_session_tmp
    elif name == "extract_excel_to_jsonl":
        from .extract_dataset import extract_excel_to_jsonl

        return extract_excel_to_jsonl
    elif name == "extract_pdfs_to_jsonl":
        from .extract_pdf_data import extract_pdfs_to_jsonl

        return extract_pdfs_to_jsonl
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "load_study_dictionary",
    "extract_datasets_to_session_tmp",
    "extract_excel_to_jsonl",
    "extract_pdfs_to_jsonl",
]
