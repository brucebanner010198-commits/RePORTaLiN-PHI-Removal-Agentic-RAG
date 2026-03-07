#!/usr/bin/env python3
"""Annotated PDF to JSONL extraction with structure detection and metadata enrichment.

Extracts text from annotated clinical research form PDFs and converts them to
well-formatted JSONL files. Each PDF produces one JSONL file containing structured
records with form metadata, section boundaries, page text, and document properties.

This module bridges the gap between raw annotated PDFs and the JSONL format used
by the downstream vector database ingestion pipeline. Unlike `ingest_pdfs.py`
(which chunks PDFs for embedding), this module produces human-readable, queryable
JSONL records preserving the full document structure.

Architecture:
    Annotated PDFs → PDFChunker → PDFChunk objects → JSONL serialization
         ↓               ↓              ↓                  ↓
    data/Indo-VAP/   Text extract   Form code,        output/{STUDY}/
    annotated_pdfs/  + structure    sections,         pdf_extractions/
                     detection      metadata            ├── original/
                                                        └── by_section/

Output Formats:
    **original/** — One JSONL file per PDF. Each line = one chunk with full metadata:
        {"source", "form_code", "form_title", "chunk_index", "page_number",
         "section_title", "text", "token_count", "metadata"}

    **by_section/** — One JSONL file per PDF. Each line = one detected section,
        preserving document hierarchy for structured queries.

Dependencies:
    - scripts.vector_db.pdf_chunking: PDFChunker, PDFChunk (text extraction engine)
    - scripts.utils.logging_system: Centralized verbose logging
    - config: ANNOTATED_PDFS_DIR, PDF_EXTRACTIONS_DIR, STUDY_NAME

Typical Usage:
    >>> from scripts.extract_pdf_data import extract_pdfs_to_jsonl
    >>> result = extract_pdfs_to_jsonl()
    >>> print(f"Extracted {result['total_chunks']} chunks from {result['files_created']} PDFs")

    $ python -m scripts.extract_pdf_data
"""

import json
import sys
import time
from pathlib import Path
from typing import Any

import config
from scripts.utils import logging_system as log
from scripts.vector_db.pdf_chunking import PDFChunk, PDFChunker

vlog = log.get_verbose_logger()

# ============================================================================
# Constants
# ============================================================================

JSONL_EXT: str = ".jsonl"
FILE_ENCODING: str = "utf-8"
ORIGINAL_DIR: str = "original"
BY_SECTION_DIR: str = "by_section"
PDF_PATTERN: str = "*.pdf"
MODULE_LOGGER: str = "extract_pdf_data"

RESULT_FILES_FOUND: str = "files_found"
RESULT_FILES_CREATED: str = "files_created"
RESULT_FILES_SKIPPED: str = "files_skipped"
RESULT_TOTAL_CHUNKS: str = "total_chunks"
RESULT_ERRORS: str = "errors"
RESULT_PROCESSING_TIME: str = "processing_time"

__all__ = ["extract_pdfs_to_jsonl", "process_single_pdf", "serialize_chunks_to_jsonl"]


# ============================================================================
# Core Functions
# ============================================================================


def serialize_chunks_to_jsonl(
    chunks: list[PDFChunk], output_file: Path, source_filename: str
) -> int:
    """Serialize PDFChunk objects to JSONL format with full metadata.

    Each chunk becomes one JSON line containing: source, form_code, form_title,
    chunk_index, page_number, section_title, text, token_count, and metadata.

    Args:
        chunks: List of PDFChunk objects from PDFChunker.
        output_file: Path to write JSONL output.
        source_filename: Original PDF filename for provenance.

    Returns:
        Number of records written.

    Raises:
        IOError: If file write fails.
    """
    output_file.parent.mkdir(parents=True, exist_ok=True)

    records_written = 0
    with open(output_file, "w", encoding=FILE_ENCODING) as f:
        for chunk in chunks:
            record: dict[str, Any] = {
                "source": source_filename,
                "form_code": chunk.form_code,
                "form_title": chunk.form_title,
                "chunk_index": chunk.chunk_index,
                "page_number": chunk.page_number,
                "section_title": chunk.metadata.get("section_title", ""),
                "text": chunk.text,
                "token_count": chunk.token_count,
                "chunk_strategy": chunk.chunk_strategy,
                "folder_path": chunk.folder_path,
                "metadata": {
                    k: v
                    for k, v in chunk.metadata.items()
                    if k != "section_title"  # Already top-level
                },
            }
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            records_written += 1

    return records_written


def serialize_sections_to_jsonl(
    chunks: list[PDFChunk], output_file: Path, source_filename: str
) -> int:
    """Aggregate chunks by section and serialize one record per section.

    Groups chunks sharing the same section_title, concatenating text. Produces
    a cleaner per-section view of the document for structured queries.

    Args:
        chunks: List of PDFChunk objects from PDFChunker.
        output_file: Path to write JSONL output.
        source_filename: Original PDF filename for provenance.

    Returns:
        Number of section records written.
    """
    output_file.parent.mkdir(parents=True, exist_ok=True)

    # Group chunks by section
    sections: dict[str, dict[str, Any]] = {}
    for chunk in chunks:
        section_key = chunk.metadata.get("section_title", "") or f"page_{chunk.page_number}"
        if section_key not in sections:
            sections[section_key] = {
                "source": source_filename,
                "form_code": chunk.form_code,
                "form_title": chunk.form_title,
                "section_title": section_key,
                "page_numbers": [],
                "text_parts": [],
                "total_tokens": 0,
            }
        sec = sections[section_key]
        sec["text_parts"].append(chunk.text)
        sec["total_tokens"] += chunk.token_count
        if chunk.page_number not in sec["page_numbers"]:
            sec["page_numbers"].append(chunk.page_number)

    records_written = 0
    with open(output_file, "w", encoding=FILE_ENCODING) as f:
        for sec in sections.values():
            record = {
                "source": sec["source"],
                "form_code": sec["form_code"],
                "form_title": sec["form_title"],
                "section_title": sec["section_title"],
                "page_numbers": sorted(sec["page_numbers"]),
                "text": "\n".join(sec["text_parts"]),
                "total_tokens": sec["total_tokens"],
                "sections_count": 1,
            }
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            records_written += 1

    return records_written


def check_jsonl_integrity(file_path: Path) -> bool:
    """Validate JSONL file: exists, non-empty, first line is valid JSON dict."""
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
    """Extract one PDF to JSONL (both original chunks and by-section views).

    Args:
        pdf_path: Path to the annotated PDF file.
        output_dir: Base output directory (original/ and by_section/ created inside).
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

        # Write original (per-chunk) JSONL
        original_file = output_dir / ORIGINAL_DIR / f"{stem}{JSONL_EXT}"
        chunk_count = serialize_chunks_to_jsonl(chunks, original_file, pdf_path.name)

        # Write by-section JSONL
        section_file = output_dir / BY_SECTION_DIR / f"{stem}{JSONL_EXT}"
        section_count = serialize_sections_to_jsonl(chunks, section_file, pdf_path.name)

        elapsed = time.time() - start
        vlog.detail(
            f"✓ {pdf_path.name}: {chunk_count} chunks, {section_count} sections ({elapsed:.1f}s)"
        )
        log.debug(f"Extracted {pdf_path.name}: {chunk_count} chunks, {section_count} sections")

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
    """Extract all annotated PDFs to JSONL format with structure detection.

    Main orchestration function. Discovers PDFs, initializes PDFChunker, processes
    each file producing original/ and by_section/ JSONL outputs. Skips files with
    valid existing output unless force=True.

    Args:
        pdf_dir: Directory containing annotated PDFs. Defaults to config.ANNOTATED_PDFS_DIR.
        output_dir: Base output directory. Defaults to config.PDF_EXTRACTIONS_DIR.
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
            RESULT_ERRORS: [error_msg],
            RESULT_PROCESSING_TIME: 0,
        }

    # Discover PDFs
    pdf_files = sorted(src_dir.glob(PDF_PATTERN))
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

    # Ensure output dirs
    (dest_dir / ORIGINAL_DIR).mkdir(parents=True, exist_ok=True)
    (dest_dir / BY_SECTION_DIR).mkdir(parents=True, exist_ok=True)

    # Initialize chunker once
    chunker = PDFChunker(verbose=True)

    total_chunks, files_created, files_skipped = 0, 0, 0
    errors: list[str] = []

    with vlog.file_processing("PDF extraction", total_records=len(pdf_files)):
        for idx, pdf_path in enumerate(pdf_files, 1):
            # Skip check
            original_out = dest_dir / ORIGINAL_DIR / f"{pdf_path.stem}{JSONL_EXT}"
            section_out = dest_dir / BY_SECTION_DIR / f"{pdf_path.stem}{JSONL_EXT}"

            if (
                not force
                and original_out.exists()
                and section_out.exists()
                and check_jsonl_integrity(original_out)
                and check_jsonl_integrity(section_out)
            ):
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
                errors.append(error_msg)

    elapsed = time.time() - overall_start

    # Summary
    print("\nPDF Extraction complete:")
    print(f"  ✓ {total_chunks} total chunks extracted")
    print(f"  ✓ {files_created} JSONL files created (original + by_section)")
    print(f"  ⊙ {files_skipped} files skipped (already exist)")
    print(f"  → Output: {dest_dir}")
    if errors:
        print(f"  ✗ {len(errors)} files had errors")

    log.info(
        f"PDF extraction: {total_chunks} chunks, {files_created} files, {files_skipped} skipped, {elapsed:.1f}s"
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

        parser = argparse.ArgumentParser(description="Extract annotated PDFs to JSONL")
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
