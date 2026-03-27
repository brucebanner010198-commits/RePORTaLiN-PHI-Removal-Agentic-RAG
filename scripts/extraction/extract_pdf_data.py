#!/usr/bin/env python3
"""Extract annotated study PDFs into flat JSONL files for the clean Trio.

This is the canonical PDF extraction module for the single-study, local-first
RePORTaLiN pipeline. It reads annotated clinical research PDFs from
``data/raw/{STUDY_NAME}/annotated_pdfs/`` and writes one flat JSONL file per
PDF to ``output/{STUDY_NAME}/trio_bundle/pdf_extractions/``.

Each JSONL line represents one extracted PDF chunk enriched with form metadata,
page context, section information, and annotation spatial context produced by
``PDFChunker``. Variable-to-question association is NOT performed here — the
LLM layer is responsible for mapping annotations to their corresponding
questions using the spatial context provided.

Architecture:
    Annotated PDFs → PDFChunker → PDFChunk objects → JSONL serialization
         ↓               ↓              ↓                  ↓
    data/raw/{STUDY}/    Text extract   Form code,        output/{STUDY}/
    annotated_pdfs/      + structure    sections,         trio_bundle/
                         + annotations  metadata          pdf_extractions/
                         with context                     {stem}.jsonl

Output format:
    One JSONL file per PDF (flat — no subdirectories). Each line contains:
        {"source", "form_code", "form_title", "chunk_index", "page_number",
         "section_title", "text", "token_count", "chunk_strategy",
         "folder_path", "annotations", "metadata"}

Dependencies:
    - scripts.vector_db.pdf_chunking: PDFChunker, PDFChunk
    - scripts.utils.logging_system: centralized logging
    - config: ANNOTATED_PDFS_DIR, PDF_EXTRACTIONS_DIR, STUDY_NAME

Typical usage:
    >>> from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl
    >>> result = extract_pdfs_to_jsonl()
    >>> print(f"Extracted {result['total_chunks']} chunks from {result['files_created']} PDFs")

    $ python -m scripts.extraction.extract_pdf_data
"""

import json
import sys
import time
from pathlib import Path
from typing import Any

import config
from scripts.extraction.io import FILE_ENCODING, JSONL_EXT, atomic_write_jsonl
from scripts.utils import logging_system as log
from scripts.vector_db.pdf_chunking import PDFChunk, PDFChunker

vlog = log.get_verbose_logger()

# ============================================================================
# Constants
# ============================================================================

PDF_PATTERN: str = "*.pdf"
MODULE_LOGGER: str = "scripts.extraction.extract_pdf_data"

NAMED_TEMP_PREFIX: str = "reportalin_pdf_extract_"
"""Prefix for temporary files used during atomic JSONL writes."""

RESULT_FILES_FOUND: str = "files_found"
RESULT_FILES_CREATED: str = "files_created"
RESULT_FILES_SKIPPED: str = "files_skipped"
RESULT_TOTAL_CHUNKS: str = "total_chunks"
RESULT_ERRORS: str = "errors"
RESULT_PROCESSING_TIME: str = "processing_time"


__all__ = ["extract_pdfs_to_jsonl", "process_single_pdf", "serialize_chunks_to_jsonl"]


def _atomic_write_jsonl_records(output_file: Path, records: list[dict[str, Any]]) -> None:
    """Write JSONL records atomically via shared :mod:`scripts.extraction.io` helper."""
    atomic_write_jsonl(
        output_file,
        records,
        default=str,
        prefix=NAMED_TEMP_PREFIX,
    )


# ============================================================================
# Core Functions
# ============================================================================


def serialize_chunks_to_jsonl(
    chunks: list[PDFChunk], output_file: Path, source_filename: str
) -> int:
    """Serialize PDFChunk objects to flat JSONL with extraction metadata.

    Each chunk becomes one JSON line containing: source, form_code, form_title,
        chunk_index, page_number, section_title, text, token_count,
        annotations (with spatial context), and metadata.

    Args:
        chunks: List of PDFChunk objects from PDFChunker.
        output_file: Path to write JSONL output.
        source_filename: Original PDF filename for provenance.

    Returns:
        Number of records written.

    Raises:
        IOError: If file write fails.
    """
    records: list[dict[str, Any]] = []
    for chunk in chunks:
        record: dict[str, Any] = {
            "source": source_filename,
            "form_code": chunk.form_code or None,
            "form_title": chunk.form_title or None,
            "chunk_index": chunk.chunk_index,
            "page_number": chunk.page_number,
            "section_title": chunk.metadata.get("section_title", ""),
            "text": chunk.text,
            "token_count": chunk.token_count,
            "chunk_strategy": chunk.chunk_strategy,
            "folder_path": chunk.folder_path,
            "annotations": chunk.annotations,
            "metadata": {
                k: v
                for k, v in chunk.metadata.items()
                if k not in ("section_title",)  # Already top-level
            },
        }

        # Build per-chunk quality notes for downstream LLM consumption
        quality_notes: list[str] = []
        seen_vars: dict[str, int] = {}
        for ann in chunk.annotations:
            name = ann.get("normalized_name") or ann.get("variable_name", "")
            seen_vars[name] = seen_vars.get(name, 0) + 1
        for name, count in seen_vars.items():
            if count > 1:
                quality_notes.append(f"Duplicate variable: {name} ({count}x)")
        if quality_notes:
            record["quality_notes"] = quality_notes

        records.append(record)

    _atomic_write_jsonl_records(output_file, records)
    return len(records)


def check_jsonl_integrity(file_path: Path) -> bool:
    """Validate JSONL file: exists, non-empty, and first line is a JSON object."""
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


def process_single_pdf(
    pdf_path: Path,
    output_dir: Path,
    chunker: PDFChunker,
    base_path: Path | None = None,
) -> tuple[bool, int, str | None]:
    """Extract one PDF into a single flat JSONL file.

    Args:
        pdf_path: Path to the annotated PDF file.
        output_dir: Output directory (JSONL files written directly here).
        chunker: Pre-initialized PDFChunker instance.
        base_path: Base path for relative folder computation.

    Returns:
        Tuple of (success, chunk_count, error_message).
    """
    start = time.time()
    try:
        chunks = chunker.chunk_pdf(pdf_path, base_path=base_path)

        if not chunks:
            log.warning(f"No text extracted from {pdf_path.name}")
            vlog.detail(f"⊘ Skipping {pdf_path.name} (no extractable text)")
            return False, 0, None

        stem = pdf_path.stem
        output_file = output_dir / f"{stem}{JSONL_EXT}"
        chunk_count = serialize_chunks_to_jsonl(chunks, output_file, pdf_path.name)

        elapsed = time.time() - start
        vlog.detail(f"✓ {pdf_path.name}: {chunk_count} chunks ({elapsed:.1f}s)")
        log.debug(f"Extracted {pdf_path.name}: {chunk_count} chunks")

        return True, chunk_count, None

    except FileNotFoundError as e:
        error_msg = f"PDF not found: {pdf_path.name}: {e}"
        log.error(error_msg)
        return False, 0, error_msg
    except Exception as e:
        error_msg = f"Error extracting {pdf_path.name}: {e}"
        log.error(error_msg)
        vlog.detail(f"✗ {error_msg}")
        return False, 0, error_msg


def extract_pdfs_to_jsonl(
    pdf_dir: Path | None = None,
    output_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Extract all annotated PDFs into flat JSONL outputs.

    Main orchestration function for the canonical PDF extraction path. It
    discovers PDFs, initializes one PDFChunker instance, and writes one flat
    JSONL file per PDF. Existing valid outputs are skipped unless force=True.

    Source: ``data/raw/{STUDY_NAME}/annotated_pdfs/``
    Output: ``output/{STUDY_NAME}/trio_bundle/pdf_extractions/{stem}.jsonl``

    Args:
        pdf_dir: Directory containing annotated PDFs. Defaults to config.ANNOTATED_PDFS_DIR.
        output_dir: Output directory. Defaults to config.PDF_EXTRACTIONS_DIR
            (``output/{STUDY}/trio_bundle/pdf_extractions/``).
        force: If True, reprocess all files even if output exists.

    Returns:
        Dict with keys: files_found, files_created, files_skipped, total_chunks,
        errors, processing_time.
    """
    overall_start = time.time()

    # Resolve directories
    src_dir = Path(pdf_dir) if pdf_dir else Path(config.ANNOTATED_PDFS_DIR)
    dest_dir = Path(output_dir) if output_dir else Path(config.PDF_EXTRACTIONS_DIR)

    # Validate source
    if not src_dir.exists() or not src_dir.is_dir():
        error_msg = f"PDF directory not found: {src_dir}"
        log.error(error_msg)
        print(f"ERROR: {error_msg}")
        return {
            RESULT_FILES_FOUND: 0,
            RESULT_FILES_CREATED: 0,
            RESULT_FILES_SKIPPED: 0,
            RESULT_TOTAL_CHUNKS: 0,
            RESULT_ERRORS: [{"file": "", "error": error_msg}],
            RESULT_PROCESSING_TIME: 0,
        }

    # Discover PDFs (ignore hidden/system junk files)
    pdf_files = sorted(
        p
        for p in src_dir.glob(PDF_PATTERN)
        if not p.name.startswith(".") and not p.name.startswith("~")
    )
    if not pdf_files:
        log.warning(f"No PDF files found in {src_dir}")
        print(f"No PDF files found in {src_dir}")
        return {
            RESULT_FILES_FOUND: 0,
            RESULT_FILES_CREATED: 0,
            RESULT_FILES_SKIPPED: 0,
            RESULT_TOTAL_CHUNKS: 0,
            RESULT_ERRORS: [],
            RESULT_PROCESSING_TIME: 0,
        }

    print(f"Found {len(pdf_files)} annotated PDFs to extract...")
    log.info(f"Found {len(pdf_files)} PDFs in {src_dir}")
    vlog.detail(f"Source: {src_dir}, Output: {dest_dir}")

    # Ensure output dir (flat — no subdirectories)
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Initialize chunker once
    chunker = PDFChunker(verbose=True)

    total_chunks, files_created, files_skipped = 0, 0, 0
    errors: list[dict[str, str]] = []

    with vlog.file_processing("PDF extraction", total_records=len(pdf_files)):
        for idx, pdf_path in enumerate(pdf_files, 1):
            # Skip check — single flat JSONL per PDF
            flat_out = dest_dir / f"{pdf_path.stem}{JSONL_EXT}"

            if not force and flat_out.exists() and check_jsonl_integrity(flat_out):
                files_skipped += 1
                print(
                    f"  ⊙ [{idx}/{len(pdf_files)}] Skipping {pdf_path.name} (valid output exists)"
                )
                continue

            print(f"  → [{idx}/{len(pdf_files)}] Extracting {pdf_path.name}")

            success, count, error_msg = process_single_pdf(
                pdf_path,
                dest_dir,
                chunker,
                base_path=src_dir.parent,
            )

            if success:
                files_created += 1
                total_chunks += count
            elif error_msg:
                errors.append({"file": pdf_path.name, "error": error_msg})

    elapsed = time.time() - overall_start

    # Summary
    print("\nPDF Extraction complete:")
    print(f"  ✓ {total_chunks} total chunks extracted")
    print(f"  ✓ {files_created} JSONL files created (flat, one per PDF)")
    print(f"  ⊙ {files_skipped} files skipped (already exist)")
    print(f"  → Output (trio bundle): {dest_dir}")
    if errors:
        print(f"  ✗ {len(errors)} files had errors")

    log.info(
        f"[PDF EXTRACTION] study={config.STUDY_NAME} files={len(pdf_files)} created={files_created} "
        f"skipped={files_skipped} chunks={total_chunks} errors={len(errors)} elapsed={elapsed:.1f}s"
    )

    return {
        RESULT_FILES_FOUND: len(pdf_files),
        RESULT_FILES_CREATED: files_created,
        RESULT_FILES_SKIPPED: files_skipped,
        RESULT_TOTAL_CHUNKS: total_chunks,
        RESULT_ERRORS: errors,
        RESULT_PROCESSING_TIME: elapsed,
    }


if __name__ == "__main__":
    try:
        log.setup_logging(
            module_name=MODULE_LOGGER,
            log_level=config.LOG_LEVEL if hasattr(config, "LOG_LEVEL") else "INFO",
        )

        import argparse

        parser = argparse.ArgumentParser(
            description="Extract annotated study PDFs to flat JSONL files"
        )
        parser.add_argument(
            "--pdf-dir",
            type=Path,
            default=None,
            help=f"PDF source directory (default: {config.ANNOTATED_PDFS_DIR})",
        )
        parser.add_argument(
            "--output-dir", type=Path, default=None, help="Output directory for JSONL files"
        )
        parser.add_argument("--force", action="store_true", help="Force reprocessing of all files")
        args = parser.parse_args()

        result = extract_pdfs_to_jsonl(
            pdf_dir=args.pdf_dir,
            output_dir=args.output_dir,
            force=args.force,
        )

        if result[RESULT_ERRORS]:
            sys.exit(1)
        else:
            sys.exit(0)

    except KeyboardInterrupt:
        print("\n⚠ Extraction cancelled by user")
        sys.exit(130)
    except Exception as e:
        log.error(f"Fatal error: {e}")
        print(f"\n✗ Fatal error: {e}")
        sys.exit(1)
