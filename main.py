#!/usr/bin/env python3
"""Clinical data processing pipeline for RePORTaLiN.

This module provides the main entry point for the RePORTaLiN (Report India)
clinical study data processing pipeline. It orchestrates a multi-step workflow
that transforms raw Excel datasets into clean, structured, and optionally
de-identified JSONL records suitable for analysis and vector database ingestion.

The pipeline consists of the following stages:
    1. **Dictionary Loading (Step 0):** Parse and validate the data dictionary
       Excel file to understand field definitions, types, and constraints.
    2. **Data Extraction (Step 1):** Convert Excel datasets to JSONL format,
       applying validation rules and creating both original and cleaned outputs.
    3. **De-identification (Step 2):** Optional PHI/PII removal using country-
       specific regex patterns, encryption, and date-shifting techniques.
    4. **Vector DB Ingestion (Optional):** Embed PDF forms and JSONL records
       into a vector database for semantic search capabilities.

Architecture:
    The pipeline follows a fail-fast philosophy. Each step is wrapped in error
    handling via `run_step()`, which logs progress and exits immediately on
    failure. Configuration is centralized in `config.py`, and all operations
    are logged to both console and `.logs/` directory.

Security:
    - De-identification uses Fernet encryption (AES-128) for mapping storage
    - Date shifting applies consistent random offsets per patient
    - Country-specific patterns (Aadhaar, SSN, etc.) are validated via regex
    - All encryption keys are managed securely in `config.py`

Usage:
    Run the complete pipeline:
        $ python main.py

    Skip dictionary loading and enable de-identification:
        $ python main.py --skip-dictionary --enable-deidentification

    Process multiple countries with verbose logging:
        $ python main.py -c IN US BR --verbose

    Ingest PDFs to vector database (dry run):
        $ python main.py --ingest-pdfs --dry-run

Example:
    >>> # Basic pipeline execution (requires data setup)
    >>> # This is a conceptual example - actual execution requires data files
    >>> import sys
    >>> sys.argv = ['main.py', '--version']
    >>> # Would display: RePORTaLiN <version>

Notes:
    - Requires Python 3.13+ for compatibility with dependencies
    - All data paths are configured in `config.py`
    - Shell completion available if `argcomplete` is installed
    - See README.md and Sphinx docs for detailed setup instructions

See Also:
    config.py: Central configuration and path management
    scripts.load_dictionary: Data dictionary parsing logic
    scripts.extract_data: Excel to JSONL conversion
    scripts.deidentify: PHI/PII de-identification engine
"""

import argparse
import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import config
from scripts.deidentify import DeidentificationConfig, deidentify_dataset
from scripts.extract_data import extract_excel_to_jsonl
from scripts.extract_pdf_data import extract_pdfs_to_jsonl
from scripts.load_dictionary import load_study_dictionary

# Phase 3/4 pipeline modules
from scripts.security.phi_sanitizer import sanitize_raw_jsonl
from scripts.utils import logging_system as log
from scripts.variables.form_schema_builder import build_form_schemas
from scripts.variables.registry_builder import build_variable_registry

# Phase 5: FAISS indexing modules
from scripts.vector_db.clean_chunker import chunk_clean_jsonl
from scripts.vector_db.faiss_indexer import build_faiss_index

# Legacy vector DB ingestion (Qdrant/Chroma) — removed.
# These depend on deleted vector_store.py. Use --pipeline (FAISS) instead.
# Kept as lazy-import inside --ingest-pdfs/--ingest-records blocks for
# backward-compatible error messaging only.

try:
    import argcomplete

    ARGCOMPLETE_AVAILABLE = True
except ImportError:
    ARGCOMPLETE_AVAILABLE = False

from __version__ import __version__

__all__ = ["main", "run_step"]


def run_step(step_name: str, func: Callable[[], Any]) -> Any:
    """Execute a pipeline step with comprehensive error handling and logging.

    This function wraps individual pipeline steps to provide consistent error
    handling, logging, and exit behavior. It acts as the pipeline's safety net,
    ensuring that any failure in a step is caught, logged, and results in a
    clean exit with a non-zero status code.

    The function supports multiple failure modes:
    - Boolean `False` return values indicate step failure
    - Dict results with an 'errors' key indicate partial failure
    - Uncaught exceptions are logged with full stack traces

    All steps are logged with clear start/success/failure messages to both
    console and log files (see `config.LOG_NAME` for log file location).

    Args:
        step_name (str): Human-readable name of the pipeline step (e.g.,
            "Step 1: Extracting Raw Data to JSONL"). Used in log messages
            and error reporting.
        func (Callable[[], Any]): Zero-argument callable that executes the
            actual step logic. This should be a lambda or function reference
            that performs the work and returns a result or raises an exception.

    Returns:
        Any: The return value from `func()` if successful. Return type depends
            on the specific step being executed (e.g., dict with statistics,
            bool for success/failure, or None).

    Raises:
        SystemExit: Always raised on failure (exit code 1). This terminates
            the entire pipeline to prevent cascading errors from invalid data.
            Reasons for exit:
            - `func()` returns `False`
            - `func()` returns a dict with non-empty 'errors' list
            - `func()` raises any exception

    Example:
        >>> import logging
        >>> from scripts.utils import logging_system as log
        >>> log.setup_logger(name='test', log_level=logging.INFO, simple_mode=True)
        >>> # Successful step
        >>> def successful_task():
        ...     return {'processed': 100, 'errors': []}
        >>> result = run_step("Test Task", successful_task)
        >>> result['processed']
        100
        >>> # Failing step (returns False)
        >>> def failing_task():
        ...     return False
        >>> try:
        ...     run_step("Failing Task", failing_task)
        ... except SystemExit as e:
        ...     print(f"Exit code: {e.code}")
        Exit code: 1

    Notes:
        - This function uses `sys.exit(1)` rather than raising exceptions to
          ensure clean termination visible to shell scripts and CI/CD systems.
        - Stack traces are logged via `exc_info=True` for debugging.
        - Success messages use `log.success()` for visual distinction in logs.

    See Also:
        main: Orchestrates all pipeline steps using this wrapper
        config.LOG_NAME: Configures the log file name
    """
    try:
        log.info(f"--- {step_name} ---")
        result = func()

        # Check if result indicates failure
        if isinstance(result, bool) and not result:
            log.error(f"{step_name} failed.")
            sys.exit(1)
        elif isinstance(result, dict) and result.get("errors"):
            log.error(f"{step_name} completed with {len(result['errors'])} errors.")
            sys.exit(1)

        log.success(f"{step_name} completed successfully.")
        return result
    except Exception as e:
        log.error(f"Error in {step_name}: {e}", exc_info=True)
        sys.exit(1)


def main() -> None:
    """Orchestrate the complete clinical data processing pipeline.

    This is the main entry point for the RePORTaLiN pipeline. It parses command-
    line arguments, configures logging, validates the environment, and executes
    the multi-step workflow to process clinical study data from raw Excel files
    to clean, structured, and optionally de-identified JSONL records.

    The function implements a sequential pipeline with optional step skipping:

    **Step 0 - Dictionary Loading:**
        Parses the data dictionary Excel file to extract field definitions,
        data types, validation rules, and metadata. Outputs structured JSON
        for downstream validation. (Skip with `--skip-dictionary`)

    **Step 1 - Data Extraction:**
        Converts Excel datasets to JSONL format, applying validation rules
        and creating both 'original/' (raw) and 'cleaned/' (validated) outputs.
        (Skip with `--skip-extraction`)

    **Step 2 - De-identification (Optional):**
        Removes PHI/PII using country-specific regex patterns, applies date
        shifting, and encrypts mapping files. Enabled with
        `--enable-deidentification` flag. (Skip with `--skip-deidentification`)

    **Vector DB Ingestion (Optional):**
        Embeds PDF forms and/or JSONL records into a vector database for
        semantic search. Enabled with `--ingest-pdfs` or `--ingest-records`.

    Configuration and Validation:
        - All paths, study names, and settings are loaded from `config.py`
        - Configuration validation runs before any processing starts
        - Required directories are created automatically if missing
        - Logging is configured based on `--verbose` flag (default: simple mode)

    Command-Line Interface:
        The function accepts numerous CLI arguments for fine-grained control:

        **Workflow Control:**
            --skip-dictionary           Skip Step 0
            --skip-extraction           Skip Step 1
            --skip-deidentification     Skip Step 2
            --enable-deidentification   Enable PHI/PII de-identification

        **De-identification Options:**
            -c, --countries CODE [CODE ...]  Process specific countries (IN US BR)
                                             or ALL for all patterns
            --no-encryption             Disable mapping encryption (testing only)

        **Vector Database:**
            --ingest-pdfs               Embed PDF forms to vector DB
            --ingest-records            Embed JSONL records to vector DB
            --dry-run                   Test ingestion without writing

        **Logging:**
            -v, --verbose               Enable DEBUG logging with full output
            --version                   Show version and exit

    Returns:
        None: This function orchestrates the pipeline but does not return a
            value. It exits with code 0 on success or code 1 on failure.

    Raises:
        SystemExit: Always raised on failure (exit code 1). Reasons include:
            - Configuration validation failure (missing directories)
            - Any step failure (logged via `run_step()`)
            - Uncaught exceptions in argument parsing or setup
        FileNotFoundError: Caught and converted to SystemExit if required
            directories are missing (data/<study>/datasets/, etc.)

    Example:
        >>> # Simulate command-line execution (conceptual - requires data setup)
        >>> import sys
        >>> # Show version
        >>> sys.argv = ['main.py', '--version']
        >>> # Would display version and exit
        >>>
        >>> # Run with verbose logging (requires actual data files)
        >>> # sys.argv = ['main.py', '--verbose']
        >>> # main()  # Would execute full pipeline with DEBUG logging

    Notes:
        - Default logging: Simple mode (INFO level, minimal console output)
        - Verbose mode (`-v`): DEBUG level with full context and stack traces
        - All operations are logged to `.logs/<LOG_NAME>.log`
        - Shell completion available if `argcomplete` package is installed
        - De-identification is opt-in and disabled by default for safety

    See Also:
        run_step: Wrapper for individual pipeline steps with error handling
        config.validate_config: Validates directory structure and settings
        scripts.load_dictionary.load_study_dictionary: Step 0 implementation
        scripts.extract_data.extract_excel_to_jsonl: Step 1 implementation
        scripts.deidentify.deidentify_dataset: Step 2 implementation
    """
    parser = argparse.ArgumentParser(
        prog="RePORTaLiN",
        description="Clinical data processing pipeline with de-identification support.",
        epilog="""
Usage:
  %(prog)s                              # Run complete pipeline
  %(prog)s --skip-dictionary            # Skip dictionary, run extraction
  %(prog)s --enable-deidentification    # Run pipeline with de-identification
  %(prog)s -c IN US --verbose           # Multi-country with debug logging

For detailed documentation, see the Sphinx docs or README.md
        """,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="Show program version and exit",
    )
    parser.add_argument(
        "--skip-dictionary", action="store_true", help="Skip data dictionary loading (Step 0)"
    )
    parser.add_argument(
        "--skip-extraction", action="store_true", help="Skip data extraction (Step 1)"
    )
    parser.add_argument(
        "--skip-deidentification",
        action="store_true",
        help="Skip de-identification of extracted data (Step 2)",
    )
    parser.add_argument(
        "--enable-deidentification",
        action="store_true",
        help="Enable PHI/PII de-identification with encryption",
    )
    parser.add_argument(
        "--no-encryption",
        action="store_true",
        help="Disable encryption for mappings (testing only)",
    )
    parser.add_argument(
        "-c",
        "--countries",
        nargs="+",
        metavar="CODE",
        help="Country codes (IN US ID BR etc.) or ALL. Default: IN",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose (DEBUG) logging with detailed context. "
        "Default: Simple mode (INFO level, minimal console output)",
    )

    # Phase 3/4/5: PHI sanitization + Variable registry + Indexing
    parser.add_argument(
        "--sanitize",
        action="store_true",
        help="Run offline PHI sanitization (raw → clean dataset JSONL)",
    )
    parser.add_argument(
        "--build-registry",
        action="store_true",
        help="Build variable registry from clean JSONL Trio sources",
    )
    parser.add_argument(
        "--build-schemas",
        action="store_true",
        help="Build per-form variable schemas (dictionary + PDF fusion)",
    )
    parser.add_argument(
        "--build-index",
        action="store_true",
        help="Chunk clean JSONL and build FAISS index in data/index/",
    )
    parser.add_argument(
        "--pipeline",
        action="store_true",
        help="Run full §2.2 pipeline: Extract → PDFs → Sanitize → Registry → Index",
    )

    # Vector database arguments
    parser.add_argument(
        "--extract-pdfs", action="store_true", help="Extract annotated PDFs to JSONL format"
    )
    parser.add_argument(
        "--ingest-pdfs", action="store_true", help="Ingest all PDF forms to vector database"
    )
    parser.add_argument(
        "--ingest-records", action="store_true", help="Ingest all JSONL records to vector database"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Test ingestion without writing to database (use with --ingest-pdfs)",
    )

    # Enable shell completion if available
    if ARGCOMPLETE_AVAILABLE:
        argcomplete.autocomplete(parser)

    args = parser.parse_args()

    # --pipeline expands to the full §2.2 chain:
    #   Extract(0+1) → PDFs(1b) → Sanitize(3) → Registry(4) → Index(5)
    if args.pipeline:
        args.skip_dictionary = False
        args.skip_extraction = False
        args.extract_pdfs = True
        args.sanitize = True
        args.build_registry = True
        args.build_schemas = True
        args.build_index = True

    # Set log level and mode: Default = simple mode (INFO, minimal console)
    # Only --verbose flag enables DEBUG mode with full console output
    if args.verbose:
        log_level = logging.DEBUG
        simple_mode = False
        verbose = True
    else:
        # DEFAULT: Simple mode (INFO level, minimal console output)
        log_level = logging.INFO
        simple_mode = True
        verbose = False

    log.setup_logger(
        name=config.LOG_NAME, log_level=log_level, simple_mode=simple_mode, verbose=verbose
    )
    log.info("Starting RePORTaLiN pipeline...")

    # Validate configuration (raises exceptions on errors)
    try:
        config.validate_config()
        log.info("Configuration validated successfully")
    except FileNotFoundError as e:
        log.error(f"Configuration validation failed: {e}")
        print(f"\n❌ Configuration Error: {e}")
        print("\nPlease ensure your data directory structure is correct:")
        print(f"  data/{config.STUDY_NAME}/datasets/")
        print(f"  data/{config.STUDY_NAME}/annotated_pdfs/")
        print(f"  data/{config.STUDY_NAME}/data_dictionary/")
        sys.exit(1)

    # Ensure required directories exist
    config.ensure_directories()

    # Display startup banner
    print("\n" + "=" * 70)
    print("RePORTaLiN - Report India Clinical Study Data Pipeline")
    print("=" * 70 + "\n")

    if not args.skip_dictionary:
        run_step(
            "Step 0: Loading Data Dictionary",
            lambda: load_study_dictionary(
                file_path=config.DICTIONARY_EXCEL_FILE,
                json_output_dir=config.DICTIONARY_JSON_OUTPUT_DIR,
            ),
        )
    else:
        log.info("--- Skipping Step 0: Data Dictionary Loading ---")

    if not args.skip_extraction:
        run_step("Step 1: Extracting Raw Data to JSONL", extract_excel_to_jsonl)
    else:
        log.info("--- Skipping Step 1: Data Extraction ---")

    # PDF extraction step (opt-in)
    if args.extract_pdfs:
        run_step("Step 1b: Extracting Annotated PDFs to JSONL", extract_pdfs_to_jsonl)

    # De-identification step (opt-in for now)
    if args.enable_deidentification and not args.skip_deidentification:

        def run_deidentification():
            # Input directory contains original/ and cleaned/ subdirectories
            clean_dataset_dir = Path(config.DATASET_EXTRACTIONS_DIR)
            # Process the parent directory to include both original/ and cleaned/
            input_dir = clean_dataset_dir

            # Output to dedicated deidentified directory within output
            output_dir = Path(config.OUTPUT_DIR) / "deidentified" / config.STUDY_NAME

            log.info(f"De-identifying dataset: {input_dir} -> {output_dir}")
            log.info("Processing both 'original/' and 'cleaned/' subdirectories...")

            # Parse countries argument
            countries = None
            if args.countries:
                if "ALL" in [c.upper() for c in args.countries]:
                    countries = ["ALL"]
                else:
                    countries = [c.upper() for c in args.countries]

            # Configure de-identification
            deid_config = DeidentificationConfig(
                enable_encryption=not args.no_encryption,
                enable_date_shifting=True,
                enable_validation=True,
                log_level=config.LOG_LEVEL,
                countries=countries,
                enable_country_patterns=True,
            )

            # Log configuration
            country_display = countries or ["IN (default)"]
            log.info(f"Countries: {', '.join(country_display)}")

            # Run de-identification (will process subdirectories recursively)
            stats = deidentify_dataset(
                input_dir=input_dir,
                output_dir=output_dir,
                config=deid_config,
                process_subdirs=True,  # Enable recursive processing
            )

            # Build consolidated completion message
            completion_msg = (
                f"De-identification complete:\n"
                f"  Texts processed: {stats.get('texts_processed', 0)}\n"
                f"  Total detections: {stats.get('total_detections', 0)}\n"
                f"  Countries: {', '.join(stats.get('countries', ['N/A']))}\n"
                f"  Unique mappings: {stats.get('total_mappings', 0)}\n"
                f"  Output structure:\n"
                f"    - {output_dir}/original/  (de-identified original files)\n"
                f"    - {output_dir}/cleaned/   (de-identified cleaned files)"
            )
            log.info(completion_msg)

            return stats

        run_step("Step 2: De-identifying PHI/PII", run_deidentification)
    elif args.skip_deidentification:
        log.info("--- Skipping Step 2: De-identification ---")
    else:
        log.info("--- De-identification disabled (use --enable-deidentification to enable) ---")

    # Phase 3: Offline PHI sanitization (raw → clean dataset JSONL)
    if args.sanitize:

        def run_sanitization():
            raw = Path(config.OUTPUT_DIR) / config.STUDY_NAME
            clean_jsonl = Path(config.STUDY_CLEAN_JSONL_DIR)
            audit = Path(config.STUDY_CLEAN_AUDIT_DIR)
            vault = Path(config.STUDY_KEYVAULT_DIR)
            log.info(f"Sanitizing: {raw} → {clean_jsonl}")
            return sanitize_raw_jsonl(raw, clean_jsonl, audit, vault)

        run_step("Step 3: Offline PHI Sanitization", run_sanitization)

    # Phase 4: Variable registry from clean JSONL Trio
    if args.build_registry:

        def run_registry():
            clean_base = Path(config.STUDY_CLEAN_JSONL_DIR)
            dict_dir = Path(config.DICTIONARY_JSON_OUTPUT_DIR)
            pdf_dir = Path(config.PDF_EXTRACTIONS_DIR)
            out = Path(config.STUDY_CLEAN_VARIABLES_DIR)
            log.info(f"Building variable registry → {out}")
            reg = build_variable_registry(dict_dir, clean_base, pdf_dir, out)
            log.info(f"Registry: {len(reg)} variables written")
            return reg

        run_step("Step 4: Building Variable Registry", run_registry)

    # Phase 4b: Per-form variable schemas (dictionary + PDF fusion)
    if args.build_schemas:

        def run_schemas():
            dict_dir = Path(config.DICTIONARY_JSON_OUTPUT_DIR)
            pdf_dir = Path(config.PDF_EXTRACTIONS_DIR)
            out = Path(config.STUDY_FORM_SCHEMAS_DIR)
            log.info(f"Building per-form schemas → {out}")
            created = build_form_schemas(dict_dir, pdf_dir, out)
            log.info(f"Schemas: {len(created)} form schemas written")
            return created

        run_step("Step 4b: Building Per-Form Variable Schemas", run_schemas)

    # Phase 5: Chunk clean JSONL → FAISS index
    if args.build_index:

        def run_indexing():
            clean_jsonl = Path(config.STUDY_CLEAN_JSONL_DIR)
            idx_dir = Path(config.STUDY_INDEX_DIR)
            log.info(f"Chunking: {clean_jsonl}")
            chunks = chunk_clean_jsonl(clean_jsonl)
            log.info(f"Produced {len(chunks)} chunks → indexing into {idx_dir}")
            result = build_faiss_index(chunks, idx_dir)
            log.info(f"Index: {result.num_chunks} vectors, dim={result.embedding_dim}")
            return result

        run_step("Step 5: Building FAISS Index", run_indexing)

    # Legacy vector DB ingestion (Qdrant/Chroma) — DEPRECATED
    # These depend on deleted vector_store.py. Use --pipeline (FAISS) instead.
    if args.ingest_pdfs or args.ingest_records:
        log.error(
            "--ingest-pdfs / --ingest-records are deprecated (legacy Qdrant/Chroma path). "
            "Use --pipeline or --build-index for FAISS-based indexing."
        )
        sys.exit(1)

    log.info("RePORTaLiN pipeline finished.")


if __name__ == "__main__":
    main()
