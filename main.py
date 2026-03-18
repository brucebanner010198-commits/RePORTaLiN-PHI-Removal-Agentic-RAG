#!/usr/bin/env python3
"""Clinical data processing pipeline for RePORTaLiN (single-study mode).

This module provides the main entry point for the RePORTaLiN clinical study
data processing pipeline. It orchestrates a multi-step workflow that transforms
raw study data from one fixed study under ``data/raw/{STUDY_NAME}/`` into clean,
structured, de-identified JSONL records suitable for analysis and vector database
ingestion.

The system processes one study only. The user provides the LLM; the system
provides study-specific RAG, chunking, vector DB, retrieval, grounding, and
deterministic warnings.

The pipeline consists of the following stages:
    1. **Dictionary Loading (Step 0):** Parse and validate the data dictionary
       Excel file to understand field definitions, types, and constraints.
    2. **PDF Extraction (Step 1b):** Extract annotated PDFs to structured JSONL.
    3. **Data Extraction (Step 1):** Convert Excel datasets to JSONL format,
       applying validation rules and creating both original and cleaned outputs.
    4. **PHI Sanitization (Step 3):** Offline two-layer sanitization of raw
       dataset JSONL to produce clean-zone JSONL (no PHI). Uses field-name-aware
       detection (Layer 1) and regex/Presidio sweep (Layer 2). Mappings encrypted
       via AES-256-GCM keyvault.
    5. **Variable Registry & Schemas (Step 4):** Build variable registry and
       per-form schemas from clean Trio sources.
    6. **Chunking (Step 5):** Chunk clean JSONL for downstream indexing.
    7. **Index Build (Step 6):** Embed chunks with sentence-transformers and
       persist a FAISS ``IndexFlatIP`` index for retrieval.

Architecture:
    The pipeline follows a fail-fast philosophy. Each step is wrapped in error
    handling via `run_step()`, which logs progress and exits immediately on
    failure. Configuration is centralized in `config.py`, and all operations
    are logged to both console and `.logs/` directory.

Security:
    - PHI sanitization uses two-layer approach (field-name-aware + regex/Presidio)
    - Mapping artifacts encrypted with AES-256-GCM via keyvault
    - Zone guards enforce data/output separation at runtime
    - All encryption keys managed in ``output/{STUDY}/keyvault/`` (never in LLM path)

Usage:
    Run the complete pipeline:
        $ python main.py --pipeline

    Skip dictionary loading:
        $ python main.py --skip-dictionary

    Verbose logging:
        $ python main.py --pipeline --verbose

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
    scripts.extract_dataset: Canonical dataset extraction (secure temp dir)
    scripts.security.phi_sanitizer: Canonical PHI sanitization
"""

import argparse
import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import config
from scripts.extraction.extract_dataset import (
    extract_datasets_to_session_tmp,
    extract_excel_to_jsonl,
)
from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl
from scripts.extraction.load_dictionary import load_study_dictionary
from scripts.intake.trio_bundle import build_initial_trio_bundle
from scripts.security.phi_sanitizer import sanitize_raw_jsonl
from scripts.utils import logging_system as log
from scripts.variables.form_schema_builder import build_form_schemas
from scripts.variables.registry_builder import build_variable_registry
from scripts.vector_db.clean_chunker import chunk_trio, persist_chunks
from scripts.vector_db.embedder import build_and_persist_index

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
    to clean, structured, de-identified JSONL records.

    The function implements a sequential pipeline with optional step skipping:

    **Step 0 - Dictionary Loading:**
        Parses the data dictionary Excel file to extract field definitions,
        data types, validation rules, and metadata. Outputs structured JSON
        for downstream validation. (Skip with `--skip-dictionary`)

    **Step 1 - Data Extraction:**
        Converts Excel datasets to JSONL format, applying validation rules
        and creating both 'original/' (raw) and 'cleaned/' (validated) outputs.
        (Skip with `--skip-extraction`)

    **Step 3 - PHI Sanitization:**
        Two-layer offline sanitization of dataset JSONL. Field-name-aware
        detection (Layer 1) + regex/Presidio sweep (Layer 2). Encrypted
        mappings stored in keyvault (AES-256-GCM).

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
            --pipeline                  Run full pipeline: Extract → Sanitize → Registry → Index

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
            directories are missing (data/raw/<study>/datasets/, etc.)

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

    See Also:
        run_step: Wrapper for individual pipeline steps with error handling
        config.validate_config: Validates directory structure and settings
        scripts.load_dictionary.load_study_dictionary: Step 0 implementation
        scripts.extract_dataset.extract_datasets_to_session_tmp: Extraction implementation
        scripts.security.phi_sanitizer.sanitize_raw_jsonl: Step 3 implementation
    """
    parser = argparse.ArgumentParser(
        prog="RePORTaLiN",
        description="Clinical data processing pipeline with de-identification support.",
        epilog="""
Usage:
  %(prog)s                              # Run complete pipeline
  %(prog)s --skip-dictionary            # Skip dictionary, run extraction
  %(prog)s --pipeline                   # Full pipeline: Extract → Sanitize → Registry → Index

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
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose (DEBUG) logging with detailed context. "
        "Default: Simple mode (INFO level, minimal console output)",
    )

    # PHI sanitization + Variable registry + Indexing
    parser.add_argument(
        "--build-bundle",
        action="store_true",
        help="Build initial Trio bundle skeleton from dictionary + PDF outputs",
    )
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
        help="Chunk clean JSONL and build FAISS index for retrieval",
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
    # Dataset extraction to secure temporary processing environment
    parser.add_argument(
        "--extract-datasets",
        action="store_true",
        help="Extract raw datasets to OS-managed secure temp dir (not permanent output tree)",
    )
    # Enable shell completion if available
    if ARGCOMPLETE_AVAILABLE:
        argcomplete.autocomplete(parser)

    args = parser.parse_args()

    # --build-bundle: dictionary + PDF only, NO dataset extraction.
    # Automatically enables dictionary loading and PDF extraction, but
    # explicitly skips dataset extraction to avoid producing unsanitized artifacts.
    if args.build_bundle:
        args.skip_dictionary = False
        args.extract_pdfs = True
        args.skip_extraction = True  # NO dataset extraction in bundle-only mode

    # --pipeline expands to the full chain:
    #   Dict(0) → TempExtract → PDFs(1b) → Bundle → Sanitize → Registry → Index
    # Step 1 (extract_excel_to_jsonl) is SKIPPED — it writes PHI to the
    # permanent output tree.  Secure temp extraction replaces it.
    if args.pipeline:
        args.skip_dictionary = False
        args.skip_extraction = True  # Secure temp extraction replaces Step 1
        args.extract_pdfs = True
        args.extract_datasets = True
        args.build_bundle = True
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
        print(f"  data/raw/{config.STUDY_NAME}/datasets/")
        print(f"  data/raw/{config.STUDY_NAME}/annotated_pdfs/")
        print(f"  data/raw/{config.STUDY_NAME}/data_dictionary/")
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
                dictionary_dir=config.DATA_DICTIONARY_DIR,
                json_output_dir=config.DICTIONARY_JSON_OUTPUT_DIR,
            ),
        )
    else:
        log.info("--- Skipping Step 0: Data Dictionary Loading ---")

    if not args.skip_extraction:
        # DEPRECATED: Step 1 writes PHI to the permanent output tree.
        # Use --pipeline instead, which uses secure temp extraction.
        log.warning(
            "Step 1 (extract_excel_to_jsonl) writes PHI to the permanent output "
            "tree. Use --pipeline instead, which uses secure temp extraction."
        )
        run_step("Step 1: Extracting Raw Data to JSONL (DEPRECATED)", extract_excel_to_jsonl)
    else:
        log.info("--- Skipping Step 1: Data Extraction ---")

    # PDF extraction step (opt-in)
    if args.extract_pdfs:
        run_step("Step 1b: Extracting Annotated PDFs to JSONL", extract_pdfs_to_jsonl)

    # Extract raw datasets to secure OS-managed temporary directory.
    # Outputs go to a tempfile.TemporaryDirectory — NOT to the permanent output tree.
    # These are still sensitive and must go through PHI sanitization.
    # The temp dir is kept alive for the sanitizer to consume, then cleaned up.
    phase5_result = None
    if args.extract_datasets:
        phase5_result = run_step(
            "Dataset Extraction to Secure Temp",
            extract_datasets_to_session_tmp,
        )
        if phase5_result and phase5_result.get("output_dir"):
            log.info(f"Temp workspace: {phase5_result['output_dir']}")
            log.info("Temp dir will persist until sanitization consumes it or pipeline exits.")

    # Build initial Trio bundle skeleton (dictionary + PDF only, no dataset)
    if args.build_bundle:

        def run_bundle():
            dict_dir = Path(config.DICTIONARY_JSON_OUTPUT_DIR)
            pdf_dir = Path(config.PDF_EXTRACTIONS_DIR)
            out = Path(config.TRIO_BUNDLE_DIR)
            log.info(
                "Building initial Trio bundle: dict=%s, pdf=%s → %s",
                dict_dir,
                pdf_dir,
                out,
            )
            manifest_path = build_initial_trio_bundle(
                study_name=config.STUDY_NAME,
                dictionary_dir=dict_dir,
                pdf_dir=pdf_dir,
                output_dir=out,
            )
            log.info(f"Trio bundle manifest written to {manifest_path}")
            return manifest_path

        run_step("Step 2: Building Initial Trio Bundle Skeleton", run_bundle)

    # Offline PHI sanitization (raw → clean dataset JSONL)
    if args.sanitize:

        def run_sanitization():
            # When secure temp extraction ran, it extracted datasets into an
            # OS temp dir.  The sanitizer reads from that temp dir — NOT from
            # the permanent output tree — so that raw PHI never touches
            # output/{STUDY}/.
            if phase5_result and phase5_result.get("output_dir"):
                raw = Path(phase5_result["output_dir"])
                log.info("Sanitizer reading from secure temp workspace: %s", raw)
            else:
                # Fallback: legacy path for --sanitize without --extract-datasets
                raw = Path(config.DATASET_EXTRACTIONS_DIR)
                log.warning(
                    "No secure temp workspace available — falling back to %s",
                    raw,
                )
            clean_jsonl = Path(config.STUDY_CLEAN_JSONL_DIR)
            audit = Path(config.STUDY_CLEAN_AUDIT_DIR)
            vault = Path(config.STUDY_KEYVAULT_DIR)
            log.info(f"Sanitizing: {raw} → {clean_jsonl}")
            return sanitize_raw_jsonl(raw, clean_jsonl, audit, vault)

        run_step("Step 3: Offline PHI Sanitization", run_sanitization)

    # Variable registry from clean JSONL Trio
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

    # Per-form variable schemas (dictionary + PDF fusion)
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

    # Chunk the full Trio and persist to output/{STUDY}/chunks/
    if args.build_index:

        def run_indexing():
            dataset_cleaned = Path(config.STUDY_CLEAN_JSONL_DIR) / "datasets" / "cleaned"
            pdf_extractions = Path(config.PDF_EXTRACTIONS_DIR)
            data_dictionary = Path(config.DICTIONARY_JSON_OUTPUT_DIR)
            chunks_dir = Path(config.STUDY_CHUNKS_DIR)
            log.info(
                "Chunking Trio: datasets/cleaned=%s, pdf_extractions=%s, data_dictionary=%s",
                dataset_cleaned,
                pdf_extractions,
                data_dictionary,
            )
            chunks = chunk_trio(dataset_cleaned, pdf_extractions, data_dictionary)
            log.info(f"Produced {len(chunks)} chunks from full Trio")
            out_file = persist_chunks(chunks, chunks_dir)
            log.info(f"Chunks persisted to {out_file}")
            return chunks

        run_step("Step 5: Chunking Full Trio (Dataset + PDF + Dictionary)", run_indexing)

        # Step 6: Build FAISS index from chunks
        def run_faiss_index():
            chunks_file = Path(config.STUDY_CHUNKS_DIR) / "chunks.jsonl"
            index_dir = Path(config.STUDY_INDEX_DIR)
            model_name = config.EMBEDDING_MODEL
            batch_size = config.EMBEDDING_BATCH_SIZE
            log.info(
                "Building FAISS index: chunks=%s → index=%s (model=%s)",
                chunks_file,
                index_dir,
                model_name,
            )
            study_index = build_and_persist_index(
                chunks_file, index_dir, model_name, batch_size=batch_size
            )
            log.info(
                "FAISS index built: %d vectors, dim=%d",
                len(study_index),
                study_index.dimension,
            )
            return study_index

        run_step("Step 6: Building FAISS Index (Embeddings)", run_faiss_index)

    log.info("RePORTaLiN pipeline finished.")

    # Clean up secure temp workspace (if it was auto-created)
    if phase5_result and phase5_result.get("_tmpdir") is not None:
        phase5_result["_tmpdir"].cleanup()
        log.info("Secure temp workspace cleaned up.")


if __name__ == "__main__":
    main()
