#!/usr/bin/env python3
"""Canonical dataset extraction module for RePORTaLiN.

This is the single dataset extraction module for the active single-study,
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

import re  # noqa: F401 — re-exported via DUPLICATE_COLUMN_PATTERN for backward compat
import sys
import tempfile
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from tqdm import tqdm

import config
from scripts.extraction.io import (
    JSONL_EXT,
    atomic_write_jsonl,
    discover_files,
)
from scripts.extraction.io.discovery import DEFAULT_JUNK_FILENAMES, SUPPORTED_TABULAR_EXTENSIONS
from scripts.utils import logging_system as log

vlog = log.get_verbose_logger()

# ============================================================================
# Module Constants
# ============================================================================

# File Configuration
EXCEL_ENGINE: str = "openpyxl"
"""Excel file reading engine for .xlsx files."""

EXCEL_FILE_EXTENSION: str = "*.xlsx"
"""Glob pattern for Excel files to process."""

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

# CLEANED_OUTPUT_DIR removed — cleaning now happens at the sanitization
# stage and output is placed in its designated permanent location only.
# Kept as a module-level alias for backward compatibility with tests that
# reference the constant; new code must NOT create this dir in the temp
# workspace.
CLEANED_OUTPUT_DIR: str = "cleaned"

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

# Duplicate Column Detection
DUPLICATE_COLUMN_PATTERN: str = config.DUPLICATE_COLUMN_PATTERN
r"""Regex pattern to identify duplicate columns (e.g., SUBJID2, NAME_3).

Pattern matches:
    - Any base name (captured in group 1)
    - Optional underscore
    - One or more digits at end (captured in group 2)

Examples:
    - SUBJID2 → base: SUBJID, suffix: 2
    - NAME_3 → base: NAME, suffix: 3
    - AGE1 → base: AGE, suffix: 1
"""

# Return Dictionary Keys
RESULT_FILES_FOUND: str = "files_found"
"""Key for total Excel files found in extraction results."""

RESULT_FILES_CREATED: str = "files_created"
"""Key for number of JSONL files successfully created."""

RESULT_FILES_SKIPPED: str = "files_skipped"
"""Key for number of files skipped (already exist with valid content)."""

RESULT_TOTAL_RECORDS: str = "total_records"
"""Key for total number of records processed across all files."""

RESULT_ERRORS: str = "errors"
"""Key for list of error messages encountered during processing."""

RESULT_PROCESSING_TIME: str = "processing_time"
"""Key for total processing time in seconds."""

# Logging Configuration
DEFAULT_LOG_LEVEL: int = 20
"""Default logging level (INFO) when LOG_LEVEL not configured."""

MODULE_LOGGER_NAME: str = "scripts.extraction.extract_dataset"
"""Logger name for this module when run as standalone script."""

# Secure extraction constants
SUPPORTED_EXTENSIONS: tuple[str, ...] = SUPPORTED_TABULAR_EXTENSIONS
"""File extensions recognised as tabular datasets.

Alias of :data:`scripts.extraction.io.discovery.SUPPORTED_TABULAR_EXTENSIONS`.
"""

JUNK_FILENAMES: frozenset[str] = DEFAULT_JUNK_FILENAMES
"""Files/directories unconditionally ignored during discovery.

Alias of :data:`scripts.extraction.io.discovery.DEFAULT_JUNK_FILENAMES`.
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
_TABULAR_NA_OPTIONS: dict[str, object] = {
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
# Exported symbols
# ============================================================================

__all__ = [
    # Primary entry point
    "extract_datasets_to_session_tmp",
    # Single-file processing (used by regression tests)
    "process_excel_file",
    "extract_single_dataset",
    # Discovery
    "discover_dataset_files",
    # Helpers
    "is_dataframe_empty",
    "convert_dataframe_to_jsonl",
    "clean_record_for_json",
    "clean_duplicate_columns",
    # Sensitivity marker
    "SENSITIVE_MARKER_NAME",
    "write_sensitivity_marker",
    "verify_sensitivity_marker",
]


# ============================================================================
# Type-conversion helpers
# ============================================================================


def clean_record_for_json(record: dict) -> dict:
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
    cleaned = {}
    for key, value in record.items():
        if pd.isna(value):
            cleaned[key] = None
        elif isinstance(value, np.integer):
            cleaned[key] = value.item()
        elif isinstance(value, np.floating):
            num_value = value.item()
            if not np.isfinite(value):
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
                if value.hour == 0 and value.minute == 0 and value.second == 0 and value.microsecond == 0:
                    cleaned[key] = value.strftime("%Y-%m-%d")
                else:
                    cleaned[key] = value.isoformat()
            elif isinstance(value, date):
                cleaned[key] = value.isoformat()  # already date-only
            else:
                # np.datetime64 — convert via pd.Timestamp for uniform handling
                ts2 = pd.Timestamp(value)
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


def clean_duplicate_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Remove duplicate columns ending with numeric suffixes.

    Delegates to :func:`scripts.extraction.dedup.clean_duplicate_columns`.
    Kept here for backward compatibility with existing imports.
    """
    from scripts.extraction.dedup import clean_duplicate_columns as _dedup

    return _dedup(df)


# ============================================================================
# JSONL conversion
# ============================================================================


# --- Atomic JSONL helpers ---


def _iter_clean_json_rows(df: pd.DataFrame):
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


def convert_dataframe_to_jsonl(df: pd.DataFrame, output_file: Path, source_filename: str) -> int:
    """Convert DataFrame to JSONL format, handling empty DataFrames with column metadata.

    Writes one JSON object per line. Each record includes a source_file field
    for provenance tracking. Empty DataFrames (with columns but no data) are
    saved as a single metadata record preserving schema.

    Args:
        df: DataFrame to convert.
        output_file: Path where JSONL file will be written.
        source_filename: Original filename (for provenance tracking).

    Returns:
        Number of records written.
    """
    try:
        if len(df) == 0 and len(df.columns) > 0:
            record = dict.fromkeys(df.columns)
            record.update(
                {
                    SOURCE_FILE_KEY: source_filename,
                    METADATA_KEY: {
                        METADATA_TYPE_KEY: METADATA_TYPE_COLUMN_STRUCTURE,
                        METADATA_COLUMNS_KEY: list(df.columns),
                        METADATA_NOTE_KEY: METADATA_NOTE_EMPTY_FILE,
                    },
                }
            )
            try:
                _atomic_write_jsonl_records(output_file, [record])
                log.debug(f"Created metadata-only record for {source_filename}")
                vlog.detail(f"Metadata record created (empty file with {len(df.columns)} columns)")
            except (TypeError, ValueError) as e:
                error_msg = f"JSON serialization error for metadata in {source_filename}: {e}"
                log.error(error_msg)
                vlog.detail(f"ERROR: {error_msg}")
                raise
            return 1

        records: list[dict[str, Any]] = []
        skipped_rows = 0
        for row_idx, record in _iter_clean_json_rows(df):
            try:
                record[SOURCE_FILE_KEY] = source_filename
                records.append(record)
            except (TypeError, ValueError) as e:
                skipped_rows += 1
                log.warning(f"Skipping row {row_idx} in {source_filename} due to JSON error: {e}")
                vlog.detail(f"WARNING: Row {row_idx} skipped (JSON serialization failed: {e})")
                continue

        _atomic_write_jsonl_records(output_file, records)

        if skipped_rows > 0:
            log.warning(
                f"Skipped {skipped_rows} rows in {source_filename} due to serialization errors"
            )
            vlog.detail(f"Total skipped rows: {skipped_rows} out of {len(df)}")

        return len(records)

    except OSError as e:
        error_msg = f"File I/O error writing to {output_file}: {e}"
        log.error(error_msg)
        vlog.detail(f"ERROR: {error_msg}")
        raise
    except Exception as e:
        error_msg = f"Unexpected error in convert_dataframe_to_jsonl for {source_filename}: {e}"
        log.error(error_msg)
        vlog.detail(f"ERROR: {error_msg}")
        raise


# ============================================================================
# Single-file processing utilities used by regression tests and targeted runs
# ============================================================================


def process_excel_file(excel_file: Path, output_dir: str) -> tuple[bool, int, str | None]:
    """Process a single Excel file to JSONL (original + cleaned versions).

    .. note::
       This is a **test-only** utility used by regression tests and golden-file
       generators.  Production extraction uses :func:`extract_single_dataset`,
       which writes only originals into the secure temp workspace.  The cleaned
       output is produced later by the sanitization step.

    Creates ``output_dir/original/`` and ``output_dir/cleaned/`` with the
    converted JSONL so regression tests can verify both the raw extraction
    and the duplicate-column removal independently.

    Args:
        excel_file: Path to the .xlsx file.
        output_dir: Base output directory (subdirs created automatically).

    Returns:
        (success, record_count, error_message)
    """
    start_time = time.time()
    try:
        original_dir = Path(output_dir) / ORIGINAL_OUTPUT_DIR
        cleaned_dir = Path(output_dir) / CLEANED_OUTPUT_DIR

        try:
            original_dir.mkdir(exist_ok=True, parents=True)
            cleaned_dir.mkdir(exist_ok=True, parents=True)
            vlog.detail(
                f"Created/verified output directories: {ORIGINAL_OUTPUT_DIR}, {CLEANED_OUTPUT_DIR}"
            )
        except OSError as e:
            error_msg = f"Failed to create output directories for {excel_file.name}: {e}"
            log.error(error_msg)
            vlog.detail(f"ERROR: {error_msg}")
            return False, 0, error_msg

        output_file = original_dir / f"{excel_file.stem}{JSONL_FILE_EXTENSION}"
        output_file_cleaned = cleaned_dir / f"{excel_file.stem}{JSONL_FILE_EXTENSION}"

        with vlog.step("Loading Excel file"):
            df = pd.read_excel(excel_file, engine=EXCEL_ENGINE, **_TABULAR_NA_OPTIONS)
            vlog.metric("Rows", len(df))
            vlog.metric("Columns", len(df.columns))

        if is_dataframe_empty(df):
            tqdm.write(f"  ⊘ Skipping {excel_file.name} (empty)")
            return False, 0, None

        with vlog.step("Saving original version"):
            records_count = convert_dataframe_to_jsonl(df, output_file, excel_file.name)
            vlog.detail(f"Created: {output_file.name} ({records_count} records)")
            tqdm.write(
                f"  ✓ Created original/{output_file.name} with {records_count} rows (original)"
            )

        with vlog.step("Cleaning duplicate columns"):
            df_cleaned = clean_duplicate_columns(df)
            vlog.detail(f"Removed {len(df.columns) - len(df_cleaned.columns)} duplicate columns")

        with vlog.step("Saving cleaned version"):
            records_count_cleaned = convert_dataframe_to_jsonl(
                df_cleaned, output_file_cleaned, excel_file.name
            )
            vlog.detail(f"Created: {output_file_cleaned.name} ({records_count_cleaned} records)")
            tqdm.write(
                f"  ✓ Created cleaned/{output_file_cleaned.name} with {records_count_cleaned} rows (cleaned)"
            )

        elapsed_time = time.time() - start_time
        vlog.timing("Total processing time", elapsed_time)

        return True, records_count, None
    except Exception as e:
        error_msg = f"Error processing {excel_file.name}: {str(e)}"
        tqdm.write(f"  ✗ {error_msg}")
        log.error(error_msg)
        vlog.detail(f"ERROR: {error_msg}")
        elapsed_time = time.time() - start_time
        vlog.timing("Processing time before error", elapsed_time)
        return False, 0, error_msg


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
        df = pd.read_csv(path, encoding=FILE_ENCODING, **_TABULAR_NA_OPTIONS)
        return [("sheet1", df)]

    if ext == ".xlsx":
        xls = pd.ExcelFile(path, engine="openpyxl")
        return [(name, xls.parse(name, **_TABULAR_NA_OPTIONS)) for name in xls.sheet_names]

    if ext == ".xls":
        xls = pd.ExcelFile(path, engine="xlrd")
        return [(name, xls.parse(name, **_TABULAR_NA_OPTIONS)) for name in xls.sheet_names]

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

    The secure temp workspace holds only the original (unmodified) extraction.
    Cleaned output (with duplicate columns removed) is produced later by the
    sanitization step and placed directly in its designated permanent location.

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

        tqdm.write(
            f"  ✓ {file_path.name} [{sheet_name}] → {count_orig} records "
            f"({len(df.columns)} cols)"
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
# Main orchestrator — secure temp extraction
# ============================================================================


def extract_datasets_to_session_tmp(
    *,
    datasets_dir: str | Path | None = None,
    output_dir: str | Path | None = None,
    study_name: str | None = None,
) -> dict[str, Any]:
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

    # --- resolve output dir ---
    _tmpdir_obj: tempfile.TemporaryDirectory[str] | None = None
    if output_dir is not None:
        _output_dir = Path(output_dir)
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

    for f in tqdm(files, desc="Extracting datasets", unit="file", file=sys.stdout):
        ok, count, err = extract_single_dataset(f, _output_dir, _study, extraction_ts)
        if ok:
            files_created += 1
            total_records += count
        elif err:
            errors.append({"file": f.name, "error": err})

    elapsed = time.time() - overall_start

    # --- summary ---
    trio_dest = Path(config.TRIO_DATASETS_DIR)
    print("\nDataset extraction complete:")
    print(f"  ✓ {total_records} total records extracted")
    print(f"  ✓ {files_created}/{len(files)} files processed")
    print(f"  → Sanitized output will be written to: {trio_dest}")
    if errors:
        print(f"  ✗ {len(errors)} errors")

    log.info(
        f"[DATASET EXTRACTION] study={_study} files={len(files)} created={files_created} "
        f"records={total_records} errors={len(errors)} elapsed={elapsed:.1f}s"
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
        "errors": [{"file": "", "error": msg}],
        "processing_time": time.time() - start,
        "output_dir": "",
        "sensitive": True,
        "_tmpdir": None,
    }


# ============================================================================
# CLI entry point
# ============================================================================

if __name__ == "__main__":
    # ── DEBUG-ONLY entry point ──
    # When run directly (python -m scripts.extraction.extract_dataset),
    # output persists in tmp/dataset_extractions/ for manual inspection.
    #
    # PRODUCTION path: main.py → extract_datasets_to_session_tmp() with no
    # output_dir → writes to an OS-managed tempfile.TemporaryDirectory that
    # the sanitization step consumes, then main.py calls _tmpdir.cleanup()
    # so no sensitive originals persist on disk.
    import argparse

    _parser = argparse.ArgumentParser(
        description="DEBUG: extract datasets to tmp/dataset_extractions/",
    )
    _parser.add_argument(
        "-v", "--verbose", action="store_true",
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
        print("=" * 70)
        print("  ⚠  DEBUG MODE — dataset extraction")
        print(f"  Study:   {config.STUDY_NAME}")
        print(f"  Source:  {config.DATASETS_DIR}")
        print(f"  Output:  {_debug_output}")
        if _args.verbose:
            print("  Log:     VERBOSE (DEBUG level)")
        else:
            print("  Log:     SIMPLE  (INFO level, use -v for verbose)")
        print("=" * 70)
        print()

        result = extract_datasets_to_session_tmp(output_dir=str(_debug_output))

        # ── Summary ──
        print()
        print("─" * 70)
        print("  EXTRACTION SUMMARY")
        print("─" * 70)
        print(f"  Files found:   {result['files_found']}")
        print(f"  Files created: {result['files_created']}")
        print(f"  Files skipped: {result['files_skipped']}")
        print(f"  Total records: {result['total_records']}")
        print(f"  Errors:        {len(result['errors'])}")
        print(f"  Time:          {result['processing_time']:.1f}s")
        print(f"  Output dir:    {result['output_dir']}")

        if result["errors"]:
            print("\n  ⚠ ERRORS:")
            for err in result["errors"]:
                print(f"    • {err}")

        # ── File listing ──
        d = _debug_output / ORIGINAL_OUTPUT_DIR
        if d.exists():
            files = sorted(d.glob(f"*{JSONL_FILE_EXTENSION}"))
            total_lines = 0
            print(f"\n  {ORIGINAL_OUTPUT_DIR}/ ({len(files)} files):")
            print(f"  {'File':<45s} {'Records':>8s}  {'Size':>10s}")
            print(f"  {'─'*45} {'─'*8}  {'─'*10}")
            for f in files:
                with open(f, encoding=FILE_ENCODING) as fh:
                    lines = sum(1 for _ in fh)
                total_lines += lines
                size_kb = f.stat().st_size / 1024
                print(f"  {f.name:<45s} {lines:>8,}  {size_kb:>8.1f} KB")
            print(f"  {'─'*45} {'─'*8}  {'─'*10}")
            print(f"  {'TOTAL':<45s} {total_lines:>8,}")

        # ── Verify no cleaned/ dir was created ──
        cleaned_dir = _debug_output / "cleaned"
        if cleaned_dir.exists():
            print("\n  ⚠ WARNING: cleaned/ directory exists — should NOT be in temp workspace!")
        else:
            print("\n  ✓ No cleaned/ directory in temp workspace (correct)")

        # ── Verify SENSITIVE marker ──
        marker = _debug_output / SENSITIVE_MARKER_NAME
        if marker.exists():
            print(f"  ✓ {SENSITIVE_MARKER_NAME} present")
        else:
            print(f"  ⚠ {SENSITIVE_MARKER_NAME} missing!")

        print("─" * 70)

        if result["errors"]:
            sys.exit(1)
        sys.exit(0)
    except KeyboardInterrupt:
        print("\n⚠ Extraction cancelled by user")
        sys.exit(130)
    except Exception as e:
        print(f"\n✗ Fatal error: {e}")
        sys.exit(1)
