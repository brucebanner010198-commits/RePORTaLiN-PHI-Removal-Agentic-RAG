"""Canonical extraction package for RePORTaLiN.

This package exposes the single supported extraction entry points for the
active single-study, local-first pipeline:

- ``load_study_dictionary``: parse dictionary/mapping files into structured JSONL
- ``extract_datasets_to_session_tmp``: extract sensitive tabular study data into
  a secure temporary workspace for sanitization
- ``extract_pdfs_to_jsonl``: extract annotated study PDFs into flat JSONL files

This package is the only supported extraction namespace. Legacy root-level
module paths and deprecated compatibility shims are not part of the active
architecture.

Example:
    >>> from scripts.extraction import load_study_dictionary
    >>> from scripts.extraction import extract_datasets_to_session_tmp
    >>> from scripts.extraction import extract_pdfs_to_jsonl
"""


def __getattr__(name):
    """Lazy import for extraction functions."""
    if name == "load_study_dictionary":
        from .load_dictionary import load_study_dictionary

        return load_study_dictionary
    elif name == "extract_datasets_to_session_tmp":
        from .extract_dataset import extract_datasets_to_session_tmp

        return extract_datasets_to_session_tmp
    elif name == "extract_pdfs_to_jsonl":
        from .extract_pdf_data import extract_pdfs_to_jsonl

        return extract_pdfs_to_jsonl
    elif name == "clean_duplicate_variables":
        from .extract_pdf_data import clean_duplicate_variables

        return clean_duplicate_variables
    elif name == "clean_and_deploy_pdf_variables":
        from .clean_pdf_variables import clean_and_deploy_pdf_variables

        return clean_and_deploy_pdf_variables
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "load_study_dictionary",
    "extract_datasets_to_session_tmp",
    "extract_pdfs_to_jsonl",
    "clean_duplicate_variables",
    "clean_and_deploy_pdf_variables",
]
