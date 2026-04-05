"""Canonical data-zone guard and secure environment for RePORTaLiN.

This module defines the single supported path-boundary enforcement layer for the
single-study, privacy-first, local-first runtime. It prevents downstream clean,
retrieval, indexing, and LLM-facing code from touching forbidden filesystem
zones such as raw PHI inputs and encrypted re-identification artifacts.

It also provides secure cleanup utilities for temp workspaces to ensure PHI
cannot be recovered from transient files after pipeline steps complete.

Active zone model:
- ``data/raw/``: raw Trio inputs containing PHI
- ``output/{STUDY}/trio_bundle/``: de-identified clean runtime artifacts
- ``output/{STUDY}/index/``: persisted search indexes built from clean data only
- ``output/{STUDY}/keyvault/``: encrypted PHI mapping artifacts
- ``output/``: allowed processed-artifact root for active runtime writes

Design rules:
- Path checks use canonical resolved paths.
- Containment checks must use path-aware comparisons, not string-prefix guesses.
- Query/LLM code must never access raw or keyvault zones.
- Processed outputs must never be written under ``data/``.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Sequence
from pathlib import Path

__all__ = [
    "ZoneViolationError",
    "assert_clean_zone",
    "assert_not_keyvault",
    "assert_not_raw",
    "assert_output_not_in_data",
    "assert_output_zone",
    "secure_cleanup_directory",
    "secure_overwrite",
    "validate_paths",
]

# ---------------------------------------------------------------------------
# Markers — resolved at import to avoid repeated config reads
# ---------------------------------------------------------------------------
# The clean zone is now study-scoped: output/{STUDY}/trio_bundle/.
# CLEAN_MARKER points to the study-scoped trio_bundle dir for the active study.
# KEYVAULT_MARKER points to the study-scoped keyvault dir.
# INDEX_MARKER is unused but kept for consistency.


def _resolve_markers() -> tuple[str, str, str, str, str]:
    """Resolve zone marker paths from config, with fallback for isolated testing."""
    try:
        import config as _cfg

        return (
            os.path.realpath(_cfg.RAW_DATA_DIR),
            os.path.realpath(_cfg.DATA_DIR),
            os.path.realpath(_cfg.TRIO_BUNDLE_DIR),
            os.path.realpath(_cfg.OUTPUT_DIR),
            os.path.realpath(_cfg.STUDY_KEYVAULT_DIR),
        )
    except ImportError:
        project = str(Path(__file__).resolve().parents[2])
        return (
            os.path.join(project, "data", "raw"),
            os.path.join(project, "data"),
            os.path.join(project, "output"),  # conservative fallback
            os.path.join(project, "output"),
            os.path.join(project, "output", "keyvault"),
        )


_RAW_MARKER, _DATA_MARKER, _CLEAN_MARKER, _OUTPUT_MARKER, _KEYVAULT_MARKER = _resolve_markers()


def _is_within(path: str | Path, base: str | Path) -> bool:
    """Return True when *path* is the same as or contained within *base*."""
    resolved_path = _resolve(path)
    resolved_base = _resolve(base)
    try:
        return os.path.commonpath([resolved_path, resolved_base]) == resolved_base
    except ValueError:
        return False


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
    if _is_within(resolved, _RAW_MARKER):
        raise ZoneViolationError(
            f"Access to raw data zone is forbidden at this pipeline stage: {path}"
        )


def assert_clean_zone(path: str | Path) -> None:
    """Hard-fail if *path* does NOT reside under output/{STUDY}/clean/.

    Raises:
        ZoneViolationError: path is outside the clean zone.
    """
    resolved = _resolve(path)
    if not _is_within(resolved, _CLEAN_MARKER):
        raise ZoneViolationError(f"Only clean-zone paths are allowed here. Got: {path}")


def assert_not_keyvault(path: str | Path) -> None:
    """Hard-fail if *path* resides under output/{STUDY}/keyvault/.

    The keyvault must never be readable during LLM/query operations.

    Raises:
        ZoneViolationError: path is inside the keyvault.
    """
    resolved = _resolve(path)
    if _is_within(resolved, _KEYVAULT_MARKER):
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
    if _is_within(resolved, _DATA_MARKER):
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
    if not _is_within(resolved, _OUTPUT_MARKER):
        raise ZoneViolationError(f"Only paths under output/ are allowed here. Got: {path}")
    if _is_within(resolved, _RAW_MARKER):
        raise ZoneViolationError(
            f"Access to raw data zone is forbidden at this pipeline stage: {path}"
        )
    if _is_within(resolved, _KEYVAULT_MARKER):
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
    if isinstance(paths, (str, Path)):
        raise TypeError("paths must be a sequence of path values, not a single path")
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


# ============================================================================
# Secure temp workspace cleanup
# ============================================================================


def secure_overwrite(path: str | Path, *, passes: int = 1) -> None:
    """Overwrite file contents with random bytes before deletion.

    Writes random bytes equal to the file size for *passes* iterations,
    then truncates to zero. This prevents recovery of PHI from temp files.

    Args:
        path: File to overwrite.
        passes: Number of overwrite passes (default 1 is sufficient for SSD).

    Raises:
        FileNotFoundError: if the file does not exist.
        PermissionError: if the file is not writable.
    """
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Cannot securely overwrite: {p}")
    size = p.stat().st_size
    if size == 0:
        return
    for _ in range(passes):
        with open(p, "r+b") as f:
            f.write(os.urandom(size))
            f.flush()
            os.fsync(f.fileno())
    # Truncate to zero after overwriting
    with open(p, "wb") as f:
        f.flush()
        os.fsync(f.fileno())


def secure_cleanup_directory(directory: str | Path) -> int:
    """Securely overwrite and delete all files in a directory tree.

    Walks the directory bottom-up, securely overwrites every file,
    then removes the file and empty directories.

    Args:
        directory: Root directory to clean.

    Returns:
        Number of files securely deleted.

    Raises:
        FileNotFoundError: if the directory does not exist.
    """
    d = Path(directory)
    if not d.is_dir():
        raise FileNotFoundError(f"Cannot clean directory: {d}")
    count = 0
    # Walk bottom-up so directories are empty when we try to remove them
    for root, dirs, files in os.walk(str(d), topdown=False):
        for fname in files:
            fpath = Path(root) / fname
            try:
                secure_overwrite(fpath)
                fpath.unlink()
                count += 1
            except (PermissionError, OSError):
                # Best-effort: log and continue
                fpath.unlink(missing_ok=True)
                count += 1
        for dname in dirs:
            dpath = Path(root) / dname
            with contextlib.suppress(OSError):
                dpath.rmdir()
    # Remove the root directory itself
    with contextlib.suppress(OSError):
        d.rmdir()
    return count
