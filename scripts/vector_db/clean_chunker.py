"""Chunk CLEAN JSONL records into stable, provenance-tagged text chunks.

Phase 5 (Indexing pipeline, §5.1):
  * Read only CLEAN-zone JSONL (output/clean/jsonl/{study}/**/*.jsonl).
  * Hard-fail on any data/raw/** input path.
  * Produce deterministic chunk_id via SHA-256(source_file:record_idx:chunk_seq).
  * Each chunk carries provenance: source_file, record_index, source_type, chunk_seq.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from scripts.security.zone_guard import assert_clean_zone, assert_not_raw
from scripts.utils import logging_system as log

__all__ = ["Chunk", "chunk_clean_jsonl"]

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
    """Read all CLEAN-zone JSONL and return a flat list of :class:`Chunk`.

    Args:
        clean_jsonl_dir: Must be under ``output/clean/``.  Hard-fails otherwise.
        max_tokens: Approximate max whitespace-token count per chunk.
        glob_pattern: Glob for JSONL discovery.

    Returns:
        List of :class:`Chunk` with deterministic ``chunk_id`` values.

    Raises:
        ZoneViolationError: if *clean_jsonl_dir* is outside clean zone or inside raw.
    """
    clean_jsonl_dir = Path(clean_jsonl_dir)

    # ── Zone guardrails ──
    assert_not_raw(clean_jsonl_dir)
    assert_clean_zone(clean_jsonl_dir)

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
