"""Shared I/O primitives for the RePORTaLiN extraction and processing pipeline.

This sub-package provides canonical, crash-safe file-writing utilities and
file-discovery helpers used across extraction, intake, variable-building,
and vector-DB modules.  By centralizing these primitives every module in the
pipeline uses the same battle-tested atomic-write strategy (write to a
``NamedTemporaryFile`` sibling → ``Path.replace()`` on success) and the
same junk-file filtering logic.

Modules in this package:

``atomic_writes``
    Atomic file-write helpers for JSONL, JSON, plain text, and
    ``pandas.DataFrame``-to-JSONL conversion.

``discovery``
    File-discovery helpers that skip hidden files, OS junk, and Excel
    lock files, then return a sorted, deterministic list of paths.

Example usage::

    from scripts.extraction.io import (
        atomic_write_jsonl,
        atomic_write_json,
        atomic_write_text,
        atomic_write_dataframe_jsonl,
        discover_files,
        load_jsonl,
    )
"""

from scripts.extraction.io.atomic_writes import (
    ATOMIC_WRITE_SUFFIX,
    FILE_ENCODING,
    JSONL_EXT,
    atomic_write_dataframe_jsonl,
    atomic_write_json,
    atomic_write_jsonl,
    atomic_write_text,
    load_jsonl,
)
from scripts.extraction.io.date_parse import (
    DMY_VARIABLES,
    ParsedDate,
    is_dmy_variable,
    jitter_date,
    mask_to_year,
    parse_date,
    value_looks_like_date,
)
from scripts.extraction.io.discovery import (
    DEFAULT_JUNK_FILENAMES,
    SUPPORTED_TABULAR_EXTENSIONS,
    discover_files,
)

__all__ = [
    # Atomic write helpers
    "atomic_write_jsonl",
    "atomic_write_json",
    "atomic_write_text",
    "atomic_write_dataframe_jsonl",
    "load_jsonl",
    # Constants
    "ATOMIC_WRITE_SUFFIX",
    "FILE_ENCODING",
    "JSONL_EXT",
    # Date parsing
    "ParsedDate",
    "is_dmy_variable",
    "jitter_date",
    "mask_to_year",
    "parse_date",
    "value_looks_like_date",
    # Discovery
    "discover_files",
    "DEFAULT_JUNK_FILENAMES",
    "SUPPORTED_TABULAR_EXTENSIONS",
]
