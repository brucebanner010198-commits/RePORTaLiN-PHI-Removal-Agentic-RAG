#!/usr/bin/env python3
"""Phase 5: Dataset extraction into a secure temporary processing workspace.

This module discovers and extracts tabular dataset files from the validated raw
study directory (``data/raw/{STUDY}/datasets/``) into structured JSONL.

**All** extraction output — both ``original/`` and ``cleaned/`` JSONL — is
written to an OS-managed ``tempfile.TemporaryDirectory``.  Nothing is written
to the permanent output tree (``output/{STUDY}/clean/...``) during this phase.
The temporary workspace is returned to the caller so that Phase 6 sanitization
can consume it.

Security contract
-----------------
* Extracted JSONL is **still sensitive** — it may contain PHI.
* All outputs live inside an OS ``tempfile.TemporaryDirectory`` that is
  garbage-collected automatically when the context manager exits (or when
  the caller explicitly calls ``.cleanup()``).
* A ``_SENSITIVE.marker`` sentinel is written inside the temporary workspace
  so that any observer can verify the classification.
* **No** extracted JSONL is written to ``output/{STUDY}/clean/`` or any
  other permanent location.  That is Phase 6's responsibility.

Supported formats
-----------------
* ``.xlsx`` — via openpyxl engine
* ``.xls``  — via xlrd engine
* ``.csv``  — via pandas read_csv

Discovery
---------
Only files directly under ``data/raw/{STUDY_NAME}/datasets/`` are considered.
Hidden files (``.*``), OS junk (``Thumbs.db``, ``__MACOSX``), and Excel temp
lock files (``~$*``) are ignored.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from tqdm import tqdm

import config
from scripts.extract_data import (
    CLEANED_OUTPUT_DIR,
    FILE_ENCODING,
    JSONL_FILE_EXTENSION,
    ORIGINAL_OUTPUT_DIR,
    clean_duplicate_columns,
    clean_record_for_json,
    is_dataframe_empty,
)
from scripts.utils import logging_system as log

vlog = log.get_verbose_logger()

# ============================================================================
# Constants
# ============================================================================

SUPPORTED_EXTENSIONS: tuple[str, ...] = (".xlsx", ".xls", ".csv")
"""File extensions recognised as tabular datasets."""

JUNK_FILENAMES: set[str] = {
    ".DS_Store",
    "Thumbs.db",
    "desktop.ini",
    "__MACOSX",
}
"""Files/directories unconditionally ignored during discovery."""

SENSITIVE_MARKER_NAME: str = "_SENSITIVE.marker"
"""Filename for the sensitivity sentinel written alongside extraction output."""

SENSITIVE_MARKER_CONTENT: str = (
    "SENSITIVE — This directory contains raw extracted dataset JSONL.\n"
    "These files may contain PHI and must NOT be treated as clean.\n"
    "Phase 6 sanitization must succeed before any artifact in this tree\n"
    "is promoted to a clean location.\n"
)

MODULE_LOGGER_NAME: str = "extract_dataset"
"""Logger name when run as standalone script."""


# ============================================================================
# Discovery
# ============================================================================


def discover_dataset_files(datasets_dir: str | Path) -> list[Path]:
    """Return sorted list of supported dataset files in *datasets_dir*.

    Parameters
    ----------
    datasets_dir:
        Path to ``data/raw/{STUDY}/datasets/``.

    Returns
    -------
    list[Path]
        Sorted list of discovered file paths.

    Raises
    ------
    FileNotFoundError
        If *datasets_dir* does not exist.
    ValueError
        If no supported files are found.
    """
    ddir = Path(datasets_dir)

    if not ddir.exists() or not ddir.is_dir():
        raise FileNotFoundError(f"Dataset directory not found: {ddir}")

    files: list[Path] = []
    for child in sorted(ddir.iterdir()):
        if child.name in JUNK_FILENAMES:
            continue
        if child.name.startswith(".") or child.name.startswith("~$"):
            continue
        if child.is_file() and child.suffix.lower() in SUPPORTED_EXTENSIONS:
            files.append(child)

    if not files:
        raise ValueError(
            f"No supported dataset files found in {ddir}. "
            f"Supported extensions: {', '.join(SUPPORTED_EXTENSIONS)}"
        )

    log.info(f"Discovered {len(files)} dataset files in {ddir}")
    return files


# ============================================================================
# Parsing helpers
# ============================================================================


def _read_tabular_file(path: Path) -> list[tuple[str, pd.DataFrame]]:
    """Read a tabular file and return list of ``(sheet_name, DataFrame)``.

    For CSV files the sheet name is always ``"sheet1"``.
    For Excel files each sheet yields a separate entry.
    """
    ext = path.suffix.lower()

    if ext == ".csv":
        df = pd.read_csv(path, encoding=FILE_ENCODING)
        return [("sheet1", df)]

    if ext == ".xlsx":
        xls = pd.ExcelFile(path, engine="openpyxl")
        return [(name, xls.parse(name)) for name in xls.sheet_names]

    if ext == ".xls":
        xls = pd.ExcelFile(path, engine="xlrd")
        return [(name, xls.parse(name)) for name in xls.sheet_names]

    raise ValueError(f"Unsupported file extension: {ext}")


def _build_provenance(
    *,
    source_file: str,
    sheet_name: str,
    row_index: int,
    study_name: str,
    extraction_ts: str,
) -> dict[str, Any]:
    """Return minimal provenance metadata for one extracted record.

    Kept intentionally lean — only the fields needed for Phase 6 sanitization
    and later traceability.
    """
    return {
        "source_file": source_file,
        "sheet_name": sheet_name,
        "row_index": row_index,
        "study_name": study_name,
        "extraction_utc": extraction_ts,
        "sensitive": True,
    }


# ============================================================================
# Single-file extraction
# ============================================================================


def extract_single_dataset(
    file_path: Path,
    output_dir: Path,
    study_name: str,
    extraction_ts: str,
) -> tuple[bool, int, str | None]:
    """Extract one dataset file to JSONL (original + cleaned) under *output_dir*.

    Parameters
    ----------
    file_path:
        Absolute path to the source dataset file.
    output_dir:
        Root of the temporary extraction area (must be a secure temp workspace).
    study_name:
        Active study identifier for provenance.
    extraction_ts:
        ISO-8601 timestamp string shared across the batch.

    Returns
    -------
    tuple[bool, int, str | None]
        ``(success, record_count, error_message)``
    """
    start = time.time()

    original_dir = output_dir / ORIGINAL_OUTPUT_DIR
    cleaned_dir = output_dir / CLEANED_OUTPUT_DIR

    try:
        original_dir.mkdir(parents=True, exist_ok=True)
        cleaned_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return False, 0, f"Cannot create output dirs: {exc}"

    try:
        sheets = _read_tabular_file(file_path)
    except Exception as exc:
        return False, 0, f"Failed to read {file_path.name}: {exc}"

    total_records = 0

    for sheet_name, df in sheets:
        if is_dataframe_empty(df):
            vlog.detail(f"Skipping empty sheet '{sheet_name}' in {file_path.name}")
            continue

        stem = file_path.stem
        # For multi-sheet Excel files, include sheet name in output filename
        if len(sheets) > 1:
            safe_sheet = sheet_name.replace("/", "_").replace("\\", "_").replace(" ", "_")
            out_name = f"{stem}__{safe_sheet}{JSONL_FILE_EXTENSION}"
        else:
            out_name = f"{stem}{JSONL_FILE_EXTENSION}"

        original_path = original_dir / out_name
        cleaned_path = cleaned_dir / out_name

        # --- write original ---
        count_orig = _write_provenance_jsonl(
            df=df,
            output_path=original_path,
            source_file=file_path.name,
            sheet_name=sheet_name,
            study_name=study_name,
            extraction_ts=extraction_ts,
        )
        total_records += count_orig

        # --- write cleaned (duplicate columns removed) ---
        df_clean = clean_duplicate_columns(df)
        _write_provenance_jsonl(
            df=df_clean,
            output_path=cleaned_path,
            source_file=file_path.name,
            sheet_name=sheet_name,
            study_name=study_name,
            extraction_ts=extraction_ts,
        )

        tqdm.write(
            f"  ✓ {file_path.name} [{sheet_name}] → {count_orig} records "
            f"(orig={len(df.columns)}cols, clean={len(df_clean.columns)}cols)"
        )

    elapsed = time.time() - start
    vlog.timing(f"Extraction of {file_path.name}", elapsed)
    return True, total_records, None


def _write_provenance_jsonl(
    *,
    df: pd.DataFrame,
    output_path: Path,
    source_file: str,
    sheet_name: str,
    study_name: str,
    extraction_ts: str,
) -> int:
    """Write DataFrame rows as provenance-annotated JSONL. Returns record count."""
    count = 0

    # Handle DataFrames with columns but no rows (metadata-only)
    if len(df) == 0 and len(df.columns) > 0:
        record: dict[str, Any] = dict.fromkeys(df.columns)
        record["source_file"] = source_file
        record["_provenance"] = _build_provenance(
            source_file=source_file,
            sheet_name=sheet_name,
            row_index=-1,
            study_name=study_name,
            extraction_ts=extraction_ts,
        )
        record["_metadata"] = {
            "type": "column_structure",
            "columns": list(df.columns),
            "note": "File contains column headers but no data rows",
        }
        with open(output_path, "w", encoding=FILE_ENCODING) as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return 1

    with open(output_path, "w", encoding=FILE_ENCODING) as fh:
        for row_idx, row in df.iterrows():
            try:
                rec = clean_record_for_json(row.to_dict())
                rec["source_file"] = source_file
                rec["_provenance"] = _build_provenance(
                    source_file=source_file,
                    sheet_name=sheet_name,
                    row_index=int(row_idx),
                    study_name=study_name,
                    extraction_ts=extraction_ts,
                )
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                count += 1
            except (TypeError, ValueError) as exc:
                log.warning(f"Skipping row {row_idx} in {source_file}[{sheet_name}]: {exc}")
    return count


# ============================================================================
# Sensitivity marker
# ============================================================================


def write_sensitivity_marker(output_dir: Path) -> Path:
    """Write the ``_SENSITIVE.marker`` sentinel into *output_dir*.

    Returns the path to the marker file.
    """
    marker = output_dir / SENSITIVE_MARKER_NAME
    marker.write_text(SENSITIVE_MARKER_CONTENT, encoding=FILE_ENCODING)
    log.info(f"Wrote sensitivity marker: {marker}")
    return marker


def verify_sensitivity_marker(output_dir: Path) -> bool:
    """Return True if *output_dir* contains a valid sensitivity marker."""
    marker = output_dir / SENSITIVE_MARKER_NAME
    return marker.is_file() and marker.stat().st_size > 0


# ============================================================================
# Main orchestrator
# ============================================================================


def extract_datasets_to_session_tmp(
    *,
    datasets_dir: str | Path | None = None,
    output_dir: str | Path | None = None,
    study_name: str | None = None,
) -> dict[str, Any]:
    """Discover and extract all dataset files into a secure OS-managed temp dir.

    All output (``original/`` + ``cleaned/`` JSONL) is written inside an
    OS-managed ``tempfile.TemporaryDirectory``.  **Nothing** is written to the
    permanent output tree (``output/{STUDY}/clean/...``).

    When *output_dir* is supplied (e.g. by tests) the caller owns the
    directory lifetime.  When omitted a ``tempfile.TemporaryDirectory`` is
    created and its path is returned in the result dict — the caller must
    keep the returned ``_tmpdir`` object alive until Phase 6 consumes
    the contents, then call ``.cleanup()``.

    Parameters
    ----------
    datasets_dir:
        Override for ``config.DATASETS_DIR``.
    output_dir:
        Explicit directory to write into (tests / advanced usage).
        When ``None`` an OS temp dir is created automatically.
    study_name:
        Override for ``config.STUDY_NAME``.

    Returns
    -------
    dict
        Extraction summary with keys: ``files_found``, ``files_created``,
        ``total_records``, ``errors``, ``processing_time``, ``output_dir``,
        ``sensitive``, ``_tmpdir`` (the ``TemporaryDirectory`` object when
        auto-created, else ``None``).
    """
    overall_start = time.time()
    extraction_ts = datetime.now(UTC).isoformat()

    _datasets_dir = Path(datasets_dir) if datasets_dir else Path(config.DATASETS_DIR)
    _study = study_name or config.STUDY_NAME

    # --- resolve output dir ---
    _tmpdir_obj: tempfile.TemporaryDirectory[str] | None = None
    if output_dir is not None:
        _output_dir = Path(output_dir)
    else:
        _tmpdir_obj = tempfile.TemporaryDirectory(
            prefix="reportalin_phase5_",
        )
        _output_dir = Path(_tmpdir_obj.name)
        log.info(f"Created OS temp workspace: {_output_dir}")

    # --- validate ---
    if not _datasets_dir.is_dir():
        msg = f"Dataset source directory missing: {_datasets_dir}"
        log.error(msg)
        if _tmpdir_obj is not None:
            _tmpdir_obj.cleanup()
        return _error_result(msg, overall_start)

    try:
        files = discover_dataset_files(_datasets_dir)
    except (FileNotFoundError, ValueError) as exc:
        if _tmpdir_obj is not None:
            _tmpdir_obj.cleanup()
        return _error_result(str(exc), overall_start)

    # --- prepare output ---
    try:
        _output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        if _tmpdir_obj is not None:
            _tmpdir_obj.cleanup()
        return _error_result(f"Cannot create output dir: {exc}", overall_start)

    # Write sensitivity marker first
    write_sensitivity_marker(_output_dir)

    # --- process ---
    total_records = 0
    files_created = 0
    errors: list[str] = []

    for f in tqdm(files, desc="Extracting datasets", unit="file", file=sys.stdout):
        ok, count, err = extract_single_dataset(f, _output_dir, _study, extraction_ts)
        if ok:
            files_created += 1
            total_records += count
        elif err:
            errors.append(err)

    elapsed = time.time() - overall_start

    # --- summary ---
    print("\nPhase 5 extraction complete:")
    print(f"  ✓ {total_records} total records extracted")
    print(f"  ✓ {files_created}/{len(files)} files processed")
    print(f"  → Secure temp output: {_output_dir}")
    print("  ⚠ Outputs are SENSITIVE — require Phase 6 sanitization")
    if errors:
        print(f"  ✗ {len(errors)} errors")

    log.info(
        f"Phase 5 complete: {total_records} records, {files_created} files, "
        f"{len(errors)} errors, {elapsed:.1f}s"
    )

    return {
        "files_found": len(files),
        "files_created": files_created,
        "total_records": total_records,
        "errors": errors,
        "processing_time": elapsed,
        "output_dir": str(_output_dir),
        "sensitive": True,
        "_tmpdir": _tmpdir_obj,
    }


def _error_result(msg: str, start: float) -> dict[str, Any]:
    """Return a failed-extraction result dict."""
    print(f"ERROR: {msg}")
    return {
        "files_found": 0,
        "files_created": 0,
        "total_records": 0,
        "errors": [msg],
        "processing_time": time.time() - start,
        "output_dir": "",
        "sensitive": True,
    }


# ============================================================================
# CLI entry point
# ============================================================================

if __name__ == "__main__":
    try:
        log.setup_logging(
            module_name=MODULE_LOGGER_NAME,
            log_level=config.LOG_LEVEL if hasattr(config, "LOG_LEVEL") else "INFO",
        )
        result = extract_datasets_to_session_tmp()
        # Keep the temp dir alive until the user can inspect it
        tmpdir = result.get("_tmpdir")
        if tmpdir is not None:
            print(f"\nTemp workspace (will be cleaned up on exit): {result['output_dir']}")
            print("Press Ctrl-C to exit and clean up.")
            try:
                import signal

                signal.pause()
            except (KeyboardInterrupt, AttributeError):
                pass
            finally:
                tmpdir.cleanup()
        if result["errors"]:
            sys.exit(1)
        sys.exit(0)
    except KeyboardInterrupt:
        print("\n⚠ Extraction cancelled by user")
        sys.exit(130)
    except Exception as e:
        print(f"\n✗ Fatal error: {e}")
        sys.exit(1)
