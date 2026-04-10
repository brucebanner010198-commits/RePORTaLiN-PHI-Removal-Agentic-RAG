#!/usr/bin/env python3
"""Canonical dataset pipeline for RePORTaLiN — extract, sanitize, promote.

This is the single dataset pipeline module for the active single-study,
local-first pipeline. It discovers tabular study files under
``data/raw/{STUDY_NAME}/datasets/`` and extracts them into a secure,
OS-managed temporary workspace for downstream PHI sanitization.

Extraction output is still sensitive. It must not be treated as clean or sent
into retrieval, indexing, or any LLM-facing path. The sanitization step owns
promotion into permanent clean output locations.

What this module does:
    1. Discover supported dataset files for the active study
    2. Read ``.xlsx``, ``.xls``, and ``.csv`` files
    3. Normalize rows into JSONL-safe records
    4. Write sensitive extraction output into a temporary workspace
    5. Mark the workspace as sensitive for downstream handling

Security contract:
    - Extracted JSONL may contain PHI.
    - Output is written only to a temporary workspace unless an explicit test
      or caller-provided output directory is used.
    - A ``_SENSITIVE.marker`` sentinel is always written.
    - No extracted dataset JSONL is written into the permanent clean study tree.

Supported formats:
    - ``.xlsx`` via ``openpyxl``
    - ``.xls`` via ``xlrd``
    - ``.csv`` via ``pandas.read_csv`` (single-file load; preserves one output file per input)

Discovery rules:
    - Only files directly under ``data/raw/{STUDY_NAME}/datasets/`` are considered.
    - Hidden files, OS junk, and Excel lock files are ignored.

Notes:
    - The temporary workspace holds only the original (unmodified) extraction.
      Cleaned output is produced later by the sanitization step and placed
      directly in its designated permanent output location.
    - The temporary workspace exists so the sanitization step can consume the
      extracted data before anything permanent is written.
    - Row iteration uses ``itertuples()`` instead of ``iterrows()`` to avoid dtype coercion and reduce overhead.
    - JSONL writes are committed atomically via temporary files and ``Path.replace()``.
"""

from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import time
from collections.abc import Generator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, TypedDict, cast

import numpy as np
import pandas as pd
from tqdm import tqdm

import config
from scripts.extraction.dedup import clean_duplicate_columns
from scripts.extraction.io import (
    JSONL_EXT,
    atomic_write_jsonl,
    discover_files,
)
from scripts.extraction.io.file_discovery import (
    DEFAULT_JUNK_FILENAMES,
    SUPPORTED_TABULAR_EXTENSIONS,
)
from scripts.utils import logging_system as log

vlog = log.get_verbose_logger()

# ============================================================================
# Module Constants
# ============================================================================

# File Configuration
JSONL_FILE_EXTENSION: str = JSONL_EXT
"""Output file extension for JSONL format.

Alias of :data:`scripts.extraction.io.JSONL_EXT` kept for backward
compatibility with test imports.
"""

FILE_ENCODING: str = "utf-8"
"""Default text encoding for file operations."""

# Directory Structure
ORIGINAL_OUTPUT_DIR: str = "original"
"""Subdirectory name for original (unmodified) JSONL files.

In the secure temp workspace this is the only subdirectory — cleaned
output goes directly to the permanent output location via sanitization.
"""

# Metadata Keys
METADATA_KEY: str = "_metadata"
"""Key name for metadata objects in JSONL records."""

SOURCE_FILE_KEY: str = "source_file"
"""Key name for source filename tracking in JSONL records."""

METADATA_TYPE_KEY: str = "type"
"""Key name for metadata type identifier."""

METADATA_COLUMNS_KEY: str = "columns"
"""Key name for column list in metadata."""

METADATA_NOTE_KEY: str = "note"
"""Key name for explanatory notes in metadata."""

# Metadata Values
METADATA_TYPE_COLUMN_STRUCTURE: str = "column_structure"
"""Metadata type value for files with column headers but no data rows."""

METADATA_NOTE_EMPTY_FILE: str = "File contains column headers but no data rows"
"""Standard message for empty files that contain only column structure."""

# Return Dictionary Keys
RESULT_FILES_FOUND: str = "files_found"
"""Key for total Excel files found in extraction results."""

RESULT_FILES_CREATED: str = "files_created"
"""Key for number of JSONL files successfully created."""

RESULT_TOTAL_RECORDS: str = "total_records"
"""Key for total number of records processed across all files."""

RESULT_ERRORS: str = "errors"
"""Key for list of error messages encountered during processing."""

RESULT_PROCESSING_TIME: str = "processing_time"
"""Key for total processing time in seconds."""

# Logging Configuration
DEFAULT_LOG_LEVEL: int = 20
"""Default logging level (INFO) when LOG_LEVEL not configured."""

MODULE_LOGGER_NAME: str = "scripts.extraction.dataset_pipeline"
"""Logger name for this module when run as standalone script."""

# Secure extraction constants
SUPPORTED_EXTENSIONS: tuple[str, ...] = SUPPORTED_TABULAR_EXTENSIONS
"""File extensions recognised as tabular datasets.

Alias of :data:`scripts.extraction.io.file_discovery.SUPPORTED_TABULAR_EXTENSIONS`.
"""

JUNK_FILENAMES: frozenset[str] = DEFAULT_JUNK_FILENAMES
"""Files/directories unconditionally ignored during discovery.

Alias of :data:`scripts.extraction.io.file_discovery.DEFAULT_JUNK_FILENAMES`.
"""

SENSITIVE_MARKER_NAME: str = "_SENSITIVE.marker"
"""Filename for the sensitivity sentinel written alongside extraction output."""

SENSITIVE_MARKER_CONTENT: str = (
    "SENSITIVE — This directory contains raw extracted dataset JSONL.\n"
    "These files may contain PHI and must NOT be treated as clean.\n"
    "PHI sanitization must succeed before any artifact in this tree\n"
    "is promoted to a clean location.\n"
)

# NA-preservation options for tabular file reads.
#
# Clinical datasets use strings like "NA", "N/A", "None", or "NULL" as
# legitimate coded responses (e.g. "N/A" = Not Applicable for a field that
# does not apply to this visit).  pandas' default NA detection would silently
# coerce these to NaN → null, corrupting the data.  By disabling the default
# list and only treating the empty string as missing, we preserve every
# explicitly entered value while still mapping truly empty cells to null.
_TABULAR_NA_OPTIONS: dict[str, Any] = {
    "keep_default_na": False,
    "na_values": [""],
}
"""Read options passed to every pandas tabular file reader in this module.

Disables pandas' default NA coercion so that clinical strings such as
``"NA"``, ``"N/A"``, ``"None"``, and ``"NULL"`` are **preserved as-is**
instead of being silently converted to null.  Only the empty string (truly
missing cell) is mapped to NaN/null.
"""


# ============================================================================
# Typed result for extraction
# ============================================================================


class ExtractionResult(TypedDict):
    """Typed extraction result returned by :func:`extract_datasets_to_session_tmp`."""

    files_found: int
    files_created: int
    total_records: int
    errors: list[dict[str, str]]
    processing_time: float
    output_dir: str
    sensitive: bool
    _tmpdir: tempfile.TemporaryDirectory[str] | None


# ============================================================================
# Exported symbols
# ============================================================================

__all__ = [
    "SENSITIVE_MARKER_NAME",
    "ExtractionResult",
    "clean_record_for_json",
    "discover_dataset_files",
    "extract_datasets_to_session_tmp",
    "extract_single_dataset",
    "is_dataframe_empty",
    "process_datasets",
    "verify_sensitivity_marker",
    "write_sensitivity_marker",
]


# ============================================================================
# Type-conversion helpers
# ============================================================================


def clean_record_for_json(record: dict[str, Any]) -> dict[str, Any]:
    """Convert pandas record to JSON-serializable types.

    Transforms a DataFrame row (as dict) into a JSON-safe format by
    converting pandas/numpy types to Python native types.

    Args:
        record: Dictionary from DataFrame row (typically from row.to_dict()).

    Returns:
        Dictionary with all values converted to JSON-serializable Python types:
            - pd.NA, np.nan → None
            - np.inf, -np.inf → None
            - np.integer → int
            - np.floating with no fractional part → int (e.g. 1001.0 → 1001)
            - np.floating with fractional part → float
            - float with no fractional part → int (e.g. 1001.0 → 1001)
            - float with fractional part → float
            - pd.Timestamp, datetime at midnight → date-only str (e.g. "2014-06-23")
            - pd.Timestamp, datetime with time → ISO 8601 str
            - date → ISO 8601 date str
            - str → stripped of leading/trailing whitespace
            - Other types preserved as-is

    Notes:
        Whole-number floats are converted to int because Excel frequently
        stores integer IDs (subject IDs, site codes, visit numbers) as
        floating-point internally, producing values like ``1001.0`` that
        should be emitted as ``1001``.

        String values are stripped to remove leading/trailing whitespace
        introduced by manual data entry, which would otherwise cause silent
        mismatches in downstream queries and joins.
    """
    cleaned: dict[str, Any] = {}
    for key, value in record.items():
        if pd.isna(value):
            cleaned[key] = None
        elif isinstance(value, (bool, np.bool_)):
            cleaned[key] = bool(value)  # type: ignore[arg-type]  # np.bool_ is bool-compatible
        elif isinstance(value, np.integer):
            cleaned[key] = value.item()
        elif isinstance(value, np.floating):
            num_value = value.item()
            if not np.isfinite(num_value):
                cleaned[key] = None
            elif num_value.is_integer():
                cleaned[key] = int(num_value)
            else:
                cleaned[key] = num_value
        elif isinstance(value, float):
            if not np.isfinite(value):
                cleaned[key] = None
            elif value.is_integer():
                cleaned[key] = int(value)
            else:
                cleaned[key] = value
        elif isinstance(value, int):
            cleaned[key] = value
        elif isinstance(value, pd.Timestamp | np.datetime64 | datetime | date):
            # Emit date-only ISO string when the time component is midnight,
            # e.g. "2014-06-23" instead of "2014-06-23 00:00:00".
            if isinstance(value, pd.Timestamp):
                ts: pd.Timestamp = value
                if ts.hour == 0 and ts.minute == 0 and ts.second == 0 and ts.microsecond == 0:
                    cleaned[key] = ts.strftime("%Y-%m-%d")
                else:
                    cleaned[key] = ts.isoformat()
            elif isinstance(value, datetime):
                if (
                    value.hour == 0
                    and value.minute == 0
                    and value.second == 0
                    and value.microsecond == 0
                ):
                    cleaned[key] = value.strftime("%Y-%m-%d")
                else:
                    cleaned[key] = value.isoformat()
            elif isinstance(value, date):
                cleaned[key] = value.isoformat()  # already date-only
            else:
                # np.datetime64 — convert via pd.Timestamp for uniform handling
                ts2 = pd.Timestamp(value)  # type: ignore[arg-type]  # numpy datetime64 generic
                if ts2.hour == 0 and ts2.minute == 0 and ts2.second == 0 and ts2.microsecond == 0:
                    cleaned[key] = ts2.strftime("%Y-%m-%d")
                else:
                    cleaned[key] = ts2.isoformat()
        elif isinstance(value, str):
            cleaned[key] = value.strip()
        else:
            cleaned[key] = value
    return cleaned


# ============================================================================
# Discovery helpers
# ============================================================================


def discover_dataset_files(datasets_dir: str | Path) -> list[Path]:
    """Return sorted list of supported dataset files in *datasets_dir*.

    Delegates to :func:`scripts.extraction.io.discover_files` with
    dataset-specific extensions and error labelling.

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
    files = discover_files(
        datasets_dir,
        extensions=SUPPORTED_EXTENSIONS,
        label="Dataset",
    )
    log.info(f"Discovered {len(files)} dataset files in {datasets_dir}")
    return files


# ============================================================================
# DataFrame helpers
# ============================================================================


def is_dataframe_empty(df: pd.DataFrame) -> bool:
    """Check if DataFrame is completely empty (no rows AND no columns).

    Differs from pandas' df.empty: returns True only if BOTH rows and
    columns are absent. DataFrames with columns but no rows are NOT empty.
    """
    return len(df.columns) == 0 and len(df) == 0


# ============================================================================
# JSONL conversion
# ============================================================================


# --- Atomic JSONL helpers ---


def _iter_clean_json_rows(df: pd.DataFrame) -> Generator[tuple[int, dict[str, Any]], None, None]:
    """Yield JSON-safe row dicts using itertuples() for stable, lower-overhead iteration."""
    columns = list(df.columns)
    for row_idx, row in enumerate(df.itertuples(index=False, name=None)):
        yield row_idx, clean_record_for_json(dict(zip(columns, row)))


def _atomic_write_jsonl_records(output_path: Path, records: list[dict[str, Any]]) -> None:
    """Write JSONL records atomically via the shared :mod:`scripts.extraction.io` helper.

    Thin wrapper that delegates to :func:`atomic_write_jsonl` using the
    safer ``NamedTemporaryFile`` strategy.
    """
    atomic_write_jsonl(
        output_path,
        records,
        prefix=config.TEMP_PREFIX_DATASET,
    )


# ============================================================================
# JSONL conversion
# ============================================================================


# ============================================================================
# ============================================================================
# Tabular file reading (multi-format)
# ============================================================================


def _read_tabular_file(path: Path) -> list[tuple[str, pd.DataFrame]]:
    """Read a tabular file and return list of ``(sheet_name, DataFrame)``.

    For CSV files the sheet name is always ``"sheet1"``.
    For Excel files each sheet yields a separate entry.

    NA preservation: :data:`_TABULAR_NA_OPTIONS` is applied to every read so
    that clinical coded strings (``"NA"``, ``"N/A"``, ``"None"``, ``"NULL"``)
    are kept as-is and only the empty string is treated as missing.
    """
    ext = path.suffix.lower()

    if ext == ".csv":
        df = cast(pd.DataFrame, pd.read_csv(path, encoding=FILE_ENCODING, **_TABULAR_NA_OPTIONS))
        return [("sheet1", df)]

    if ext == ".xlsx":
        with pd.ExcelFile(path, engine="openpyxl") as xls:
            names: list[str] = [str(n) for n in xls.sheet_names]
            return [(name, xls.parse(name, **_TABULAR_NA_OPTIONS)) for name in names]

    if ext == ".xls":
        with pd.ExcelFile(path, engine="xlrd") as xls:
            names = [str(n) for n in xls.sheet_names]
            return [(name, xls.parse(name, **_TABULAR_NA_OPTIONS)) for name in names]

    raise ValueError(f"Unsupported file extension: {ext}")


# ============================================================================
# Provenance helpers
# ============================================================================


def _build_provenance(
    *,
    source_file: str,
    sheet_name: str,
    row_index: int,
    study_name: str,
    extraction_ts: str,
) -> dict[str, Any]:
    """Return minimal provenance metadata for one extracted record."""
    return {
        "source_file": source_file,
        "sheet_name": sheet_name,
        "row_index": row_index,
        "study_name": study_name,
        "extraction_utc": extraction_ts,
        "sensitive": True,
    }


# ============================================================================
# Single-file secure extraction
# ============================================================================


def extract_single_dataset(
    file_path: Path,
    output_dir: Path,
    study_name: str,
    extraction_ts: str,
) -> tuple[bool, int, str | None]:
    """Extract one dataset file to JSONL (original only) under *output_dir*.

    The secure temp workspace holds the extraction with provably-duplicate
    columns removed (via ``clean_duplicate_columns``).  PHI sanitization is
    performed later and promotes clean output to the permanent location.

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

    try:
        original_dir.mkdir(parents=True, exist_ok=True)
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

        # Remove provably-duplicate columns before writing JSONL
        df = clean_duplicate_columns(df)

        stem = file_path.stem
        if len(sheets) > 1:
            safe_sheet = sheet_name.replace("/", "_").replace("\\", "_").replace(" ", "_")
            out_name = f"{stem}__{safe_sheet}{JSONL_FILE_EXTENSION}"
        else:
            out_name = f"{stem}{JSONL_FILE_EXTENSION}"

        original_path = original_dir / out_name

        # --- write original (only output in temp workspace) ---
        count_orig = _write_provenance_jsonl(
            df=df,
            output_path=original_path,
            source_file=file_path.name,
            sheet_name=sheet_name,
            study_name=study_name,
            extraction_ts=extraction_ts,
        )
        total_records += count_orig

        log.info(
            "%s [%s] → %d records (%d cols)",
            file_path.name,
            sheet_name,
            count_orig,
            len(df.columns),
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
    records: list[dict[str, Any]] = []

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
        _atomic_write_jsonl_records(output_path, [record])
        return 1

    for row_idx, rec in _iter_clean_json_rows(df):
        try:
            rec["source_file"] = source_file
            rec["_provenance"] = _build_provenance(
                source_file=source_file,
                sheet_name=sheet_name,
                row_index=int(row_idx),
                study_name=study_name,
                extraction_ts=extraction_ts,
            )
            records.append(rec)
        except (TypeError, ValueError) as exc:
            log.warning(f"Skipping row {row_idx} in {source_file}[{sheet_name}]: {exc}")

    _atomic_write_jsonl_records(output_path, records)
    return len(records)


# ============================================================================
# Sensitivity marker
# ============================================================================


def write_sensitivity_marker(output_dir: Path) -> Path:
    """Write the ``_SENSITIVE.marker`` sentinel into *output_dir* atomically.

    Returns the path to the marker file.
    """
    marker = output_dir / SENSITIVE_MARKER_NAME
    fd = None
    tmp_path: str | None = None
    try:
        fd, tmp_path = tempfile.mkstemp(dir=output_dir, prefix=".marker_", suffix=".tmp")
        os.write(fd, SENSITIVE_MARKER_CONTENT.encode(FILE_ENCODING))
        os.fsync(fd)
        os.close(fd)
        fd = None  # prevent double-close
        Path(tmp_path).replace(marker)
    except BaseException:
        if fd is not None:
            os.close(fd)
        if tmp_path is not None:
            Path(tmp_path).unlink(missing_ok=True)
        raise
    log.info(f"Wrote sensitivity marker: {marker}")
    return marker


def verify_sensitivity_marker(output_dir: Path) -> bool:
    """Return True if *output_dir* contains a valid sensitivity marker."""
    marker = output_dir / SENSITIVE_MARKER_NAME
    if not marker.is_file():
        return False
    try:
        return marker.read_text(encoding=FILE_ENCODING) == SENSITIVE_MARKER_CONTENT
    except OSError:
        return False


# ============================================================================
# Main orchestrator — secure temp extraction
# ============================================================================


def extract_datasets_to_session_tmp(
    *,
    datasets_dir: str | Path | None = None,
    output_dir: str | Path | None = None,
    study_name: str | None = None,
) -> ExtractionResult:
    """Discover and extract all dataset files into a secure OS-managed temp dir.

    All extraction output is written inside an OS-managed
    ``tempfile.TemporaryDirectory``. **Nothing** is written to the permanent
    clean output tree during this step.

    When *output_dir* is supplied (for example by tests) the caller owns the
    directory lifetime. When omitted, a ``tempfile.TemporaryDirectory`` is
    created and returned so the sanitization step can consume it and then
    clean it up explicitly.

    Returns
    -------
    dict
        Extraction summary with keys: ``files_found``, ``files_created``,
        ``total_records``, ``errors``, ``processing_time``, ``output_dir``,
        ``sensitive``, and ``_tmpdir``.
    """
    overall_start = time.time()
    extraction_ts = datetime.now(UTC).isoformat()

    _datasets_dir = Path(datasets_dir) if datasets_dir else Path(config.DATASETS_DIR)
    _study = study_name or config.STUDY_NAME

    # H1: Zone guards — lazy import to avoid circular dependency
    from scripts.security.secure_env import assert_not_raw

    # --- resolve output dir ---
    _tmpdir_obj: tempfile.TemporaryDirectory[str] | None = None
    if output_dir is not None:
        _output_dir = Path(output_dir)
        # H1: Caller-provided output must not point into raw or keyvault zones
        assert_not_raw(_output_dir)
    else:
        # Use intentionally generic prefix — leaks no info about the pipeline
        # stage.  A random suffix is appended by the OS.
        _tmpdir_obj = tempfile.TemporaryDirectory(
            prefix=config.SECURE_TEMP_PREFIX,
        )
        _output_dir = Path(_tmpdir_obj.name)
        log.debug(f"Created OS temp workspace: {_output_dir}")

    if output_dir is None and str(_output_dir).startswith(str(Path(config.OUTPUT_DIR).resolve())):
        msg = f"Refusing to extract sensitive datasets into permanent output tree: {_output_dir}"
        log.error(msg)
        if _tmpdir_obj is not None:
            _tmpdir_obj.cleanup()
        return _error_result(msg, overall_start)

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
    errors: list[dict[str, str]] = []

    for f in tqdm(
        files,
        desc="Extracting datasets",
        unit="file",
        file=sys.stdout,
        dynamic_ncols=True,
        leave=True,
        bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]",
    ):
        ok, count, err = extract_single_dataset(f, _output_dir, _study, extraction_ts)
        if ok:
            files_created += 1
            total_records += count
        elif err:
            errors.append({"file": f.name, "error": err})

    elapsed = time.time() - overall_start

    # --- summary ---
    trio_dest = Path(config.TRIO_DATASETS_DIR)
    log.success("Dataset extraction complete")
    log.info(
        "%d total records extracted from %d/%d files", total_records, files_created, len(files)
    )
    log.info("Sanitized output will be written to: %s", trio_dest)
    if errors:
        log.warning("%d extraction errors", len(errors))

    log.info(
        f"[DATASET EXTRACTION] study={_study} files={len(files)} created={files_created} "
        f"records={total_records} errors={len(errors)} elapsed={elapsed:.1f}s"
    )

    return ExtractionResult(
        files_found=len(files),
        files_created=files_created,
        total_records=total_records,
        errors=errors,
        processing_time=elapsed,
        output_dir=str(_output_dir),
        sensitive=True,
        _tmpdir=_tmpdir_obj,
    )


def _error_result(msg: str, start: float) -> ExtractionResult:
    """Return a failed-extraction result dict."""
    log.error("%s", msg)
    return ExtractionResult(
        files_found=0,
        files_created=0,
        total_records=0,
        errors=[{"file": "", "error": msg}],
        processing_time=time.time() - start,
        output_dir="",
        sensitive=True,
        _tmpdir=None,
    )


# ============================================================================
# Unified lifecycle entry point
# ============================================================================


def process_datasets(*, debug: bool = False) -> dict[str, Any]:
    """Unified entry point: extract raw datasets → sanitize → promote to trio bundle.

    This is the single function main.py should call for the complete dataset
    lifecycle. It chains:
        1. extract_datasets_to_session_tmp() — raw files → secure temp JSONL
        2. sanitize_raw_jsonl() — temp JSONL → clean JSONL in trio_bundle/datasets
        3. secure_cleanup_directory() — zero-trace temp workspace removal

    Args:
        debug: If True, skip sanitization and cleanup—leave the raw JSONL
               in the temp workspace for manual inspection. Off by default.

    Returns:
        dict with keys:
            extraction: result dict from extraction step
            sanitization: result dict from sanitization step (None if debug)
            temp_dir: path to temp workspace (only present when debug=True)
    """
    import config as cfg
    from scripts.security.phi_sanitizer import sanitize_raw_jsonl
    from scripts.security.secure_env import (
        assert_not_raw,
        assert_output_zone,
        secure_cleanup_directory,
    )

    result: dict[str, Any] = {}

    # Phase 1: Extract
    extraction = extract_datasets_to_session_tmp()
    result["extraction"] = extraction

    if not extraction.get("output_dir"):
        ext_errors = extraction.get("errors", [])
        if ext_errors:
            result["errors"] = ext_errors
        return result

    # M3: Skip sanitization if extraction produced zero files
    if extraction["files_created"] == 0:
        # Secure-cleanup the tmpdir — extraction already wrote marker + dirs
        _m3_tmpdir: tempfile.TemporaryDirectory[str] | None = extraction.get("_tmpdir")
        if _m3_tmpdir is not None:
            _m3_temp_path = Path(extraction["output_dir"])
            try:
                secure_cleanup_directory(_m3_temp_path)
            except Exception:
                log.debug("Best-effort temp cleanup on zero-file path")
            with contextlib.suppress(FileNotFoundError):
                _m3_tmpdir.cleanup()
        ext_errors = extraction.get("errors", [])
        if ext_errors:
            result["errors"] = ext_errors
        log.info("[DATASET PIPELINE] Skipping sanitization — zero files extracted")
        return result

    temp_dir = Path(extraction["output_dir"])
    _tmpdir_obj: tempfile.TemporaryDirectory[str] | None = extraction.get("_tmpdir")

    if debug:
        result["temp_dir"] = str(temp_dir)
        log.debug("Debug mode: raw JSONL preserved at %s", temp_dir)
        return result

    # Phase 2: Sanitize
    try:
        clean_jsonl = Path(cfg.TRIO_BUNDLE_DIR)
        # H1: Zone guards — clean output must be in the output zone
        assert_output_zone(clean_jsonl)
        assert_not_raw(clean_jsonl)
        audit = Path(cfg.STUDY_AUDIT_DIR)
        vault = Path(cfg.STUDY_KEYVAULT_DIR)
        sanitization = sanitize_raw_jsonl(temp_dir, clean_jsonl, audit, vault)
        result["sanitization"] = sanitization
    finally:
        # Phase 3: Secure cleanup — always attempt even if sanitization fails
        try:
            deleted = secure_cleanup_directory(temp_dir)
            result["cleaned_files"] = deleted
        except Exception:
            log.debug("Best-effort temp cleanup failed; OS will reclaim on reboot")
        # H4: Deregister TemporaryDirectory finalizer so GC doesn't
        # bypass the secure overwrite with a plain shutil.rmtree().
        if _tmpdir_obj is not None:
            with contextlib.suppress(FileNotFoundError):
                _tmpdir_obj.cleanup()

    # Aggregate errors for run_step() compatibility
    all_errors: list[Any] = []
    agg_ext_errors: list[Any] = extraction.get("errors", [])
    if agg_ext_errors:
        all_errors.extend(agg_ext_errors)
    san = result.get("sanitization")
    if isinstance(san, dict):
        san_dict = cast(dict[str, Any], san)
        san_errors: list[Any] = san_dict.get("errors", [])
        if san_errors:
            all_errors.extend(san_errors)
    if all_errors:
        result["errors"] = all_errors

    # L1: Unified lifecycle log
    ext_time: float = extraction.get("processing_time", 0.0)
    san_records: int = 0
    san_status = "skipped"
    san_obj = result.get("sanitization")
    if isinstance(san_obj, dict):
        san_obj_dict = cast(dict[str, Any], san_obj)
        san_records = int(san_obj_dict.get("records_written", 0))
        san_status = "ok" if not san_obj_dict.get("errors") else "errors"
    cleaned = result.get("cleaned_files", 0)
    log.info(
        f"[DATASET LIFECYCLE] files_found={extraction['files_found']} "
        f"files_created={extraction['files_created']} "
        f"records={extraction['total_records']} "
        f"sanitization={san_status} san_records={san_records} "
        f"cleaned={cleaned} extract_time={ext_time:.1f}s"
    )

    return result


# ============================================================================
# CLI entry point
# ============================================================================

if __name__ == "__main__":
    # ── DEBUG-ONLY entry point ──
    # When run directly (python -m scripts.extraction.dataset_pipeline),
    # output persists in tmp/dataset_extractions/ for manual inspection.
    #
    # PRODUCTION path: main.py → process_datasets() / extract_datasets_to_session_tmp() with no
    # output_dir → writes to an OS-managed tempfile.TemporaryDirectory that
    # the sanitization step consumes, then main.py calls _tmpdir.cleanup()
    # so no sensitive originals persist on disk.
    import argparse

    _parser = argparse.ArgumentParser(
        description="DEBUG: extract datasets to tmp/dataset_extractions/",
    )
    _parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose/debug logging (default: simple INFO)",
    )
    _args = _parser.parse_args()

    try:
        log.setup_logging(
            module_name=MODULE_LOGGER_NAME,
            log_level="DEBUG" if _args.verbose else "INFO",
            verbose=_args.verbose,
        )

        _debug_output = Path(config.TMP_DIR) / "dataset_extractions"
        log.info("=" * 70)
        log.info("DEBUG MODE — dataset extraction")
        log.info("Study:   %s", config.STUDY_NAME)
        log.info("Source:  %s", config.DATASETS_DIR)
        log.info("Output:  %s", _debug_output)
        if _args.verbose:
            log.info("Log:     VERBOSE (DEBUG level)")
        else:
            log.info("Log:     SIMPLE  (INFO level, use -v for verbose)")
        log.info("=" * 70)

        result = extract_datasets_to_session_tmp(output_dir=str(_debug_output))

        # ── Summary ──
        log.info("─" * 70)
        log.info("EXTRACTION SUMMARY")
        log.info("─" * 70)
        log.info("Files found:   %d", result["files_found"])
        log.info("Files created: %d", result["files_created"])
        log.info("Total records: %d", result["total_records"])
        log.info("Errors:        %d", len(result["errors"]))
        log.info("Time:          %.1fs", result["processing_time"])
        log.info("Output dir:    %s", result["output_dir"])

        if result["errors"]:
            log.warning("ERRORS:")
            for err in result["errors"]:
                log.warning("  %s", err)

        # ── File listing ──
        d = _debug_output / ORIGINAL_OUTPUT_DIR
        if d.exists():
            files = sorted(d.glob(f"*{JSONL_FILE_EXTENSION}"))
            total_lines = 0
            log.info("%s/ (%d files):", ORIGINAL_OUTPUT_DIR, len(files))
            log.info("%-45s %8s  %10s", "File", "Records", "Size")
            log.info("%s %s  %s", "─" * 45, "─" * 8, "─" * 10)
            for f in files:
                with open(f, encoding=FILE_ENCODING) as fh:
                    lines = sum(1 for _ in fh)
                total_lines += lines
                size_kb = f.stat().st_size / 1024
                log.info("%-45s %8s  %8.1f KB", f.name, f"{lines:,}", size_kb)
            log.info("%s %s  %s", "─" * 45, "─" * 8, "─" * 10)
            log.info("%-45s %8s", "TOTAL", f"{total_lines:,}")

        # ── Verify no cleaned/ dir was created ──
        cleaned_dir = _debug_output / "cleaned"
        if cleaned_dir.exists():
            log.warning("cleaned/ directory exists — should NOT be in temp workspace!")
        else:
            log.success("No cleaned/ directory in temp workspace (correct)")

        # ── Verify SENSITIVE marker ──
        marker = _debug_output / SENSITIVE_MARKER_NAME
        if marker.exists():
            log.success("%s present", SENSITIVE_MARKER_NAME)
        else:
            log.warning("%s missing!", SENSITIVE_MARKER_NAME)

        log.info("─" * 70)

        if result["errors"]:
            sys.exit(1)
        sys.exit(0)
    except KeyboardInterrupt:
        log.warning("Extraction cancelled by user")
        sys.exit(130)
    except Exception as e:
        log.error("Fatal error: %s", e)
        sys.exit(1)
