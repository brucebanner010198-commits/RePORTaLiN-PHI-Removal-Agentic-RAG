"""Zone enforcement guard — prevents raw-data access from downstream pipeline steps.

Phase 2 acceptance criteria (main.instructions.md §2.1):
  * Indexing refuses any raw inputs.
  * Query service refuses raw paths.
  * Re-identification mapping/keys must never be readable by the LLM runtime.

Usage:
    >>> from scripts.security.zone_guard import assert_clean_zone, assert_not_raw
    >>> assert_clean_zone("/project/data/clean/jsonl/Indo-VAP/dataset.jsonl")  # OK
    >>> assert_not_raw("/project/data/raw/Indo-VAP/datasets/foo.xlsx")         # raises
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Sequence

__all__ = [
    "ZoneViolationError",
    "assert_not_raw",
    "assert_clean_zone",
    "assert_not_keyvault",
    "validate_paths",
]

# ---------------------------------------------------------------------------
# Markers — resolved at import to avoid repeated config reads
# ---------------------------------------------------------------------------
try:
    import config as _cfg
    _RAW_MARKER: str = os.path.realpath(_cfg.RAW_DATA_DIR)
    _CLEAN_MARKER: str = os.path.realpath(_cfg.CLEAN_DIR)
    _INDEX_MARKER: str = os.path.realpath(_cfg.INDEX_DIR)
    _KEYVAULT_MARKER: str = os.path.realpath(_cfg.KEYVAULT_DIR)
except ImportError:
    # Fallback for isolated testing — derive from this file's location
    _PROJECT = str(Path(__file__).resolve().parents[2])
    _RAW_MARKER = os.path.join(_PROJECT, "data", "raw")
    _CLEAN_MARKER = os.path.join(_PROJECT, "data", "clean")
    _INDEX_MARKER = os.path.join(_PROJECT, "data", "index")
    _KEYVAULT_MARKER = os.path.join(_PROJECT, "data", "keyvault")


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
    """Hard-fail if *path* does NOT reside under data/clean/.

    Raises:
        ZoneViolationError: path is outside the clean zone.
    """
    resolved = _resolve(path)
    if not (resolved.startswith(_CLEAN_MARKER + os.sep) or resolved == _CLEAN_MARKER):
        raise ZoneViolationError(
            f"Only clean-zone paths are allowed here. Got: {path}"
        )


def assert_not_keyvault(path: str | Path) -> None:
    """Hard-fail if *path* resides under data/keyvault/.

    The keyvault must never be readable during LLM/query operations.

    Raises:
        ZoneViolationError: path is inside the keyvault.
    """
    resolved = _resolve(path)
    if resolved.startswith(_KEYVAULT_MARKER + os.sep) or resolved == _KEYVAULT_MARKER:
        raise ZoneViolationError(
            f"Keyvault access is forbidden during query/LLM operations: {path}"
        )


def validate_paths(
    paths: Sequence[str | Path],
    *,
    deny_raw: bool = True,
    require_clean: bool = False,
    deny_keyvault: bool = True,
) -> None:
    """Batch-validate a sequence of paths against zone policies.

    Args:
        paths: file or directory paths to check.
        deny_raw: reject any path under data/raw/.
        require_clean: require every path to be under data/clean/.
        deny_keyvault: reject any path under data/keyvault/.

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
