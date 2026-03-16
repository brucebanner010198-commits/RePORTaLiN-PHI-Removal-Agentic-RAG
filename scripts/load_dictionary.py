"""Data dictionary loader with multi-table detection and JSONL export.

This module processes study data dictionaries from tabular files (Excel and CSV),
detecting multiple tables within sheets and exporting them as JSONL files for
downstream processing.  It implements intelligent table boundary detection,
column deduplication, and metadata enrichment.

Phase 2 contract
~~~~~~~~~~~~~~~~
* **Source**: ``data/raw/{STUDY_NAME}/data_dictionary/``
* **Supported formats**: ``.xlsx``, ``.xls``, ``.csv``
* **Output**: ``output/{STUDY_NAME}/clean/jsonl/data_dictionary_mappings/``
* **Determinism**: repeated runs over the same inputs produce identical outputs.

Architecture:
    The module implements a three-stage pipeline:
    1. Discovery: find all supported dictionary files in the study directory
    2. Parsing: read sheets/tables, detect multi-table boundaries, normalise
    3. Export: save tables as JSONL with metadata for provenance tracking

Key Features:
    - Multi-file discovery across .xlsx, .xls, .csv formats
    - Multi-table detection within single Excel sheets
    - Column name deduplication for unnamed/duplicate columns
    - "Ignore below" marker support for separating main/extra tables
    - Metadata injection (__sheet__, __table__, __source_file__) for data lineage
    - Clear failure on missing/empty dictionary source
    - Robust error handling with detailed logging
    - Progress tracking with tqdm and verbose logging

Table Detection Algorithm:
    Tables are detected by finding contiguous non-empty regions:
    1. Identify horizontal strips (separated by fully empty rows)
    2. Within each strip, find vertical segments (separated by fully empty columns)
    3. Extract each segment as a separate table with its own header row
    4. Filter empty tables and apply header deduplication

Typical Usage:
    # Using defaults from config
    >>> from scripts.load_dictionary import load_study_dictionary
    >>> success = load_study_dictionary()

    # Custom dictionary directory + output
    >>> success = load_study_dictionary(
    ...     dictionary_dir='data/raw/MyStudy/data_dictionary',
    ...     json_output_dir='output/MyStudy/clean/jsonl/data_dictionary_mappings'
    ... )

    # Process with pandas NA handling
    >>> success = load_study_dictionary(preserve_na=False)

Dependencies:
    - pandas: Excel/CSV parsing and DataFrame operations
    - tqdm: Progress visualization
    - scripts.utils.logging_system: Centralized logging
    - config: Default paths and settings

Notes:
    - The "ignore below" marker allows separating supplementary tables
    - Tables after the marker are saved to an "extras" subdirectory
    - Each table gets metadata fields for traceability
    - File overwrites are prevented; existing files are skipped
    - All errors are logged but processing continues for other tables
"""

__all__ = [
    "load_study_dictionary",
    "discover_dictionary_files",
    "process_excel_file",
    "process_csv_file",
]

import os
import sys
import time

import pandas as pd
from tqdm import tqdm

import config
from scripts.utils import logging_system as log

vlog = log.get_verbose_logger()

# Constants for table processing
IGNORE_BELOW_MARKER = "ignore below"
EXTRA_TABLES_DIR = "extras"
UNNAMED_COLUMN_PREFIX = "Unnamed"
METADATA_SHEET_KEY = "__sheet__"
METADATA_TABLE_KEY = "__table__"
METADATA_SOURCE_FILE_KEY = "__source_file__"

# Supported dictionary file extensions (deterministic ordering)
SUPPORTED_EXTENSIONS: tuple[str, ...] = (".xlsx", ".xls", ".csv")


def _deduplicate_columns(columns) -> list[str]:
    """Make column names unique by appending numeric suffixes to duplicates.

    This function handles duplicate column names (common in Excel with merged cells
    or unnamed columns) by appending _1, _2, etc. to subsequent occurrences. It also
    converts NaN/null values to "Unnamed" prefix.

    Args:
        columns: Iterable of column names (can include None/NaN values).

    Returns:
        List of unique column names with numeric suffixes for duplicates.

    Example:
        >>> cols = ['Name', 'Name', 'Age', None, 'Name']
        >>> _deduplicate_columns(cols)
        ['Name', 'Name_1', 'Age', 'Unnamed', 'Name_2']

    Notes:
        - First occurrence keeps original name
        - Subsequent duplicates get _1, _2, ... suffixes
        - None/NaN values become "Unnamed" (or "Unnamed_1", etc.)
    """
    new_cols, counts = [], {}
    for col in columns:
        col_str = str(col) if pd.notna(col) else UNNAMED_COLUMN_PREFIX
        if col_str in counts:
            counts[col_str] += 1
            new_cols.append(f"{col_str}_{counts[col_str]}")
        else:
            new_cols.append(col_str)
            counts[col_str] = 0
    return new_cols


def _split_sheet_into_tables(df: pd.DataFrame) -> list[pd.DataFrame]:
    """Split DataFrame into multiple tables based on empty row/column boundaries.

    This implements a two-stage boundary detection algorithm:
    1. Find horizontal strips: contiguous row groups separated by fully empty rows
    2. Within each strip, find vertical segments separated by fully empty columns

    Each segment represents a separate table that can be independently processed.
    This handles Excel sheets with multiple tables laid out side-by-side or stacked.

    Args:
        df: Input DataFrame from Excel sheet (may contain multiple tables).

    Returns:
        List of DataFrames, each representing a detected table. Empty list if
        no tables found or if input is empty.

    Example:
        >>> # Sheet with two side-by-side tables
        >>> df = pd.DataFrame({
        ...     'A': [1, 2], 'B': [3, 4], 'C': [None, None], 'D': [5, 6]
        ... })
        >>> tables = _split_sheet_into_tables(df)
        >>> len(tables)
        2

    Raises:
        Does not raise exceptions; errors are logged and empty list returned.

    Notes:
        - Empty rows/columns are used as table boundaries
        - Tables with all-null data are filtered out
        - Row indices are reset for each table
        - Handles KeyError, IndexError, and general exceptions gracefully
        - All errors logged at ERROR level with debug traceback
    """
    try:
        if df.empty:
            log.debug("Received empty DataFrame, returning empty table list")
            return []

        log.debug(f"Analyzing DataFrame with shape {df.shape} for table boundaries")

        empty_rows = df.index[df.isnull().all(axis=1)].tolist()
        row_boundaries = [-1] + empty_rows + [df.shape[0]]
        horizontal_strips = [
            df.iloc[row_boundaries[i] + 1 : row_boundaries[i + 1]]
            for i in range(len(row_boundaries) - 1)
            if row_boundaries[i] + 1 < row_boundaries[i + 1]
        ]

        log.debug(f"Found {len(horizontal_strips)} horizontal strip(s)")

        all_tables = []
        for strip in horizontal_strips:
            empty_col_indices = [
                i for i, col in enumerate(strip.columns) if strip[col].isnull().all()
            ]
            col_boundaries = [-1] + empty_col_indices + [len(strip.columns)]
            for j in range(len(col_boundaries) - 1):
                start_col, end_col = col_boundaries[j] + 1, col_boundaries[j + 1]
                if start_col < end_col:
                    table_df = strip.iloc[:, start_col:end_col].copy()
                    table_df.dropna(how="all", inplace=True)
                    if not table_df.empty:
                        all_tables.append(table_df)

        log.debug(f"Detected {len(all_tables)} table(s) from DataFrame")
        return all_tables

    except (KeyError, IndexError) as e:
        log.error(f"DataFrame structure error during table splitting: {e}")
        log.debug("DataFrame info:", exc_info=True)
        return []  # Return empty list instead of crashing
    except Exception as e:
        log.error(f"Unexpected error splitting DataFrame into tables: {type(e).__name__}: {e}")
        log.debug("Full error details:", exc_info=True)
        return []


def _process_and_save_tables(
    all_tables: list[pd.DataFrame],
    sheet_name: str,
    output_dir: str,
    source_file: str = "",
) -> None:
    """Process detected tables, apply filters, add metadata, and save to JSONL files.

    For each table in the input list:
    1. Create sheet-specific output directory
    2. Check for "ignore below" marker (separates main/extra tables)
    3. Extract and deduplicate column headers from first row
    4. Add metadata fields (__sheet__, __table__, __source_file__) for provenance
    5. Save as JSONL file (one JSON object per line)

    Tables marked as "extra" (after ignore marker) are saved to an "extras"
    subdirectory for supplementary data not part of the main dictionary.

    Args:
        all_tables: List of DataFrames detected from a single sheet.
        sheet_name: Name of the source Excel sheet (used for directory/metadata).
        output_dir: Base directory for output files.
        source_file: Original filename for provenance tracking (stored in __source_file__).

    Returns:
        None. Files are written to disk; errors logged but processing continues.

    Side Effects:
        - Creates directories: {output_dir}/{sheet_name}/ and possibly .../extras/
        - Writes JSONL files: {sheet_name}_table_{N}.jsonl
        - Logs progress, warnings, and errors via logging_system
        - Updates verbose logger with metrics and timing

    Example:
        >>> tables = [pd.DataFrame({'A': [1, 2]}), pd.DataFrame({'B': [3, 4]})]
        >>> _process_and_save_tables(tables, 'MySheet', 'output/', 'dict.xlsx')
        # Creates: output/MySheet/MySheet_table_1.jsonl, MySheet_table_2.jsonl

    Notes:
        - Existing files are skipped (no overwrite)
        - Empty tables after header extraction are skipped
        - "ignore below" marker triggers extras mode for all subsequent tables
        - Each table gets unique metadata for data lineage tracking
        - All I/O errors are caught and logged; processing continues
    """
    folder_name = "".join(c for c in sheet_name if c.isalnum() or c in "._- ").strip()
    sheet_dir = os.path.join(output_dir, folder_name)

    try:
        os.makedirs(sheet_dir, exist_ok=True)
        log.debug(f"Created/verified sheet directory: '{sheet_dir}'")
    except (OSError, PermissionError) as e:
        log.error(f"Cannot create directory '{sheet_dir}': {e}")
        return  # Cannot proceed without directory
    except Exception as e:
        log.error(f"Unexpected error creating directory '{sheet_dir}': {e}")
        return

    log.debug(f"Processing {len(all_tables)} tables from sheet '{sheet_name}'")
    ignore_mode = False

    for i, table_df in enumerate(all_tables):
        table_start = time.time()

        table_df.reset_index(drop=True, inplace=True)

        # Validate table has rows before accessing
        if len(table_df) == 0:
            log.warning(f"Table {i + 1} from sheet '{sheet_name}' is empty after reset. Skipping.")
            continue

        if not ignore_mode:
            for idx, col in enumerate(table_df.iloc[0]):
                if IGNORE_BELOW_MARKER in str(col).lower().strip():
                    log.info(
                        f"'{IGNORE_BELOW_MARKER}' found in table {i + 1}. Subsequent → '{EXTRA_TABLES_DIR}'."
                    )
                    vlog.detail(
                        f"'{IGNORE_BELOW_MARKER}' found in table {i + 1}. Subsequent → '{EXTRA_TABLES_DIR}'."
                    )
                    ignore_mode = True
                    table_df = table_df.drop(table_df.columns[idx], axis=1)
                    break

        try:
            table_df.columns = _deduplicate_columns(table_df.iloc[0])
            table_df = table_df.iloc[1:].reset_index(drop=True)
        except IndexError as e:
            log.error(f"Cannot process table {i + 1} from sheet '{sheet_name}': Index error - {e}")
            continue

        if table_df.empty:
            log.debug(
                f"Table {i + 1} from sheet '{sheet_name}' is empty after removing header row. Skipping."
            )
            continue

        table_suffix = f"_table_{i + 1}" if len(all_tables) > 1 else "_table"
        if ignore_mode:
            extras_dir = os.path.join(sheet_dir, EXTRA_TABLES_DIR)
            try:
                os.makedirs(extras_dir, exist_ok=True)
                log.debug(f"Created/verified extras directory: '{extras_dir}'")
            except (OSError, PermissionError) as e:
                log.error(f"Cannot create extras directory '{extras_dir}': {e}")
                continue  # Skip this table, try next one
            except Exception as e:
                log.error(f"Unexpected error creating extras directory '{extras_dir}': {e}")
                continue

            table_name, metadata_name = (
                f"{EXTRA_TABLES_DIR}{table_suffix}",
                f"{folder_name}_{EXTRA_TABLES_DIR}{table_suffix}",
            )
            output_path = os.path.join(extras_dir, f"{table_name}.jsonl")
        else:
            table_name = metadata_name = f"{folder_name}{table_suffix}"
            output_path = os.path.join(sheet_dir, f"{table_name}.jsonl")

        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            log.warning(f"File exists. Skipping: {output_path}")
            vlog.detail(f"File exists. Skipping: {output_path}")
            continue

        # Verbose logging for each table
        with vlog.step(f"Table {i + 1} ({table_name})"):
            vlog.metric("Rows", len(table_df))
            vlog.metric("Columns", len(table_df.columns))

            try:
                table_df[METADATA_SHEET_KEY], table_df[METADATA_TABLE_KEY] = (
                    sheet_name,
                    metadata_name,
                )
                if source_file:
                    table_df[METADATA_SOURCE_FILE_KEY] = source_file
                table_df.to_json(output_path, orient="records", lines=True, force_ascii=False)
                log.info(f"Saved {len(table_df)} rows → '{output_path}'")
                vlog.detail(f"Saved to: {output_path}")
            except (OSError, PermissionError) as e:
                log.error(f"Failed to write table to '{output_path}': {e}")
                vlog.detail(f"ERROR: Write failed - {e}")
                continue  # Skip this table, continue with next
            except Exception as e:
                log.error(f"Unexpected error saving table '{table_name}': {type(e).__name__}: {e}")
                vlog.detail(f"ERROR: {type(e).__name__}: {e}")
                continue  # Skip this table, continue with next

            table_elapsed = time.time() - table_start
            vlog.timing("Table processing time", table_elapsed)


def process_excel_file(excel_path: str, output_dir: str, preserve_na: bool = True) -> bool:
    """Extract all tables from an Excel file and save as JSONL files.

    This is the main processing function that orchestrates the complete pipeline:
    1. Load Excel file and enumerate all sheets
    2. For each sheet, detect embedded tables using boundary analysis
    3. Process and export each table with metadata enrichment
    4. Track progress with tqdm and log detailed metrics

    Args:
        excel_path: Path to input Excel file (.xlsx or .xls).
        output_dir: Directory where JSONL files will be created.
        preserve_na: If True, only empty strings treated as NA; if False,
            use pandas defaults (None, NaN, 'NA', etc. all become NaN).
            Default is True to preserve literal 'NA' values in data.

    Returns:
        True if all sheets processed successfully, False if any errors occurred.
        Processing continues even after errors; partial results are saved.

    Example:
        >>> # Process with default NA handling
        >>> success = process_excel_file(
        ...     'data/raw/dictionary.xlsx',
        ...     'output/dictionary_tables'
        ... )
        >>> if success:
        ...     print("All sheets processed successfully")

        >>> # Use pandas default NA values
        >>> success = process_excel_file(
        ...     'data/raw/dictionary.xlsx',
        ...     'output/dictionary_tables',
        ...     preserve_na=False
        ... )

    Raises:
        Does not raise exceptions; all errors are caught, logged, and False returned.

    Side Effects:
        - Creates output_dir and subdirectories as needed
        - Writes JSONL files for each detected table
        - Displays progress bar in stdout (via tqdm)
        - Logs to configured logger at multiple levels (INFO, ERROR, DEBUG)
        - Measures and logs timing metrics via verbose logger

    Notes:
        - Each sheet can contain multiple tables (side-by-side or stacked)
        - Tables are auto-detected using empty row/column boundaries
        - First row of each table is treated as header
        - Empty sheets/tables are skipped with INFO message
        - File I/O errors are logged but don't stop processing
        - Progress bar format: name | ██████ | N/M [elapsed<remaining]
    """
    overall_start = time.time()

    log.info(f"Processing: '{excel_path}'")
    log.info(f"Output → '{output_dir}'")

    try:
        os.makedirs(output_dir, exist_ok=True)
    except Exception as e:
        log.error(f"Cannot create output directory '{output_dir}': {e}")
        return False

    try:
        with pd.ExcelFile(excel_path) as xls:
            log.debug(
                f"Excel file loaded successfully. Found {len(xls.sheet_names)} sheets: {xls.sheet_names}"
            )
            success = True

            # Start verbose logging context
            with vlog.file_processing(
                os.path.basename(excel_path), total_records=len(xls.sheet_names)
            ):
                vlog.metric("Total sheets", len(xls.sheet_names))

                # Progress bar for processing sheets
                for sheet_index, sheet_name in enumerate(
                    tqdm(
                        xls.sheet_names,
                        desc="Processing sheets",
                        unit="sheet",
                        file=sys.stdout,
                        dynamic_ncols=True,
                        leave=True,
                        bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]",
                    )
                ):
                    sheet_start = time.time()
                    try:
                        with vlog.step(
                            f"Sheet {sheet_index + 1}/{len(xls.sheet_names)}: '{sheet_name}'"
                        ):
                            tqdm.write(f"--- Sheet: '{sheet_name}' ---")
                            parse_opts = (
                                {"header": None, "keep_default_na": False, "na_values": [""]}
                                if preserve_na
                                else {"header": None}
                            )
                            all_tables = _split_sheet_into_tables(
                                pd.read_excel(xls, sheet_name=sheet_name, **parse_opts)
                            )

                            if not all_tables:
                                tqdm.write(f"INFO: No tables found in '{sheet_name}'")
                                vlog.detail("No tables found in this sheet")
                            else:
                                tqdm.write(
                                    f"INFO: Found {len(all_tables)} table(s) in '{sheet_name}'"
                                )
                                vlog.metric("Tables detected", len(all_tables))
                                _process_and_save_tables(
                                    all_tables,
                                    sheet_name,
                                    output_dir,
                                    source_file=os.path.basename(excel_path),
                                )

                            sheet_elapsed = time.time() - sheet_start
                            vlog.timing("Sheet processing time", sheet_elapsed)
                    except Exception as e:
                        tqdm.write(f"ERROR: Error on sheet '{sheet_name}': {e}")
                        log.error(f"Error processing sheet '{sheet_name}': {e}")
                        vlog.detail(f"ERROR: {str(e)}")
                        sheet_elapsed = time.time() - sheet_start
                        vlog.timing("Sheet processing time before error", sheet_elapsed)
                        success = False
    except Exception as e:
        log.error(f"Error reading Excel file '{excel_path}': {e}")
        log.debug("Full error details:", exc_info=True)
        return False

    overall_elapsed = time.time() - overall_start
    vlog.timing("Overall processing time", overall_elapsed)

    if success:
        log.success("Excel processing complete!")
    else:
        log.warning("Excel processing completed with some errors")

    return success


def discover_dictionary_files(dictionary_dir: str) -> list[str]:
    """Discover all supported dictionary files in the given directory.

    Scans the directory for files with supported extensions (.xlsx, .xls, .csv),
    returning them in sorted order for deterministic processing.

    Args:
        dictionary_dir: Absolute path to the data dictionary directory
            (e.g., ``data/raw/{STUDY_NAME}/data_dictionary/``).

    Returns:
        Sorted list of absolute file paths for supported dictionary files.

    Raises:
        FileNotFoundError: If ``dictionary_dir`` does not exist.
        ValueError: If no supported dictionary files are found in the directory.

    Example:
        >>> files = discover_dictionary_files('data/raw/Indo-VAP/data_dictionary/')
        >>> files  # doctest: +SKIP
        ['/abs/path/data/raw/Indo-VAP/data_dictionary/RePORT_DEB_to_Tables_mapping.xlsx']
    """
    if not os.path.isdir(dictionary_dir):
        raise FileNotFoundError(
            f"Data dictionary directory not found: {dictionary_dir}\n"
            f"Expected: data/raw/{{STUDY_NAME}}/data_dictionary/"
        )

    found: list[str] = []
    for fname in sorted(os.listdir(dictionary_dir)):
        # Skip hidden/system files
        if fname.startswith(".") or fname.startswith("~$"):
            continue
        ext = os.path.splitext(fname)[1].lower()
        if ext in SUPPORTED_EXTENSIONS:
            found.append(os.path.join(dictionary_dir, fname))

    if not found:
        raise ValueError(
            f"No supported dictionary files found in: {dictionary_dir}\n"
            f"Supported formats: {', '.join(SUPPORTED_EXTENSIONS)}"
        )

    log.info(f"Discovered {len(found)} dictionary file(s) in '{dictionary_dir}':")
    for f in found:
        log.info(f"  • {os.path.basename(f)}")
    return found


def process_csv_file(csv_path: str, output_dir: str, preserve_na: bool = True) -> bool:
    """Parse a CSV dictionary file and save as JSONL with provenance metadata.

    Reads a single CSV file, treats the first row as column headers, injects
    provenance metadata (__sheet__, __table__, __source_file__), and writes
    a single JSONL output file.

    Args:
        csv_path: Absolute path to the input CSV file.
        output_dir: Directory where the JSONL output will be created.
        preserve_na: If True, only empty strings are treated as NA; if False,
            pandas default NA values apply.  Default is True.

    Returns:
        True if parsing succeeded, False on any error.

    Side Effects:
        - Creates ``output_dir`` if it does not exist.
        - Writes one JSONL file: ``{output_dir}/{stem}/{stem}_table.jsonl``
    """
    overall_start = time.time()
    stem = os.path.splitext(os.path.basename(csv_path))[0]
    log.info(f"Processing CSV: '{csv_path}'")
    log.info(f"Output → '{output_dir}'")

    try:
        os.makedirs(output_dir, exist_ok=True)
    except Exception as e:
        log.error(f"Cannot create output directory '{output_dir}': {e}")
        return False

    try:
        parse_opts: dict = {}
        if preserve_na:
            parse_opts["keep_default_na"] = False
            parse_opts["na_values"] = [""]

        df = pd.read_csv(csv_path, **parse_opts)
    except Exception as e:
        log.error(f"Error reading CSV file '{csv_path}': {e}")
        log.debug("Full error details:", exc_info=True)
        return False

    if df.empty:
        log.warning(f"CSV file '{csv_path}' is empty (no data rows).")
        return True  # Not an error; file was read but contained no data.

    # Deduplicate column names (handles unnamed columns)
    df.columns = _deduplicate_columns(df.columns)

    # Remove fully-empty rows
    df.dropna(how="all", inplace=True)
    if df.empty:
        log.warning(f"CSV file '{csv_path}' contained only empty rows after cleanup.")
        return True

    # Add provenance metadata
    sheet_label = stem  # CSV has no sheets; use filename stem
    table_label = f"{stem}_table"
    df[METADATA_SHEET_KEY] = sheet_label
    df[METADATA_TABLE_KEY] = table_label
    df[METADATA_SOURCE_FILE_KEY] = os.path.basename(csv_path)

    # Write output
    folder_name = "".join(c for c in stem if c.isalnum() or c in "._- ").strip()
    sheet_dir = os.path.join(output_dir, folder_name)
    try:
        os.makedirs(sheet_dir, exist_ok=True)
    except Exception as e:
        log.error(f"Cannot create directory '{sheet_dir}': {e}")
        return False

    output_path = os.path.join(sheet_dir, f"{table_label}.jsonl")
    if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
        log.warning(f"File exists. Skipping: {output_path}")
        return True

    try:
        df.to_json(output_path, orient="records", lines=True, force_ascii=False)
        log.info(f"Saved {len(df)} rows → '{output_path}'")
    except Exception as e:
        log.error(f"Failed to write CSV output to '{output_path}': {e}")
        return False

    elapsed = time.time() - overall_start
    vlog.timing("CSV processing time", elapsed)
    log.success(f"CSV processing complete for '{os.path.basename(csv_path)}'")
    return True


def load_study_dictionary(
    dictionary_dir: str | None = None,
    json_output_dir: str | None = None,
    preserve_na: bool = True,
    *,
    file_path: str | None = None,
) -> bool:
    """Load and process all study data dictionary files to JSONL format.

    This is the primary public API for dictionary extraction (Phase 2).  It
    discovers every supported file in the dictionary source directory, parses
    each one, and writes structured JSONL output into the study-scoped output
    location.

    The function fails clearly when:
    - the dictionary directory does not exist
    - the directory contains no supported dictionary files

    Args:
        dictionary_dir: Path to the dictionary source directory.
            Defaults to ``config.DATA_DICTIONARY_DIR``
            (``data/raw/{STUDY}/data_dictionary/``).
        json_output_dir: Output directory for JSONL files.
            Defaults to ``config.DICTIONARY_JSON_OUTPUT_DIR``
            (``output/{STUDY}/clean/jsonl/data_dictionary_mappings/``).
        preserve_na: Controls NA value handling.  Default is True.
        file_path: **Deprecated convenience parameter.**  If provided (and
            ``dictionary_dir`` is None), the parent directory of this file
            is used as ``dictionary_dir``.  Prefer passing ``dictionary_dir``
            explicitly.

    Returns:
        True if all files processed successfully, False if any errors occurred.

    Raises:
        FileNotFoundError: If the resolved dictionary directory does not exist.
        ValueError: If no supported dictionary files are found.

    Example:
        >>> from scripts.load_dictionary import load_study_dictionary
        >>> success = load_study_dictionary()
    """
    # Resolve dictionary source directory
    if dictionary_dir is None:
        if file_path is not None:
            # Legacy single-file path → derive directory
            dictionary_dir = os.path.dirname(file_path)
        else:
            dictionary_dir = config.DATA_DICTIONARY_DIR

    output_dir = json_output_dir or config.DICTIONARY_JSON_OUTPUT_DIR

    log.info(f"Dictionary source: '{dictionary_dir}'")
    log.info(f"Output target:     '{output_dir}'")

    # Phase 2.2 — discover files; raises on missing/empty
    files = discover_dictionary_files(dictionary_dir)

    all_ok = True
    for fpath in files:
        ext = os.path.splitext(fpath)[1].lower()
        if ext in (".xlsx", ".xls"):
            ok = process_excel_file(
                excel_path=fpath, output_dir=output_dir, preserve_na=preserve_na
            )
        elif ext == ".csv":
            ok = process_csv_file(csv_path=fpath, output_dir=output_dir, preserve_na=preserve_na)
        else:
            log.warning(f"Unsupported dictionary format (skipped): {fpath}")
            continue
        if not ok:
            all_ok = False

    if all_ok:
        log.success("All dictionary files processed successfully.")
    else:
        log.warning("Dictionary processing completed with some errors.")
    return all_ok


if __name__ == "__main__":
    # Initialize logger when running as standalone script
    log.setup_logger(
        name="load_dictionary", log_level=config.LOG_LEVEL if hasattr(config, "LOG_LEVEL") else 20
    )

    try:
        success = load_study_dictionary(preserve_na=True)
    except (FileNotFoundError, ValueError) as e:
        log.error(str(e))
        sys.exit(1)

    if success:
        log.success(f"Processing complete for data dictionaries from {config.DATA_DICTIONARY_DIR}")
    else:
        log.error(f"Processing failed for data dictionaries from {config.DATA_DICTIONARY_DIR}")
        sys.exit(1)
