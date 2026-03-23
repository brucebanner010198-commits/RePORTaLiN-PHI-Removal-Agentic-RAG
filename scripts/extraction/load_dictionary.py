"""Extract study data dictionaries into structured JSONL mappings.

This is the canonical dictionary extraction module for the single-study,
local-first RePORTaLiN pipeline. It reads dictionary and mapping files from
``data/raw/{STUDY_NAME}/data_dictionary/`` and writes structured JSONL outputs
under ``output/{STUDY_NAME}/trio_bundle/data_dictionary_mappings/``.

The module supports ``.xlsx``, ``.xls``, and ``.csv`` inputs, detects multiple
logical tables inside Excel sheets, enriches records with provenance metadata,
and exports deterministic JSONL files for downstream registry, schema, and
retrieval preparation.

Phase 2 contract
~~~~~~~~~~~~~~~~
* **Source**: ``data/raw/{STUDY_NAME}/data_dictionary/``
* **Supported formats**: ``.xlsx``, ``.xls``, ``.csv``
* **Output**: ``output/{STUDY_NAME}/trio_bundle/data_dictionary_mappings/``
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
    - Automatic detection of non-tabular content (legends, footnotes,
      annotations) which is saved as plain ``.txt`` reference files
      in an ``extras/`` subdirectory instead of forced into JSONL
    - Everything in ``extras/`` (both non-tabular and "ignore below"
      content) is written as ``.txt`` files
    - Metadata injection (__sheet__, __table__, __source_file__) for data lineage
    - Clear failure on missing/empty dictionary source
    - Robust error handling with detailed logging
    - Progress tracking with tqdm and verbose logging
    - Atomic JSONL writes using temporary sibling files and replace-on-success

Table Detection Algorithm:
    Tables are detected by finding contiguous non-empty regions:
    1. Identify horizontal strips (separated by fully empty rows)
    2. Within each strip, find vertical segments (separated by fully empty columns)
    3. Extract each segment as a separate table with its own header row
    4. Filter empty tables and apply header deduplication

Typical Usage:
    # Using defaults from config
    >>> from scripts.extraction.load_dictionary import load_study_dictionary
    >>> success = load_study_dictionary()

    # Custom dictionary directory + output
    >>> success = load_study_dictionary(
    ...     dictionary_dir='data/raw/MyStudy/data_dictionary',
    ...     json_output_dir='output/MyStudy/trio_bundle/data_dictionary_mappings'
    ... )

    # Process with pandas NA handling
    >>> success = load_study_dictionary(preserve_na=False)

Dependencies:
    - pandas: Excel/CSV parsing and DataFrame operations
    - tqdm: Progress visualization
    - scripts.utils.logging_system: centralized logging
    - config: default paths and settings

Notes:
    - The "ignore below" marker allows separating supplementary tables
    - Tables after the marker are saved as .txt to an "extras" subdirectory
    - Non-tabular content is detected by examining candidate header cells:
      real column names are short labels (e.g. "Site", "Data Bank ID")
      while legends/footnotes produce sentence-like headers. If more than
      half the header cells exceed MAX_COLUMN_NAME_WORDS (5) words the
      region is saved as .txt in "extras" instead of JSONL
    - Each proper table gets metadata fields for traceability
    - File overwrites are prevented; existing files are skipped
    - All errors are logged but processing continues for other tables
    - JSONL writes are committed atomically to reduce the risk of partial files after failures
"""

__all__ = [
    "load_study_dictionary",
    "discover_dictionary_files",
    "process_excel_file",
    "process_csv_file",
    "MAX_COLUMN_NAME_WORDS",
]

import os
import sys
import tempfile
import time
from pathlib import Path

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

ATOMIC_WRITE_SUFFIX = ".tmp"
NAMED_TEMP_PREFIX = "reportalin_dict_"

# Header-quality heuristic: a column name with more words than this is
# treated as sentence-like content rather than a real column label.
MAX_COLUMN_NAME_WORDS = 5

# Supported dictionary file extensions (deterministic ordering)
SUPPORTED_EXTENSIONS: tuple[str, ...] = (".xlsx", ".xls", ".csv")


def _atomic_write_dataframe_jsonl(df: pd.DataFrame, output_path: str) -> None:
    """Write a DataFrame to JSONL atomically using a named temporary sibling file."""
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output_file.parent,
            prefix=NAMED_TEMP_PREFIX,
            suffix=ATOMIC_WRITE_SUFFIX,
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            df.to_json(fh, orient="records", lines=True, force_ascii=False)
        tmp_path.replace(output_file)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _atomic_write_text(content: str, output_path: str) -> None:
    """Write plain text to a file atomically using a named temporary sibling file."""
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output_file.parent,
            prefix=NAMED_TEMP_PREFIX,
            suffix=ATOMIC_WRITE_SUFFIX,
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            fh.write(content)
        tmp_path.replace(output_file)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _dataframe_to_plain_text(
    df: pd.DataFrame,
    sheet_name: str,
    table_name: str,
    source_file: str = "",
) -> str:
    """Convert a non-tabular DataFrame into a readable plain-text representation.

    Renders cells row-by-row as indented key-value pairs (when the first row
    looks like a header) or as plain lines. Appends provenance metadata at the
    bottom so lineage is preserved even in the text format.

    Args:
        df: The raw DataFrame (first row is still raw data, not promoted to
            column headers).
        sheet_name: Original Excel sheet name.
        table_name: Computed table identifier.
        source_file: Original filename for provenance.

    Returns:
        Human-readable text string.
    """
    lines: list[str] = []
    lines.append(f"--- Reference: {table_name} ---")
    lines.append(f"Sheet: {sheet_name}")
    if source_file:
        lines.append(f"Source file: {source_file}")
    lines.append("")

    for row_idx in range(len(df)):
        row_vals = [str(v) if pd.notna(v) else "" for v in df.iloc[row_idx]]
        # Skip fully empty rows
        if all(v == "" for v in row_vals):
            continue
        # Join non-empty cells with tab separator for readability
        line = "\t".join(v for v in row_vals)
        lines.append(line)

    lines.append("")
    return "\n".join(lines)


def _is_proper_table(table_df: pd.DataFrame) -> bool:
    """Determine whether a detected region looks like a proper structured table.

    The key insight is that real column names are short labels — one word
    (``Site``, ``Country``, ``N``) or a few words that form a single concept
    (``Data Bank ID``, ``Mapped data sent to site for review``). In contrast,
    non-tabular content like legends or footnotes produce "headers" that are
    full sentences (``Mapped -- table is ready to go``,
    ``*South Africa - Includes 610 <18 age cases``).

    The heuristic examines the **candidate header row** (first row of the
    detected region, before it is promoted to column names). If the majority
    of non-empty header cells exceed ``MAX_COLUMN_NAME_WORDS`` words, the
    region is classified as non-tabular content.

    Args:
        table_df: Raw DataFrame from ``_split_sheet_into_tables`` (first row is
            the candidate header, not yet promoted to column names).

    Returns:
        True if the region qualifies as a structured table, False otherwise.
    """
    if table_df.empty:
        return False

    # Extract candidate header cells (first row)
    header_cells = [str(v).strip() for v in table_df.iloc[0] if pd.notna(v) and str(v).strip()]

    if not header_cells:
        log.debug("No non-empty header cells found → not a proper table")
        return False

    # Count how many header cells look like sentences (too many words)
    sentence_like = 0
    for cell in header_cells:
        word_count = len(cell.split())
        if word_count > MAX_COLUMN_NAME_WORDS:
            sentence_like += 1

    # If more than half the headers are sentence-like, it's not a real table
    ratio = sentence_like / len(header_cells)
    if ratio > 0.5:
        log.debug(
            f"{sentence_like}/{len(header_cells)} header cells exceed "
            f"{MAX_COLUMN_NAME_WORDS} words (ratio={ratio:.2f}) → not a proper table"
        )
        return False

    log.debug(
        f"Header quality OK: {sentence_like}/{len(header_cells)} sentence-like "
        f"(ratio={ratio:.2f}, threshold >0.5) → proper table"
    )
    return True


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
        return []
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
    """Process detected tables, apply filters, add metadata, and save.

    Routing logic:
    - **Proper table, before "ignore below"** → ``.jsonl`` in sheet directory.
    - **Proper table, after "ignore below"** → ``.jsonl`` in ``extras/``
      (structure preserved).
    - **Non-tabular content** (sentence-like headers) → ``.txt`` in ``extras/``
      regardless of ignore-below state.
    """
    folder_name = "".join(c for c in sheet_name if c.isalnum() or c in "._- ").strip()
    sheet_dir = os.path.join(output_dir, folder_name)

    try:
        os.makedirs(sheet_dir, exist_ok=True)
        log.debug(f"Created/verified sheet directory: '{sheet_dir}'")
    except (OSError, PermissionError) as e:
        log.error(f"Cannot create directory '{sheet_dir}': {e}")
        return
    except Exception as e:
        log.error(f"Unexpected error creating directory '{sheet_dir}': {e}")
        return

    log.debug(f"Processing {len(all_tables)} tables from sheet '{sheet_name}'")
    ignore_mode = False

    for i, table_df in enumerate(all_tables):
        table_start = time.time()

        table_df.reset_index(drop=True, inplace=True)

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

        # After dropping the marker column the table may be empty (the
        # marker was the only content).  Skip it — no file to write.
        table_df.dropna(how="all", axis=1, inplace=True)
        table_df.dropna(how="all", inplace=True)
        if table_df.empty:
            log.debug(
                f"Table {i + 1} from sheet '{sheet_name}' is empty after marker removal. Skipping."
            )
            continue

        # ── Decide: proper table (→ JSONL) vs. non-tabular content (→ .txt extras) ──
        # ignore_mode controls WHERE output goes (extras/ or main dir), but
        # _is_proper_table controls the FORMAT (.jsonl vs .txt).  A proper
        # table after the "ignore below" marker still keeps its structure as
        # .jsonl inside extras/.
        is_tabular = _is_proper_table(table_df)
        route_to_extras = ignore_mode or not is_tabular

        table_suffix = f"_table_{i + 1}" if len(all_tables) > 1 else "_table"

        if not is_tabular:
            # ── Save as plain-text reference in extras/ ──
            extras_dir = os.path.join(sheet_dir, EXTRA_TABLES_DIR)
            try:
                os.makedirs(extras_dir, exist_ok=True)
                log.debug(f"Created/verified extras directory: '{extras_dir}'")
            except (OSError, PermissionError) as e:
                log.error(f"Cannot create extras directory '{extras_dir}': {e}")
                continue
            except Exception as e:
                log.error(f"Unexpected error creating extras directory '{extras_dir}': {e}")
                continue

            table_name = f"{EXTRA_TABLES_DIR}{table_suffix}"
            metadata_name = f"{folder_name}_{EXTRA_TABLES_DIR}{table_suffix}"
            output_path = os.path.join(extras_dir, f"{table_name}.txt")

            if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
                log.warning(f"File exists. Skipping: {output_path}")
                vlog.detail(f"File exists. Skipping: {output_path}")
                continue

            reason = "ignore-below marker" if ignore_mode else "non-tabular content"
            log.info(
                f"Table {i + 1} from sheet '{sheet_name}' detected as {reason} → saving as .txt reference"
            )

            with vlog.step(f"Table {i + 1} ({table_name}) [txt reference]"):
                vlog.metric("Rows", len(table_df))
                vlog.metric("Columns", table_df.shape[1])

                try:
                    text_content = _dataframe_to_plain_text(
                        table_df,
                        sheet_name=sheet_name,
                        table_name=metadata_name,
                        source_file=source_file,
                    )
                    _atomic_write_text(text_content, output_path)
                    log.info(f"Saved reference text → '{output_path}'")
                    vlog.detail(f"Saved to: {output_path}")
                except (OSError, PermissionError) as e:
                    log.error(f"Failed to write reference text to '{output_path}': {e}")
                    vlog.detail(f"ERROR: Write failed - {e}")
                    continue
                except Exception as e:
                    log.error(
                        f"Unexpected error saving reference '{table_name}': {type(e).__name__}: {e}"
                    )
                    vlog.detail(f"ERROR: {type(e).__name__}: {e}")
                    continue

                table_elapsed = time.time() - table_start
                vlog.timing("Table processing time", table_elapsed)
            continue

        # ── Save as structured JSONL ──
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

        # Proper tables after "ignore below" go to extras/ as .jsonl;
        # normal tables go to the sheet directory as .jsonl.
        if route_to_extras:
            extras_dir = os.path.join(sheet_dir, EXTRA_TABLES_DIR)
            try:
                os.makedirs(extras_dir, exist_ok=True)
                log.debug(f"Created/verified extras directory: '{extras_dir}'")
            except (OSError, PermissionError) as e:
                log.error(f"Cannot create extras directory '{extras_dir}': {e}")
                continue
            except Exception as e:
                log.error(f"Unexpected error creating extras directory '{extras_dir}': {e}")
                continue

            table_name = f"{EXTRA_TABLES_DIR}{table_suffix}"
            metadata_name = f"{folder_name}_{EXTRA_TABLES_DIR}{table_suffix}"
            output_path = os.path.join(extras_dir, f"{table_name}.jsonl")
        else:
            table_name = metadata_name = f"{folder_name}{table_suffix}"
            output_path = os.path.join(sheet_dir, f"{table_name}.jsonl")

        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            log.warning(f"File exists. Skipping: {output_path}")
            vlog.detail(f"File exists. Skipping: {output_path}")
            continue

        with vlog.step(f"Table {i + 1} ({table_name})"):
            vlog.metric("Rows", len(table_df))
            vlog.metric("Columns", len(table_df.columns))

            try:
                table_df[METADATA_SHEET_KEY] = sheet_name
                table_df[METADATA_TABLE_KEY] = metadata_name
                if source_file:
                    table_df[METADATA_SOURCE_FILE_KEY] = source_file
                _atomic_write_dataframe_jsonl(table_df, output_path)
                log.info(f"Saved {len(table_df)} rows → '{output_path}'")
                vlog.detail(f"Saved to: {output_path}")
            except (OSError, PermissionError) as e:
                log.error(f"Failed to write table to '{output_path}': {e}")
                vlog.detail(f"ERROR: Write failed - {e}")
                continue
            except Exception as e:
                log.error(f"Unexpected error saving table '{table_name}': {type(e).__name__}: {e}")
                vlog.detail(f"ERROR: {type(e).__name__}: {e}")
                continue

            table_elapsed = time.time() - table_start
            vlog.timing("Table processing time", table_elapsed)


def process_excel_file(excel_path: str, output_dir: str, preserve_na: bool = True) -> bool:
    """Extract all tables from an Excel file and save as JSONL files."""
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

            with vlog.file_processing(
                os.path.basename(excel_path), total_records=len(xls.sheet_names)
            ):
                vlog.metric("Total sheets", len(xls.sheet_names))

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
    """Discover all supported dictionary files in the given directory."""
    if not os.path.isdir(dictionary_dir):
        raise FileNotFoundError(
            f"Data dictionary directory not found: {dictionary_dir}\n"
            f"Expected: data/raw/{{STUDY_NAME}}/data_dictionary/"
        )

    found: list[str] = []
    for fname in sorted(os.listdir(dictionary_dir)):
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
    """Parse a CSV dictionary file and save as JSONL with provenance metadata."""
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
        return True

    df.columns = _deduplicate_columns(df.columns)

    df.dropna(how="all", inplace=True)
    if df.empty:
        log.warning(f"CSV file '{csv_path}' contained only empty rows after cleanup.")
        return True

    sheet_label = stem
    table_label = f"{stem}_table"
    df[METADATA_SHEET_KEY] = sheet_label
    df[METADATA_TABLE_KEY] = table_label
    df[METADATA_SOURCE_FILE_KEY] = os.path.basename(csv_path)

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
        _atomic_write_dataframe_jsonl(df, output_path)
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
    """Load and process all study data dictionary files to JSONL format."""
    if dictionary_dir is None:
        if file_path is not None:
            dictionary_dir = os.path.dirname(file_path)
        else:
            dictionary_dir = config.DATA_DICTIONARY_DIR

    output_dir = json_output_dir or config.DICTIONARY_JSON_OUTPUT_DIR

    log.info(f"Dictionary source: '{dictionary_dir}'")
    log.info(f"Output target:     '{output_dir}'")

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
    log.setup_logger(
        name="scripts.extraction.load_dictionary",
        log_level=config.LOG_LEVEL if hasattr(config, "LOG_LEVEL") else 20,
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
