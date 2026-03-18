#!/usr/bin/env python3
"""Canonical dataset extraction module for RePORTaLiN.

This is the **single** extraction module for all tabular dataset operations.
It provides:

1.  **Shared helpers** — type conversion, duplicate-column detection, JSONL
    writing, file-integrity checks — used by regression tests and the
    pipeline alike.
2.  **Secure extraction** — ``extract_datasets_to_session_tmp()`` discovers
    and extracts tabular files from ``data/raw/{STUDY}/datasets/`` into an
    OS-managed ``tempfile.TemporaryDirectory``.  **Nothing** is written to
    the permanent output tree (``output/{STUDY}/clean/...``) during
    extraction.  The temporary workspace is returned so the downstream
    sanitization step can consume it.

Security contract
-----------------
* Extracted JSONL is **still sensitive** — it may contain PHI.
* All outputs live inside an OS ``tempfile.TemporaryDirectory`` that is
  garbage-collected automatically when the context manager exits (or when
  the caller explicitly calls ``.cleanup()``).
* A ``_SENSITIVE.marker`` sentinel is written inside the temporary workspace
  so that any observer can verify the classification.
* **No** extracted JSONL is written to ``output/{STUDY}/clean/`` or any
  other permanent location.  That is the sanitization step's responsibility.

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

Type Conversion Logic
---------------------
    The module handles these type conversions:
    - pandas.NA, numpy.nan → None (JSON null)
    - numpy.int64, numpy.float64 → Python int, float
    - numpy.inf, -numpy.inf → None (JSON can't represent infinity)
    - pandas.Timestamp, datetime → ISO 8601 string
    - All other types preserved as-is

Duplicate Column Detection
--------------------------
    Columns are flagged as duplicates if:
    - Name matches pattern: base_name + optional '_' + digits (e.g., SUBJID2, AGE_1)
    - Base column exists (e.g., SUBJID for SUBJID2)
    - Content is 100% identical OR entirely null

    Columns are KEPT if they have any differing values from the base column.

Migration note (v0.14)
----------------------
    Prior to v0.14, extraction helpers lived in ``scripts/extract_data.py``
    and wrote PHI-containing output to the permanent output tree.  That
    module is now a backward-compatibility re-export shim — all logic
    lives here.
"""

from __future__ import annotations

import json
import re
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

JSONL_FILE_EXTENSION: str = ".jsonl"
"""Output file extension for JSONL format."""

FILE_ENCODING: str = "utf-8"
"""Default text encoding for file operations."""

# Directory Structure
ORIGINAL_OUTPUT_DIR: str = "original"
"""Subdirectory name for original (unmodified) JSONL files."""

CLEANED_OUTPUT_DIR: str = "cleaned"
"""Subdirectory name for cleaned (duplicate columns removed) JSONL files."""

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
DUPLICATE_COLUMN_PATTERN: str = r"^(.+?)_?(\d+)$"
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

MODULE_LOGGER_NAME: str = "extract_dataset"
"""Logger name for this module when run as standalone script."""

# Secure extraction constants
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
    "PHI sanitization must succeed before any artifact in this tree\n"
    "is promoted to a clean location.\n"
)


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
    "find_excel_files",
    # Helpers
    "check_file_integrity",
    "is_dataframe_empty",
    "convert_dataframe_to_jsonl",
    "clean_record_for_json",
    "clean_duplicate_columns",
    # Sensitivity marker
    "SENSITIVE_MARKER_NAME",
    "write_sensitivity_marker",
    "verify_sensitivity_marker",
    # Backward-compatible shim
    "extract_excel_to_jsonl",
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
            - np.integer, np.floating → int, float
            - np.inf, -np.inf → None
            - pd.Timestamp, datetime → str (ISO 8601)
            - Other types preserved as-is
    """
    cleaned = {}
    for key, value in record.items():
        if pd.isna(value):
            cleaned[key] = None
        elif isinstance(value, np.integer | np.floating):
            num_value = value.item()
            if not np.isfinite(value):
                cleaned[key] = None
            else:
                cleaned[key] = num_value
        elif isinstance(value, float | int):
            if isinstance(value, float) and not np.isfinite(value):
                cleaned[key] = None
            else:
                cleaned[key] = value
        elif isinstance(value, pd.Timestamp | np.datetime64 | datetime | date):
            cleaned[key] = str(value)
        else:
            cleaned[key] = value
    return cleaned


# ============================================================================
# Discovery helpers
# ============================================================================


def find_excel_files(directory: str) -> list[Path]:
    """Find all Excel files (.xlsx) in the specified directory.

    Recursively searches for Excel files matching the .xlsx extension pattern.

    Args:
        directory: Path to directory to search.

    Returns:
        List of Path objects for found Excel files. Empty list on error.
    """
    try:
        dir_path = Path(directory)
        if not dir_path.exists():
            log.warning(f"Directory does not exist: {directory}")
            vlog.detail(f"WARNING: Directory not found: {directory}")
            return []
        if not dir_path.is_dir():
            log.error(f"Path is not a directory: {directory}")
            vlog.detail(f"ERROR: Not a directory: {directory}")
            return []
        files = list(dir_path.glob(EXCEL_FILE_EXTENSION))
        log.debug(f"Found {len(files)} Excel files in {directory}")
        vlog.detail(f"Excel files discovered: {len(files)}")
        return files
    except Exception as e:
        log.error(f"Error searching for Excel files in {directory}: {e}")
        vlog.detail(f"ERROR: File search failed: {e}")
        return []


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

    Implements intelligent duplicate detection:
    1. Identify columns matching: base_name + optional '_' + digits
    2. Check if base column exists
    3. Remove if 100% identical OR entirely null
    4. Keep columns with ANY differing values
    """
    columns_to_keep = []
    columns_to_remove = []
    removal_reasons = {}

    for col in df.columns:
        match = re.match(DUPLICATE_COLUMN_PATTERN, str(col))
        if match:
            base_name = match.group(1)
            if base_name in df.columns:
                try:
                    if df[col].isna().all():
                        columns_to_remove.append(col)
                        removal_reasons[col] = "entirely null"
                        log.debug(f"Marking '{col}' for removal (entirely null)")
                        vlog.detail(f"Marking '{col}' for removal (entirely null)")
                    else:
                        base_col = df[base_name]
                        dup_col = df[col]
                        both_na = base_col.isna() & dup_col.isna()
                        both_equal = base_col == dup_col
                        all_match = (both_na | both_equal).all()

                        if all_match:
                            columns_to_remove.append(col)
                            removal_reasons[col] = f"100% identical to '{base_name}'"
                            log.debug(
                                f"Marking '{col}' for removal (100% identical to '{base_name}')"
                            )
                            vlog.detail(
                                f"Marking '{col}' for removal (100% identical to '{base_name}')"
                            )
                        else:
                            columns_to_keep.append(col)
                            match_count = (both_na | both_equal).sum()
                            match_pct = (match_count / len(df) * 100) if len(df) > 0 else 0
                            log.debug(
                                f"Keeping '{col}' ({match_pct:.1f}% similar to '{base_name}', not 100%)"
                            )
                            vlog.detail(
                                f"Keeping '{col}' ({match_pct:.1f}% similar to '{base_name}')"
                            )
                except Exception as e:
                    columns_to_keep.append(col)
                    log.warning(
                        f"Could not compare '{col}' with '{base_name}': {e}. Keeping column for safety."
                    )
                    vlog.detail(f"Keeping '{col}' (comparison failed: {e})")
            else:
                columns_to_keep.append(col)
                log.debug(f"Keeping '{col}' (base column '{base_name}' not found)")
        else:
            columns_to_keep.append(col)

    if columns_to_remove:
        removal_summary = [f"{col} ({removal_reasons[col]})" for col in columns_to_remove]
        tqdm.write(
            f"    → Removing {len(columns_to_remove)} duplicate column(s): {', '.join(columns_to_remove)}"
        )
        log.info(
            f"Removed {len(columns_to_remove)} duplicate columns: {', '.join(removal_summary)}"
        )
        vlog.detail(f"Duplicate columns removed: {', '.join(removal_summary)}")
    else:
        log.debug("No duplicate columns found to remove")
        vlog.detail("No duplicate columns found")

    return df[columns_to_keep].copy()


def check_file_integrity(file_path: Path) -> bool:
    """Check if JSONL file is valid and readable.

    Validates: file exists, is non-empty, first line is valid JSON dict.
    """
    try:
        if not file_path.exists() or file_path.stat().st_size == 0:
            return False
        with open(file_path, encoding=FILE_ENCODING) as f:
            first_line = f.readline().strip()
            if not first_line:
                return False
            data = json.loads(first_line)
            return isinstance(data, dict) and len(data) > 0
    except (json.JSONDecodeError, OSError):
        return False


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
        with open(output_file, "w", encoding=FILE_ENCODING) as f:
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
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                    log.debug(f"Created metadata-only record for {source_filename}")
                    vlog.detail(
                        f"Metadata record created (empty file with {len(df.columns)} columns)"
                    )
                except (TypeError, ValueError) as e:
                    error_msg = f"JSON serialization error for metadata in {source_filename}: {e}"
                    log.error(error_msg)
                    vlog.detail(f"ERROR: {error_msg}")
                    raise
                return 1

            records = 0
            skipped_rows = 0
            for row_idx, row in df.iterrows():
                try:
                    record = clean_record_for_json(row.to_dict())
                    record[SOURCE_FILE_KEY] = source_filename
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                    records += 1
                except (TypeError, ValueError) as e:
                    skipped_rows += 1
                    log.warning(
                        f"Skipping row {row_idx} in {source_filename} due to JSON error: {e}"
                    )
                    vlog.detail(f"WARNING: Row {row_idx} skipped (JSON serialization failed: {e})")
                    continue

            if skipped_rows > 0:
                log.warning(
                    f"Skipped {skipped_rows} rows in {source_filename} due to serialization errors"
                )
                vlog.detail(f"Total skipped rows: {skipped_rows} out of {len(df)}")

            return records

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
# Single-file processing (legacy API used by regression tests)
# ============================================================================


def process_excel_file(excel_file: Path, output_dir: str) -> tuple[bool, int, str | None]:
    """Process a single Excel file to JSONL (original + cleaned versions).

    Creates output_dir/original/ and output_dir/cleaned/ with the converted
    JSONL. Used by regression tests and golden-file generators.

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
            df = pd.read_excel(excel_file, engine=EXCEL_ENGINE)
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
# Main orchestrator — secure temp extraction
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
    keep the returned ``_tmpdir`` object alive until the sanitization step
    consumes the contents, then call ``.cleanup()``.

    Returns
    -------
    dict
        Extraction summary with keys: ``files_found``, ``files_created``,
        ``total_records``, ``errors``, ``processing_time``, ``output_dir``,
        ``sensitive``, ``_tmpdir``.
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
    print("\nDataset extraction complete:")
    print(f"  ✓ {total_records} total records extracted")
    print(f"  ✓ {files_created}/{len(files)} files processed")
    print(f"  → Secure temp output: {_output_dir}")
    if errors:
        print(f"  ✗ {len(errors)} errors")

    log.info(
        f"Dataset extraction complete: {total_records} records, {files_created} files, "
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
# Backward-compatible shim
# ============================================================================


def extract_excel_to_jsonl() -> dict[str, Any]:
    """Backward-compatible shim — delegates to secure temp extraction.

    .. deprecated:: 0.14.0
        Use :func:`extract_datasets_to_session_tmp` directly.
    """
    import warnings

    warnings.warn(
        "extract_excel_to_jsonl() is deprecated. Use extract_datasets_to_session_tmp() directly.",
        DeprecationWarning,
        stacklevel=2,
    )
    return extract_datasets_to_session_tmp()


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
