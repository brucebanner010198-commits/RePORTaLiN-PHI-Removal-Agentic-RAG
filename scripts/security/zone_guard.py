"""Zone enforcement guard — prevents raw-data access from downstream pipeline steps.

Phase 2 acceptance criteria (main.instructions.md §2.1):
  * Indexing refuses any raw inputs.
  * Query service refuses raw paths.
  * Re-identification mapping/keys must never be readable by the LLM runtime.

Data zone layout (study-scoped under output/{STUDY}/):
  * data/raw/                           — raw Trio files (PHI).  Deny always in downstream stages.
  * output/{STUDY}/clean/               — de-identified JSONL, audit, variables.  Required for indexing/query.
  * output/{STUDY}/index/               — search indexes (built from clean only).
  * output/{STUDY}/keyvault/            — encrypted PHI mappings.  Deny during LLM/query operations.
  * output/session_tmp/                 — ephemeral session data (shared).
  * output/vector_db/                   — shared vector DB backend.

Usage:
    >>> from scripts.security.zone_guard import assert_clean_zone, assert_not_raw
    >>> assert_clean_zone("/project/output/Indo-VAP/clean/jsonl/dataset.jsonl")  # OK
    >>> assert_not_raw("/project/data/raw/Indo-VAP/datasets/foo.xlsx")           # raises
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

__all__ = [
    "ZoneViolationError",
    "assert_not_raw",
    "assert_clean_zone",
    "assert_output_zone",
    "assert_not_keyvault",
    "assert_output_not_in_data",
    "validate_paths",
]

# ---------------------------------------------------------------------------
# Markers — resolved at import to avoid repeated config reads
# ---------------------------------------------------------------------------
# The clean zone is now study-scoped: output/{STUDY}/clean/.
# CLEAN_MARKER points to the study-scoped clean dir for the active study.
# KEYVAULT_MARKER points to the study-scoped keyvault dir.
# INDEX_MARKER is unused but kept for consistency.
try:
    import config as _cfg

    _RAW_MARKER: str = os.path.realpath(_cfg.RAW_DATA_DIR)
    _DATA_MARKER: str = os.path.realpath(_cfg.DATA_DIR)
    _CLEAN_MARKER: str = os.path.realpath(_cfg.STUDY_CLEAN_DIR)
    _OUTPUT_MARKER: str = os.path.realpath(_cfg.OUTPUT_DIR)
    _KEYVAULT_MARKER: str = os.path.realpath(_cfg.STUDY_KEYVAULT_DIR)
except ImportError:
    # Fallback for isolated testing — derive from this file's location
    _PROJECT = str(Path(__file__).resolve().parents[2])
    _RAW_MARKER = os.path.join(_PROJECT, "data", "raw")
    _DATA_MARKER = os.path.join(_PROJECT, "data")
    _CLEAN_MARKER = os.path.join(_PROJECT, "output")  # conservative fallback
    _OUTPUT_MARKER = os.path.join(_PROJECT, "output")
    _KEYVAULT_MARKER = os.path.join(_PROJECT, "output", "keyvault")


class ZoneViolationError(PermissionError):
    """Raised when code attempts to access a forbidden data zone."""


def _resolve(p: str | Path) -> str:
    return os.path.realpath(str(p))


def assert_not_raw(path: str | Path) -> None:
    """Hard-fail if *path* resides under data/raw/.

    Raises:
        ZoneViolationError: path is inside the raw vault.
    """
    resolved = _resolve(path)
    if resolved.startswith(_RAW_MARKER + os.sep) or resolved == _RAW_MARKER:
        raise ZoneViolationError(
            f"Access to raw data zone is forbidden at this pipeline stage: {path}"
        )


def assert_clean_zone(path: str | Path) -> None:
    """Hard-fail if *path* does NOT reside under output/{STUDY}/clean/.

    Raises:
        ZoneViolationError: path is outside the clean zone.
    """
    resolved = _resolve(path)
    if not (resolved.startswith(_CLEAN_MARKER + os.sep) or resolved == _CLEAN_MARKER):
        raise ZoneViolationError(f"Only clean-zone paths are allowed here. Got: {path}")


def assert_not_keyvault(path: str | Path) -> None:
    """Hard-fail if *path* resides under output/{STUDY}/keyvault/.

    The keyvault must never be readable during LLM/query operations.

    Raises:
        ZoneViolationError: path is inside the keyvault.
    """
    resolved = _resolve(path)
    if resolved.startswith(_KEYVAULT_MARKER + os.sep) or resolved == _KEYVAULT_MARKER:
        raise ZoneViolationError(
            f"Keyvault access is forbidden during query/LLM operations: {path}"
        )


def assert_output_not_in_data(path: str | Path) -> None:
    """Hard-fail if *path* is under data/ — processed output must go to output/.

    The data/ directory is reserved exclusively for raw study data (data/raw/).
    All processed artifacts (clean JSONL, indexes, keyvault, session data, etc.)
    must be written under output/.

    Raises:
        ZoneViolationError: path is inside the data directory.
    """
    resolved = _resolve(path)
    if resolved.startswith(_DATA_MARKER + os.sep) or resolved == _DATA_MARKER:
        raise ZoneViolationError(
            f"Writing processed output into data/ is forbidden. "
            f"All output must go under output/. Got: {path}"
        )


def assert_output_zone(path: str | Path) -> None:
    """Hard-fail if *path* is not under output/, or is in raw/keyvault.

    Used for chunking inputs that may span multiple output sub-trees
    (clean JSONL, data dictionary mappings, etc.) but must never touch
    raw data or encrypted keyvault artefacts.

    Raises:
        ZoneViolationError: path is outside output/ or in a forbidden sub-zone.
    """
    resolved = _resolve(path)
    # Must be under output/
    if not (resolved.startswith(_OUTPUT_MARKER + os.sep) or resolved == _OUTPUT_MARKER):
        raise ZoneViolationError(f"Only paths under output/ are allowed here. Got: {path}")
    # Must not be in raw or keyvault
    if resolved.startswith(_RAW_MARKER + os.sep) or resolved == _RAW_MARKER:
        raise ZoneViolationError(
            f"Access to raw data zone is forbidden at this pipeline stage: {path}"
        )
    if resolved.startswith(_KEYVAULT_MARKER + os.sep) or resolved == _KEYVAULT_MARKER:
        raise ZoneViolationError(
            f"Access to keyvault zone is forbidden at this pipeline stage: {path}"
        )


def validate_paths(
    paths: Sequence[str | Path],
    *,
    deny_raw: bool = True,
    require_clean: bool = False,
    deny_keyvault: bool = True,
    deny_data_output: bool = False,
) -> None:
    """Batch-validate a sequence of paths against zone policies.

    Args:
        paths: file or directory paths to check.
        deny_raw: reject any path under data/raw/.
        require_clean: require every path to be under output/{STUDY}/clean/.
        deny_keyvault: reject any path under output/{STUDY}/keyvault/.
        deny_data_output: reject any path under data/ (prevents writing
            processed artifacts into the raw data directory).

    Raises:
        ZoneViolationError: on first violation found.
    """
    for p in paths:
        if deny_raw:
            assert_not_raw(p)
        if require_clean:
            assert_clean_zone(p)
        if deny_keyvault:
            assert_not_keyvault(p)
        if deny_data_output:
            assert_output_not_in_data(p)
        assert_output_zone(p)
