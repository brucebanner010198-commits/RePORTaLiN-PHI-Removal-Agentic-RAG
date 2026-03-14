"""Chunk the clean Trio (sanitized datasets, PDF extractions, data dictionary)
into stable, provenance-tagged text chunks for downstream indexing/retrieval.

Phase 9 (Indexing pipeline):
  * Accept multiple source directories — one per Trio leg:
      - ``output/{study}/clean/jsonl/datasets/cleaned/`` (sanitized dataset)
      - ``output/{study}/pdf_extractions/`` (PDF extraction JSONL)
      - ``output/{study}/clean/jsonl/data_dictionary_mappings/`` (parsed data dictionary JSONL)
  * All source directories must be under ``output/`` (not raw, not keyvault).
  * Hard-fail on any data/raw/** input path.
  * Produce deterministic chunk_id via SHA-256(source_file:record_idx:chunk_seq).
  * Each chunk carries provenance: source_file, record_index, source_type, chunk_seq.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from scripts.security.zone_guard import assert_not_raw, assert_output_zone
from scripts.utils import logging_system as log

__all__ = ["Chunk", "chunk_clean_jsonl", "chunk_trio", "persist_chunks"]

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Chunk:
    """Immutable text chunk with provenance metadata."""

    chunk_id: str
    text: str
    source_file: str
    record_index: int
    source_type: str
    chunk_seq: int
    doc_id: str = ""
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _stable_id(source_file: str, record_idx: int, chunk_seq: int) -> str:
    """Deterministic chunk_id = sha256(source:idx:seq)[:16]."""
    payload = f"{source_file}:{record_idx}:{chunk_seq}"
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def _record_to_text(record: dict) -> str:
    """Flatten a JSONL record into a single plain-text string.

    Skips internal metadata keys and empty values.
    """
    parts: list[str] = []
    skip_keys = {"_id", "record_id", "chunk_id", "metadata"}
    for key, val in record.items():
        if key in skip_keys or val is None or val == "":
            continue
        if isinstance(val, dict):
            # Flatten nested dict
            inner = "; ".join(f"{k}: {v}" for k, v in val.items() if v not in (None, ""))
            if inner:
                parts.append(f"{key}: {inner}")
        elif isinstance(val, list):
            joined = ", ".join(str(v) for v in val if v not in (None, ""))
            if joined:
                parts.append(f"{key}: {joined}")
        else:
            parts.append(f"{key}: {val}")
    return ". ".join(parts) + "." if parts else ""


def _split_text(text: str, max_tokens: int) -> list[str]:
    """Sentence-boundary split that respects *max_tokens* (whitespace tokens).

    Simple and deterministic — no ML dependency.  Falls back to hard split
    at max_tokens boundary if a single sentence exceeds the limit.
    """
    if not text:
        return []
    # Approximate token count via whitespace
    words = text.split()
    if len(words) <= max_tokens:
        return [text]

    sentences = text.replace(". ", ".\n").split("\n")
    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0

    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        sent_len = len(sent.split())
        if buf_len + sent_len > max_tokens and buf:
            chunks.append(" ".join(buf))
            buf, buf_len = [], 0
        # Single sentence exceeds limit — hard split
        if sent_len > max_tokens:
            words_s = sent.split()
            for i in range(0, len(words_s), max_tokens):
                chunks.append(" ".join(words_s[i : i + max_tokens]))
            continue
        buf.append(sent)
        buf_len += sent_len

    if buf:
        chunks.append(" ".join(buf))
    return chunks


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def chunk_clean_jsonl(
    clean_jsonl_dir: str | Path,
    *,
    max_tokens: int = 256,
    glob_pattern: str = "**/*.jsonl",
) -> list[Chunk]:
    """Read all JSONL under a single output-zone directory and return chunks.

    Args:
        clean_jsonl_dir: Must be under ``output/``.  Hard-fails otherwise.
        max_tokens: Approximate max whitespace-token count per chunk.
        glob_pattern: Glob for JSONL discovery.

    Returns:
        List of :class:`Chunk` with deterministic ``chunk_id`` values.

    Raises:
        ZoneViolationError: if *clean_jsonl_dir* is outside output zone or inside raw.
    """
    clean_jsonl_dir = Path(clean_jsonl_dir)

    # ── Zone guardrails ──
    assert_not_raw(clean_jsonl_dir)
    assert_output_zone(clean_jsonl_dir)

    jsonl_files = sorted(clean_jsonl_dir.glob(glob_pattern))
    chunks: list[Chunk] = []

    log.info(
        "Chunking %d JSONL file(s) from %s (max_tokens=%d)",
        len(jsonl_files),
        clean_jsonl_dir,
        max_tokens,
    )

    for src in jsonl_files:
        assert_not_raw(src)
        with open(src, encoding="utf-8") as fh:
            for rec_idx, line in enumerate(fh):
                line = line.rstrip("\n")
                if not line:
                    continue
                record: dict = json.loads(line)

                # Derive provenance fields
                source_type = record.get("source_type") or record.get("metadata", {}).get(
                    "source_type", "unknown"
                )
                doc_id = record.get("doc_id", record.get("SUBJID", ""))
                text = _record_to_text(record)
                if not text:
                    continue

                parts = _split_text(text, max_tokens)
                rel_name = str(src.relative_to(clean_jsonl_dir))
                for seq, part in enumerate(parts):
                    cid = _stable_id(rel_name, rec_idx, seq)
                    chunks.append(
                        Chunk(
                            chunk_id=cid,
                            text=part,
                            source_file=rel_name,
                            record_index=rec_idx,
                            source_type=source_type,
                            chunk_seq=seq,
                            doc_id=str(doc_id),
                        )
                    )

    log.success("Chunking complete: %d chunks from %d files", len(chunks), len(jsonl_files))

    return chunks


def chunk_trio(
    dataset_cleaned_dir: str | Path,
    pdf_extractions_dir: str | Path,
    data_dictionary_dir: str | Path,
    *,
    max_tokens: int = 256,
) -> list[Chunk]:
    """Chunk the full Trio: sanitized dataset, PDF extractions, data dictionary.

    Each directory is zone-validated independently (must be under ``output/``,
    not raw, not keyvault).  Missing directories are logged as warnings and
    skipped (a study may lack one leg) but at least one must produce chunks.

    Source-type tags are set automatically based on which directory a file
    came from so downstream consumers can filter by Trio leg.

    Args:
        dataset_cleaned_dir: ``output/{study}/clean/jsonl/datasets/cleaned/``
        pdf_extractions_dir: ``output/{study}/pdf_extractions/``
        data_dictionary_dir: ``output/{study}/clean/jsonl/data_dictionary_mappings/``
        max_tokens: Approximate max whitespace-token count per chunk.

    Returns:
        Combined list of :class:`Chunk` from all three sources.
    """
    trio_sources: list[tuple[str, Path, str]] = [
        ("datasets/cleaned", Path(dataset_cleaned_dir), "dataset"),
        ("pdf_extractions", Path(pdf_extractions_dir), "pdf"),
        ("data_dictionary", Path(data_dictionary_dir), "dictionary"),
    ]

    all_chunks: list[Chunk] = []

    for label, src_dir, default_source_type in trio_sources:
        if not src_dir.exists():
            log.warning("Trio leg '%s' not found at %s — skipping", label, src_dir)
            continue

        # Zone guardrails per source directory
        assert_not_raw(src_dir)
        assert_output_zone(src_dir)

        jsonl_files = sorted(src_dir.glob("**/*.jsonl"))
        if not jsonl_files:
            log.warning("Trio leg '%s': 0 JSONL files in %s", label, src_dir)
            continue

        log.info(
            "Trio leg '%s': chunking %d JSONL file(s) from %s (max_tokens=%d)",
            label,
            len(jsonl_files),
            src_dir,
            max_tokens,
        )

        for src in jsonl_files:
            assert_not_raw(src)
            with open(src, encoding="utf-8") as fh:
                for rec_idx, line_text in enumerate(fh):
                    line_text = line_text.rstrip("\n")
                    if not line_text:
                        continue
                    record: dict = json.loads(line_text)

                    source_type = (
                        record.get("source_type")
                        or record.get("metadata", {}).get("source_type")
                        or default_source_type
                    )
                    doc_id = record.get("doc_id", record.get("SUBJID", ""))
                    text = _record_to_text(record)
                    if not text:
                        continue

                    parts = _split_text(text, max_tokens)
                    # Relative name includes Trio leg label for clear provenance
                    rel_name = f"{label}/{src.relative_to(src_dir)}"
                    for seq, part in enumerate(parts):
                        cid = _stable_id(rel_name, rec_idx, seq)
                        all_chunks.append(
                            Chunk(
                                chunk_id=cid,
                                text=part,
                                source_file=rel_name,
                                record_index=rec_idx,
                                source_type=source_type,
                                chunk_seq=seq,
                                doc_id=str(doc_id),
                            )
                        )

    log.success("Trio chunking complete: %d total chunks", len(all_chunks))
    return all_chunks


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def persist_chunks(chunks: list[Chunk], output_dir: str | Path) -> Path:
    """Write chunks to a JSONL file under *output_dir*.

    Each line is a JSON object with all :class:`Chunk` fields.
    The output file is ``output_dir/chunks.jsonl``.

    Args:
        chunks: List of :class:`Chunk` objects to persist.
        output_dir: Directory to write to (e.g. ``output/{STUDY}/chunks/``).

    Returns:
        Path to the written JSONL file.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / "chunks.jsonl"

    with open(out_file, "w", encoding="utf-8") as fh:
        for chunk in chunks:
            fh.write(json.dumps(chunk.to_dict(), ensure_ascii=False) + "\n")

    log.success("Persisted %d chunks to %s", len(chunks), out_file)
    return out_file
