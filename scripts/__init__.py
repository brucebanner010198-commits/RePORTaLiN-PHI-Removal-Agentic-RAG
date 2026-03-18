"""Clinical research data processing package for RePORTaLiN.

This package provides the core data processing functionality for the RePORTaLiN
(Report India) clinical study pipeline. It contains modules for loading data
dictionaries, extracting raw data from Excel files, sanitizing PHI, building
variable registries, and ingesting data into vector databases for semantic search.

Package Architecture:
    The scripts package is organized into functional subpackages:

    **Core Pipeline Modules** (top-level):
        - load_dictionary: Parse and validate data dictionary Excel files
        - extract_dataset: Canonical dataset extraction (secure temp dir)
        - extract_pdf_data: Convert annotated PDFs to JSONL format

    **Utility Subpackages**:
        - utils/: Logging system
        - vector_db/: Document chunking (JSONL + PDF)
        - llm/: Multi-provider LLM adapters
        - security/: PHI sanitizer, PHI gate, zone guard, keyvault
        - variables/: Variable registry, form schema builder, variable matcher
        - api/: FastAPI query pipeline and models

Public API:
    The package exposes primary functions for the main pipeline:

    - load_study_dictionary: Parse data dictionary Excel → JSON
    - extract_datasets_to_session_tmp: Extract datasets to secure OS temp dir
    - extract_pdfs_to_jsonl: Convert annotated PDFs → JSONL records

    Legacy shim (deprecated):
    - extract_excel_to_jsonl: Delegates to extract_datasets_to_session_tmp

Module Attributes:
    __version__ (str): Current package version from __version__.py
    __all__ (list): Explicitly exported symbols for `from scripts import *`

Example:
    >>> # Import core pipeline functions
    >>> from scripts import load_study_dictionary
    >>> from scripts.extract_dataset import extract_datasets_to_session_tmp
    >>>
    >>> # Load data dictionary (Step 0)
    >>> load_study_dictionary(
    ...     file_path='data/raw/Indo-VAP/data_dictionary/RePORT_DEB_to_Tables_mapping.xlsx',
    ...     json_output_dir='output/Indo-VAP/clean/jsonl/data_dictionary_mappings'
    ... )  # doctest: +SKIP

Notes:
    - This __init__.py establishes the public API for the scripts package
    - Only load_dictionary, extract_dataset, and extract_pdf_data are exposed at the top level
    - Other modules (vector_db, security, etc.) must be imported explicitly
    - Version is imported from root __version__.py for consistency
    - Data processing imports are lazy to allow importing subpackages without pandas

See Also:
    main.py: Orchestrates the pipeline using these functions
    config.py: Provides configuration for all scripts
    scripts.security.phi_sanitizer: Canonical PHI sanitization (Phase 6)
    scripts.vector_db: Vector database ingestion (subpackage)
"""


# Lazy imports to allow importing subpackages without requiring all dependencies
# Core data processing functions require pandas - import on demand
def __getattr__(name):
    """Lazy import for data processing functions that require pandas."""
    if name == "load_study_dictionary":
        from .load_dictionary import load_study_dictionary

        return load_study_dictionary
    elif name == "extract_datasets_to_session_tmp":
        from .extract_dataset import extract_datasets_to_session_tmp

        return extract_datasets_to_session_tmp
    elif name == "extract_excel_to_jsonl":
        # Backward-compatible — re-export the deprecated shim
        from .extract_dataset import extract_excel_to_jsonl

        return extract_excel_to_jsonl
    elif name == "extract_pdfs_to_jsonl":
        from .extract_pdf_data import extract_pdfs_to_jsonl

        return extract_pdfs_to_jsonl
    elif name == "__version__":
        from __version__ import __version__

        return __version__
    raise AttributeError(f"module 'scripts' has no attribute '{name}'")


__all__ = [
    "load_study_dictionary",
    "extract_datasets_to_session_tmp",
    "extract_excel_to_jsonl",
    "extract_pdfs_to_jsonl",
]
