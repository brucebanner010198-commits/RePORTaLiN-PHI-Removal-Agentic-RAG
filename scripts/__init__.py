"""Canonical scripts package for RePORTaLiN.

This package exposes the narrow top-level processing boundary for the active
single-study, privacy-first, local-first runtime. Most runtime logic now lives
in focused subpackages such as ``scripts.extraction``, ``scripts.security``,
``scripts.rag``, ``scripts.llm``, and ``scripts.vector_db``.

Top-level public API:
- ``load_study_dictionary``: load the study dictionary into clean JSONL outputs
- ``extract_datasets_to_session_tmp``: extract raw tabular datasets into a
  sensitive temp workspace
- ``extract_excel_to_jsonl``: backward-compatible alias to dataset extraction
- ``extract_pdfs_to_jsonl``: extract annotated PDFs into JSONL outputs
- ``__version__``: package version marker from the repository root

Design rules:
- Top-level imports stay lazy so importing ``scripts`` does not force heavy
  optional dependencies.
- Only the current top-level runtime surface is exported here.
- Extraction functions resolve from ``scripts.extraction.*``, not legacy
  flat-module paths.
- Unknown attributes must raise a normal ``AttributeError``.
"""

from __future__ import annotations

__all__ = [
    "load_study_dictionary",
    "extract_datasets_to_session_tmp",
    "extract_excel_to_jsonl",
    "extract_pdfs_to_jsonl",
    "__version__",
]


def __getattr__(name: str):
    """Lazily resolve the supported top-level scripts API."""
    if name == "load_study_dictionary":
        from .extraction.load_dictionary import load_study_dictionary

        return load_study_dictionary
    if name == "extract_datasets_to_session_tmp":
        from .extraction.extract_dataset import extract_datasets_to_session_tmp

        return extract_datasets_to_session_tmp
    if name == "extract_excel_to_jsonl":
        from .extraction.extract_dataset import extract_excel_to_jsonl

        return extract_excel_to_jsonl
    if name == "extract_pdfs_to_jsonl":
        from .extraction.extract_pdf_data import extract_pdfs_to_jsonl

        return extract_pdfs_to_jsonl
    if name == "__version__":
        from __version__ import __version__

        return __version__
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Return the stable public surface for interactive discovery."""
    return sorted(__all__)
