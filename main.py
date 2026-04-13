#!/usr/bin/env python3
"""Clinical data processing pipeline for RePORTaLiN (single-study mode).

This module provides the main entry point for the RePORTaLiN clinical study
data processing pipeline. It orchestrates a multi-step workflow that transforms
raw study data from one fixed study under ``data/raw/{STUDY_NAME}/`` into clean,
structured, de-identified JSONL records suitable for analysis.

The system processes one study only. The user provides the LLM; the system
provides study-specific RAG, agentic tools, grounding, and deterministic
warnings.

The pipeline consists of the following stages:
    1. **Dictionary Loading (Step 0):** Parse and validate the data dictionary
       Excel file to understand field definitions, types, and constraints.
    2. **Dataset Processing (Step 1+3):** Extract and sanitize tabular study
       datasets via ``process_datasets()`` — extracts to secure temp workspace,
       applies two-layer PHI sanitization (field-name + regex/Presidio), promotes
       clean JSONL to trio_bundle/datasets/, and removes temp workspace.
    3. **Dataset Cleanup (Step 1.7):** Remove known junk files and merge
       structural duplicates in trio_bundle/datasets/ so only clean, unique
       datasets enter the trio bundle.
    4. **PDF Preparation (Step 1.5):** Copy pre-extracted PDF JSON files from
       ``--pdf-source`` or run automatic extraction from annotated PDFs.
       If neither is available, the PDF leg is skipped with a warning.
    5. **Trio Bundle (Step 2):** Build the Trio bundle manifest from
       dictionary + PDF (optional) + cleaned dataset outputs.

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
    - Requires Python 3.11+ for compatibility with dependencies
    - All data paths are configured in `config.py`
    - Shell completion available if `argcomplete` is installed
    - See README.md and Sphinx docs for detailed setup instructions

See Also:
    config.py: Central configuration and path management
    scripts.extraction.load_dictionary: Data dictionary parsing logic
    scripts.extraction.dataset_pipeline.process_datasets: Unified dataset pipeline
"""

import argparse
import logging
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import config
from __version__ import __version__
from scripts.extraction.dataset_cleanup import clean_trio_datasets
from scripts.extraction.dataset_pipeline import process_datasets
from scripts.extraction.load_dictionary import load_study_dictionary
from scripts.intake.trio_bundle import build_initial_trio_bundle
from scripts.utils import logging_system as log
from scripts.utils.step_cache import hash_directory, is_step_fresh, save_step_manifest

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
        result: Any = func()

        # Check if result indicates failure
        if isinstance(result, bool) and not result:
            log.error(f"{step_name} failed.")
            sys.exit(1)
        elif isinstance(result, dict):
            result_dict = cast(dict[str, Any], result)
            if result_dict.get("errors"):
                log.error(f"{step_name} completed with {len(result_dict['errors'])} errors.")
                sys.exit(1)

        log.success(f"{step_name} completed successfully.")
        return cast(Any, result)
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

    **Step 1+3 - Dataset Processing:**
        Unified extract → sanitize → cleanup via ``process_datasets()``.
        Extracts raw datasets to secure temp workspace, applies two-layer
        PHI sanitization, promotes clean JSONL to trio_bundle/datasets/,
        and removes temp workspace. (Enable with `--process-datasets`)

    Configuration and Validation:
        - All paths, study names, and settings are loaded from `config.py`
        - Configuration validation runs before any processing starts
        - Required directories are created automatically if missing
        - Logging is configured based on `--verbose` flag (default: simple mode)

    Command-Line Interface:
        The function accepts numerous CLI arguments for fine-grained control:

        **Workflow Control:**
            --skip-dictionary           Skip Step 0
            --process-datasets          Extract, sanitize, and promote datasets (Step 1+3)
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
        scripts.extraction.load_dictionary.load_study_dictionary: Step 0 implementation
        scripts.extraction.dataset_pipeline.process_datasets: Unified dataset pipeline
    """
    parser = argparse.ArgumentParser(
        prog="RePORTaLiN",
        description="Clinical data processing pipeline with de-identification support.",
        epilog="""
Usage:
  %(prog)s                              # Run complete pipeline
  %(prog)s --skip-dictionary            # Skip dictionary, run extraction
  %(prog)s --pipeline                   # Full pipeline: Extract → Sanitize → Bundle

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
        "--skip-datasets",
        action="store_true",
        help="Skip dataset processing (extract + sanitize + cleanup)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose (DEBUG) logging with detailed context. "
        "Default: Simple mode (INFO level, minimal console output)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force re-run all steps even if outputs exist and inputs are unchanged. "
        "Bypasses the incremental cache.",
    )
    parser.add_argument(
        "--build-variables",
        action="store_true",
        help="Build unified variables.json from dictionary + PDF extractions in the trio bundle",
    )
    parser.add_argument(
        "--chat",
        action="store_true",
        help="Start the interactive RAG chat REPL",
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Launch the Streamlit web UI for the RAG assistant",
    )

    # Dataset processing + Bundle
    parser.add_argument(
        "--build-bundle",
        action="store_true",
        help="Build initial Trio bundle skeleton from dictionary + PDF outputs",
    )
    parser.add_argument(
        "--process-datasets",
        action="store_true",
        help="Extract raw datasets, sanitize PHI, and promote to trio_bundle/datasets/ (unified pipeline)",
    )
    parser.add_argument(
        "--pipeline",
        action="store_true",
        help="Run full pipeline: Extract → Sanitize → Bundle",
    )
    parser.add_argument(
        "--pdf-source",
        type=str,
        default=None,
        metavar="PATH",
        help="Directory of pre-extracted PDF JSON files to copy into the trio bundle. "
        "When omitted, automatic PDF extraction is attempted.",
    )

    args = parser.parse_args()

    if getattr(args, "web", False):
        import subprocess

        log.setup_logger(
            name=config.LOG_NAME,
            log_level=logging.DEBUG if args.verbose else logging.INFO,
            simple_mode=not args.verbose,
            verbose=args.verbose,
        )
        log.info("Launching Streamlit web UI…")
        subprocess.run(
            [sys.executable, "-m", "streamlit", "run", "scripts/rag/web_ui.py"],
            check=True,
        )
        return

    if getattr(args, "chat", False):
        from scripts.rag.cli import run_repl

        log.setup_logger(
            name=config.LOG_NAME,
            log_level=logging.DEBUG if args.verbose else logging.INFO,
            simple_mode=not args.verbose,
            verbose=args.verbose,
        )
        run_repl()
        return

    if getattr(args, "build_variables", False):
        from scripts.extraction.build_variables_reference import build_variables_reference

        log.setup_logger(
            name=config.LOG_NAME,
            log_level=logging.DEBUG if args.verbose else logging.INFO,
            simple_mode=not args.verbose,
            verbose=args.verbose,
        )
        config.ensure_directories()
        run_step(
            "Build Variables Reference",
            lambda: build_variables_reference(
                trio_bundle_dir=config.TRIO_BUNDLE_DIR,
                audit_dir=config.STUDY_AUDIT_DIR,
                output_path=config.VARIABLES_JSON_PATH,
            ),
        )
        return

    # --build-bundle: dictionary + bundle only, NO dataset processing.
    if args.build_bundle:
        args.skip_dictionary = False

    # --pipeline expands to the full chain:
    #   Dict(0) → ProcessDatasets(1+3) → Bundle → Registry
    if args.pipeline:
        args.skip_dictionary = False
        args.process_datasets = True
        args.build_bundle = True

    # Set log level and mode: Default = simple mode (level from config, minimal console)
    # Only --verbose flag enables DEBUG mode with full console output
    if args.verbose:
        log_level = logging.DEBUG
        simple_mode = False
        verbose = True
    else:
        # DEFAULT: Simple mode (level from config.yaml / env, minimal console output)
        log_level = getattr(logging, config.LOG_LEVEL.upper(), logging.INFO)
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
        print(f"  data/raw/{config.STUDY_NAME}/data_dictionary/")
        print(f"  data/raw/{config.STUDY_NAME}/annotated_pdfs/  (optional)")
        sys.exit(1)

    # Ensure required directories exist
    config.ensure_directories()

    # Display startup banner
    print("\n" + "=" * 70)
    print("RePORTaLiN - Report India Clinical Study Data Pipeline")
    print("=" * 70 + "\n")

    force = args.force

    # ── Step 0: Dictionary Loading ──
    if not args.skip_dictionary:
        dict_input_dir = Path(config.DATA_DICTIONARY_DIR)
        dict_output_dir = Path(config.DICTIONARY_JSON_OUTPUT_DIR)
        input_hashes = hash_directory(
            dict_input_dir, extensions=frozenset({".xlsx", ".xls", ".csv"})
        )

        if not force and is_step_fresh(
            "dictionary",
            dict_output_dir,
            input_hashes,
            required_outputs=[],  # any .jsonl in the dir is sufficient
        ):
            log.info("⏭  Step 0: Dictionary — skipped (inputs unchanged)")
            print("  ⏭  Step 0: Dictionary — skipped (inputs unchanged)")
        else:
            run_step(
                "Step 0: Loading Data Dictionary",
                lambda: load_study_dictionary(
                    dictionary_dir=str(config.DATA_DICTIONARY_DIR),
                    json_output_dir=str(config.DICTIONARY_JSON_OUTPUT_DIR),
                ),
            )
            save_step_manifest("dictionary", dict_output_dir, input_hashes)
    else:
        log.info("--- Skipping Step 0: Data Dictionary Loading ---")

    # ── Step 1+3: Dataset Processing (extract → sanitize → cleanup) ──
    if args.process_datasets and not args.skip_datasets:
        raw_datasets_dir = Path(config.DATASETS_DIR)
        datasets_input_hashes = hash_directory(
            raw_datasets_dir, extensions=frozenset({".xlsx", ".xls", ".csv"})
        )
        sanitized_dir = Path(config.TRIO_DATASETS_DIR)

        if not force and is_step_fresh(
            "dataset_processing",
            sanitized_dir,
            datasets_input_hashes,
        ):
            log.info("⏭  Step 1+3: Dataset Processing — skipped (inputs unchanged)")
            print("  ⏭  Step 1+3: Dataset Processing — skipped (inputs unchanged)")
        else:
            run_step(
                "Step 1+3: Extract → Sanitize → Promote Datasets",
                process_datasets,
            )
            save_step_manifest("dataset_processing", sanitized_dir, datasets_input_hashes)

    # ── Step 1.7: Dataset Cleanup (remove junk, merge duplicates) ──
    # Only clean datasets remain under trio_bundle/datasets/ before the
    # manifest is built.  Always runs after promotion; skipped only when
    # Step 1+3 was skipped AND the directory hasn't changed.
    if args.process_datasets and not args.skip_datasets:
        cleanup_dir = Path(config.TRIO_DATASETS_DIR)
        if cleanup_dir.is_dir() and any(cleanup_dir.glob("*.jsonl")):

            def run_cleanup() -> None:
                report = clean_trio_datasets(cleanup_dir)
                if report.total_actions:
                    log.info(
                        "Dataset cleanup: removed %d junk, merged %d duplicates",
                        len(report.junk_removed),
                        len(report.duplicates_merged),
                    )
                else:
                    log.info("Dataset cleanup: no actions needed")

            run_step("Step 1.7: Dataset Cleanup", run_cleanup)

    # ── Step 1.5: PDF Preparation ──
    # Three branches:
    #   a) --pdf-source <path> → copy pre-extracted JSON files into pdf_extractions/
    #   b) no --pdf-source     → run extract_pdfs_to_jsonl() automatically
    #   c) neither produces files → warn and continue without PDF leg
    pdf_extractions_dir = Path(config.PDF_EXTRACTIONS_DIR)

    if args.build_bundle or args.pipeline:
        pdf_source: str | None = args.pdf_source

        if pdf_source is not None:
            # Branch (a): Copy pre-extracted PDF JSON files
            from scripts.security.secure_env import assert_not_raw, assert_output_zone

            source_path = Path(pdf_source)
            if not source_path.is_dir():
                log.error("--pdf-source directory not found: %s", source_path)
                print(f"\n❌ --pdf-source directory not found: {source_path}")
                sys.exit(1)

            # Zone guard: source must NOT be raw data
            try:
                assert_not_raw(source_path)
            except Exception as exc:
                log.error("--pdf-source rejected by zone guard: %s", exc)
                print(f"\n❌ --pdf-source is in the raw data zone: {source_path}")
                print("   Pre-extracted PDF files should be in an output/ or external directory.")
                sys.exit(1)

            assert_output_zone(pdf_extractions_dir)

            # Discover *_variables.json files
            json_files = sorted(
                p
                for p in source_path.glob("*_variables.json")
                if p.is_file() and not p.name.startswith(".") and not p.name.startswith("~")
            )
            if not json_files:
                log.error(
                    "--pdf-source directory contains no *_variables.json files: %s",
                    source_path,
                )
                print(f"\n❌ No *_variables.json files found in: {source_path}")
                sys.exit(1)

            pdf_extractions_dir.mkdir(parents=True, exist_ok=True)
            copied = 0
            for src_file in json_files:
                dest_file = pdf_extractions_dir / src_file.name
                # Atomic copy: copy to temp, then rename
                tmp_dest = dest_file.with_suffix(".tmp")
                try:
                    shutil.copy2(str(src_file), str(tmp_dest))
                    tmp_dest.replace(dest_file)
                    copied += 1
                except OSError as exc:
                    log.error("Failed to copy %s: %s", src_file.name, exc)
                    if tmp_dest.exists():
                        tmp_dest.unlink()
                    raise

            log.info(
                "Copied %d pre-extracted PDF JSON files from %s → %s",
                copied,
                source_path,
                pdf_extractions_dir,
            )
            print(f"  ✓ Copied {copied} PDF extraction files from {source_path}")
        else:
            # Branch (b): Automatic PDF extraction
            annotated_pdfs_dir = Path(config.ANNOTATED_PDFS_DIR)
            if annotated_pdfs_dir.is_dir() and list(annotated_pdfs_dir.glob("*.pdf")):
                try:
                    from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

                    log.info("Running automatic PDF extraction from %s", annotated_pdfs_dir)
                    pdf_result = extract_pdfs_to_jsonl(
                        pdf_dir=annotated_pdfs_dir,
                        output_dir=pdf_extractions_dir,
                    )
                    files_created = pdf_result.get("files_created", 0)
                    pdf_errors = pdf_result.get("errors", [])
                    if files_created > 0:
                        log.info("PDF extraction produced %d files", files_created)
                        print(f"  ✓ PDF extraction: {files_created} files created")
                    elif pdf_errors:
                        log.warning(
                            "PDF extraction failed with %d errors — study forms will not be included. "
                            "You can provide pre-extracted files with --pdf-source <path>",
                            len(pdf_errors),
                        )
                        print(
                            f"  ⚠ PDF extraction failed ({len(pdf_errors)} errors) "
                            f"— study forms will not be included"
                        )
                    else:
                        log.warning(
                            "PDF extraction produced no files — study forms will not be included"
                        )
                        print("  ⚠ PDF extraction produced no files — study forms not included")
                except Exception as exc:
                    log.warning(
                        "PDF extraction failed: %s — study forms will not be included. "
                        "You can provide pre-extracted files with --pdf-source <path>",
                        exc,
                    )
                    print(
                        f"  ⚠ PDF extraction failed: {exc}\n"
                        f"    Tip: provide pre-extracted files with --pdf-source <path>"
                    )
            else:
                # Branch (c): No source PDFs available
                log.warning(
                    "No annotated PDFs found in %s — study forms will not be included in bundle",
                    annotated_pdfs_dir,
                )
                print("  ⚠ No annotated PDFs found — study forms will not be included in bundle")

    # ── Step 2: Trio Bundle (dictionary + PDF (optional) + cleaned datasets) ──
    if args.build_bundle:

        def run_bundle():
            dict_dir = Path(config.DICTIONARY_JSON_OUTPUT_DIR)
            pdf_dir = Path(config.PDF_EXTRACTIONS_DIR)
            ds_dir = Path(config.TRIO_DATASETS_DIR)
            out = Path(config.TRIO_BUNDLE_DIR)
            log.info(
                "Building Trio bundle: dict=%s, pdf=%s, datasets=%s → %s",
                dict_dir,
                pdf_dir,
                ds_dir,
                out,
            )
            manifest_path, _manifest = build_initial_trio_bundle(
                study_name=config.STUDY_NAME,
                dictionary_dir=dict_dir,
                pdf_dir=pdf_dir,
                output_dir=out,
                dataset_dir=ds_dir,
                pdf_required=False,
            )
            log.info(
                "Trio bundle manifest written to %s (dict=%d, pdf=%d, dataset=%d records)",
                manifest_path,
                _manifest.dictionary_record_count,
                _manifest.pdf_record_count,
                _manifest.dataset_record_count,
            )
            return manifest_path

        bundle_input_hashes = {
            **{
                f"dict/{k}": v
                for k, v in hash_directory(Path(config.DICTIONARY_JSON_OUTPUT_DIR)).items()
            },
            **{f"pdf/{k}": v for k, v in hash_directory(Path(config.PDF_EXTRACTIONS_DIR)).items()},
            **{f"ds/{k}": v for k, v in hash_directory(Path(config.TRIO_DATASETS_DIR)).items()},
        }
        bundle_output_dir = Path(config.TRIO_BUNDLE_DIR)

        if not force and is_step_fresh(
            "trio_bundle",
            bundle_output_dir,
            bundle_input_hashes,
            required_outputs=["manifest.jsonl"],
        ):
            log.info("⏭  Step 2: Trio Bundle — skipped (inputs unchanged)")
            print("  ⏭  Step 2: Trio Bundle — skipped (inputs unchanged)")
        else:
            run_step("Step 2: Building Trio Bundle", run_bundle)
            save_step_manifest("trio_bundle", bundle_output_dir, bundle_input_hashes)

    log.info("RePORTaLiN pipeline finished.")

    # ── Final summary: show all useful output locations ──
    print("\n" + "=" * 70)
    print("  Pipeline Complete — Output Locations")
    print("=" * 70)
    trio = Path(config.TRIO_BUNDLE_DIR)
    print(f"\n  Trio Bundle Root:    {trio}")
    print(f"    Datasets (JSONL):  {config.TRIO_DATASETS_DIR}")
    print(f"    Data Dictionary:   {config.DICTIONARY_JSON_OUTPUT_DIR}")
    print(f"    PDF Extractions:   {config.PDF_EXTRACTIONS_DIR}")
    print(f"    Audit Reports:     {config.STUDY_AUDIT_DIR}")
    print(f"    Keyvault:          {config.STUDY_KEYVAULT_DIR}")
    print("\n" + "=" * 70 + "\n")


if __name__ == "__main__":
    main()
