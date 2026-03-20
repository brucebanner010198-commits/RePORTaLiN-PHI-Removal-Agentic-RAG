"""Canonical clean-Trio chunking module for RePORTaLiN.

This module is the single supported chunking entry point for the active
single-study, privacy-first, local-first pipeline. It accepts clean Trio JSONL
inputs, converts structured records into deterministic natural-language text,
and emits provenance-tagged chunks for downstream indexing and retrieval.

Accepted clean Trio legs:
- ``output/{study}/trio_bundle/datasets/``
- ``output/{study}/trio_bundle/pdf_extractions/``
- ``output/{study}/trio_bundle/data_dictionary_mappings/``

Design rules:
- Inputs must already be in the clean output zone.
- Raw-zone and keyvault access are forbidden by zone guards.
- Chunk IDs must be deterministic.
- JSONL reads fail fast on malformed non-object records.
- Final ``chunks.jsonl`` writes are atomic.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import tempfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from scripts.security.zone_guard import assert_not_raw, assert_output_zone
from scripts.utils import logging_system as log

__all__ = [
    # Clean-Trio chunking (pipeline)
    "Chunk",
    "ChunkingError",
    "chunk_trio",
    "persist_chunks",
    # Base classes used by pdf_chunking
    "TextChunk",
    "TextChunker",
]

logger = log.get_logger(__name__)
vlog = log.get_verbose_logger()


ATOMIC_WRITE_SUFFIX = ".tmp"
NAMED_TEMP_PREFIX = "reportalin_chunks_"
CHUNKS_FILENAME = "chunks.jsonl"


class ChunkingError(ValueError):
    """Raised when clean-Trio chunk inputs are malformed or internally inconsistent."""


def _atomic_write_jsonl_lines(output_path: Path, lines: Iterable[dict[str, Any]]) -> None:
    """Write JSONL lines atomically using a named temporary sibling file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output_path.parent,
            prefix=NAMED_TEMP_PREFIX,
            suffix=ATOMIC_WRITE_SUFFIX,
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            for line in lines:
                fh.write(json.dumps(line, ensure_ascii=False) + "\n")
        tmp_path.replace(output_path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _load_json_object_line(line: str, *, source_path: Path, line_number: int) -> dict[str, Any]:
    """Parse one JSONL line and require a top-level JSON object."""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ChunkingError(
            f"Malformed JSON in {source_path} at line {line_number}: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise ChunkingError(f"Non-object JSON record in {source_path} at line {line_number}")
    return payload


# ===========================================================================
# TextChunk / TextChunker — base classes for chunking
# ===========================================================================


@dataclass(slots=True)
class TextChunk:
    """Text chunk with metadata for vector database storage.

    Base class for ``PDFChunk`` (in ``pdf_chunking.py``).
    """

    text: str
    metadata: dict[str, Any] = field(default_factory=dict)
    token_count: int = 0
    chunk_index: int = 0
    source_file: str | None = None
    chunk_strategy: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        """Serialize chunk to a JSON-safe dictionary."""
        return {
            "text": self.text,
            "metadata": self.metadata,
            "token_count": self.token_count,
            "chunk_index": self.chunk_index,
            "source_file": self.source_file,
            "chunk_strategy": self.chunk_strategy,
        }

    def __repr__(self) -> str:
        return (
            f"TextChunk(tokens={self.token_count}, "
            f"strategy='{self.chunk_strategy}', "
            f"index={self.chunk_index})"
        )


# -- Field-name humanization helpers (clinical domain) ---------------------

_FIELD_MAP: dict[str, str] = {
    "HC_SMOKHX": "Smoking history",
    "DOB": "Date of birth",
    "SSN": "Social security number",
    "TB_FEVER": "Fever",
    "TB_COUGH": "Cough",
    "IC_AGE": "Age",
    "IC_SEX": "Sex",
}

_PREFIX_RE = re.compile(r"^(HC|IC|TB|LAB|DM|AE|CM|VS|PE|MH|EX)_")


def _humanize_field_name(name: str) -> str:
    """Convert technical field names to readable labels."""
    if name in _FIELD_MAP:
        return _FIELD_MAP[name]
    cleaned = _PREFIX_RE.sub("", name)
    cleaned = cleaned.replace("_", " ").strip()
    if cleaned:
        return cleaned[0].upper() + cleaned[1:]
    return name


class TextChunker:
    """NL text extraction and adaptive chunking for JSONL records.

    Converts structured JSON records to readable natural language text and
    chunks them using tiktoken-based token counting and LangChain's
    ``RecursiveCharacterTextSplitter`` for fixed/hybrid strategies.

    This is the single chunking mechanism for the project.

    Args:
        chunk_size: Maximum tokens per chunk (default 1024).
        chunk_overlap: Token overlap between chunks (default 150).
        strategy: ``'semantic'``, ``'fixed'``, or ``'hybrid'`` (default).
        encoding_name: tiktoken encoding (default ``cl100k_base``).
    """

    def __init__(
        self,
        chunk_size: int = 1024,
        chunk_overlap: int = 150,
        strategy: str = "hybrid",
        encoding_name: str = "cl100k_base",
    ):
        import tiktoken
        from langchain_text_splitters import RecursiveCharacterTextSplitter

        if chunk_size <= 0:
            raise ChunkingError(f"chunk_size must be positive, got {chunk_size}")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ChunkingError(
                f"chunk_overlap must be >= 0 and < chunk_size, got overlap={chunk_overlap}, size={chunk_size}"
            )
        if strategy not in ("fixed", "semantic", "hybrid"):
            raise ChunkingError(
                f"Invalid strategy '{strategy}'. Must be 'fixed', 'semantic', or 'hybrid'"
            )

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.strategy = strategy

        try:
            self.encoding = tiktoken.get_encoding(encoding_name)
        except Exception as e:
            logger.error("Failed to load tiktoken encoding '%s': %s", encoding_name, e)
            raise RuntimeError(f"Could not load tokenizer: {e}") from e

        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size * 4,
            chunk_overlap=chunk_overlap * 4,
            length_function=self.count_tokens,
            separators=["\n\n", "\n", ". ", ", ", " ", ""],
        )

        logger.info(
            "TextChunker initialized: size=%d tokens, overlap=%d tokens, strategy='%s'",
            chunk_size,
            chunk_overlap,
            strategy,
        )

    # -- Token counting ----------------------------------------------------

    def count_tokens(self, text: str) -> int:
        """Count tokens via tiktoken. Returns 0 for empty text."""
        if not text:
            return 0
        return len(self.encoding.encode(text))

    # -- JSON → NL conversion ----------------------------------------------

    def json_to_natural_language(
        self,
        record: dict[str, Any],
        include_entity_prefix: bool = True,
        entity_id_fields: list[str] | None = None,
    ) -> str:
        """Convert a structured JSON record to a readable NL sentence."""
        if not record:
            return ""

        if not isinstance(record, dict):
            raise ChunkingError("json_to_natural_language expects a dict record")

        parts: list[str] = []
        entity_id: str | None = None

        default_id_fields = [
            "SUBJID",
            "subject_id",
            "SubjID",
            "patient_id",
            "PatientID",
            "order_id",
            "sensor_id",
        ]
        id_fields = entity_id_fields or default_id_fields
        skip_keys = {
            "_id",
            "recordid",
            "record_id",
            "source_file",
            "__sheet__",
            "__table__",
            "__source_file__",
        }

        # Detect entity ID
        if include_entity_prefix:
            for f in id_fields:
                if f in record and record[f] not in (None, ""):
                    entity_id = str(record[f])
                    break
            if entity_id:
                parts.append(f"Patient {entity_id}")

        for key, val in record.items():
            lk = key.lower()
            if lk in {k.lower() for k in skip_keys}:
                continue
            if key in id_fields and include_entity_prefix:
                continue
            if val is None or val == "":
                continue

            label = _humanize_field_name(key)

            if isinstance(val, bool):
                parts.append(f"{label}: {'Yes' if val else 'No'}")
            elif isinstance(val, float):
                if math.isnan(val) or math.isinf(val):
                    parts.append(f"{label}: Not Available")
                else:
                    parts.append(f"{label}: {val:.2f}")
            elif isinstance(val, dict):
                inner = "; ".join(f"{k}: {v}" for k, v in val.items() if v not in (None, ""))
                if inner:
                    parts.append(f"{label}: {inner}")
            elif isinstance(val, list):
                items = [str(v) for v in val[:10] if v not in (None, "")]
                if items:
                    parts.append(f"{label}: {', '.join(items)}")
            else:
                s = str(val)
                if len(s) > 500:
                    s = s[:500] + "..."
                parts.append(f"{label}: {s}")

        return ". ".join(parts) + "." if parts else ""

    # -- Chunking strategies ------------------------------------------------

    def _semantic_chunk(self, text: str) -> list[str]:
        """Split at sentence boundaries respecting ``chunk_size``."""
        words = text.split()
        if len(words) <= self.chunk_size:
            return [text]

        sentences = text.replace(". ", ".\n").split("\n")
        chunks: list[str] = []
        buf: list[str] = []
        buf_len = 0

        for sent in sentences:
            sent = sent.strip()
            if not sent:
                continue
            sent_len = self.count_tokens(sent)
            if buf_len + sent_len > self.chunk_size and buf:
                chunks.append(" ".join(buf))
                buf, buf_len = [], 0
            if sent_len > self.chunk_size:
                # Hard split
                for part in self.text_splitter.split_text(sent):
                    chunks.append(part)
                continue
            buf.append(sent)
            buf_len += sent_len

        if buf:
            chunks.append(" ".join(buf))
        return chunks

    def _fixed_chunk(self, text: str) -> list[str]:
        """Fixed-size chunking via ``RecursiveCharacterTextSplitter``."""
        return self.text_splitter.split_text(text)

    def chunk_text(self, text: str, strategy: str | None = None) -> list[str]:
        """Split *text* using the chosen strategy."""
        strat = strategy or self.strategy
        if strat == "semantic":
            return self._semantic_chunk(text)
        elif strat == "fixed":
            return self._fixed_chunk(text)
        elif strat == "hybrid":
            parts = self._semantic_chunk(text)
            result: list[str] = []
            for p in parts:
                if self.count_tokens(p) > self.chunk_size:
                    result.extend(self._fixed_chunk(p))
                else:
                    result.append(p)
            return result
        raise ValueError(f"Unknown strategy: {strat}")

    # -- Record-level chunking ---------------------------------------------

    def chunk_record(
        self,
        record: dict[str, Any],
        source_file: str = "",
        strategy: str | None = None,
    ) -> list[TextChunk]:
        """Convert a JSON record to NL and chunk it."""
        nl_text = self.json_to_natural_language(record)
        if not nl_text:
            return []
        parts = self.chunk_text(nl_text, strategy=strategy)
        strat = strategy or self.strategy
        chunks: list[TextChunk] = []
        for idx, part in enumerate(parts):
            chunks.append(
                TextChunk(
                    text=part,
                    token_count=self.count_tokens(part),
                    chunk_index=idx,
                    source_file=source_file,
                    chunk_strategy=strat,
                )
            )
        return chunks

    # -- File-level chunking -----------------------------------------------

    def chunk_jsonl_file(
        self,
        jsonl_path: Path,
        max_records: int | None = None,
        strategy: str | None = None,
    ) -> list[TextChunk]:
        """Chunk all records in a JSONL file."""
        if not jsonl_path.exists():
            raise FileNotFoundError(f"JSONL file not found: {jsonl_path}")

        all_chunks: list[TextChunk] = []
        with open(jsonl_path, encoding="utf-8") as fh:
            for idx, line in enumerate(fh, start=1):
                if max_records is not None and idx > max_records:
                    break
                line = line.strip()
                if not line:
                    continue
                record = _load_json_object_line(line, source_path=jsonl_path, line_number=idx)
                try:
                    chunks = self.chunk_record(
                        record, source_file=str(jsonl_path.name), strategy=strategy
                    )
                    all_chunks.extend(chunks)
                except Exception as exc:
                    logger.warning("Error chunking record %d in %s: %s", idx - 1, jsonl_path, exc)
                    continue

        logger.info(
            "Chunked %d records → %d chunks from %s",
            idx if "idx" in locals() else 0,
            len(all_chunks),
            jsonl_path,
        )
        return all_chunks


# ===========================================================================
# Clean-Trio pipeline chunker (original clean_chunker.py content)
# ===========================================================================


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
        dataset_cleaned_dir: ``output/{study}/trio_bundle/datasets/``
        pdf_extractions_dir: ``output/{study}/trio_bundle/pdf_extractions/``
        data_dictionary_dir: ``output/{study}/trio_bundle/data_dictionary_mappings/``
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
                for rec_idx, line_text in enumerate(fh, start=1):
                    line_text = line_text.rstrip("\n")
                    if not line_text:
                        continue
                    record = _load_json_object_line(line_text, source_path=src, line_number=rec_idx)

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
                        cid = _stable_id(rel_name, rec_idx - 1, seq)
                        all_chunks.append(
                            Chunk(
                                chunk_id=cid,
                                text=part,
                                source_file=rel_name,
                                record_index=rec_idx - 1,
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
    out_file = output_dir / CHUNKS_FILENAME
    _atomic_write_jsonl_lines(out_file, [chunk.to_dict() for chunk in chunks])

    log.success("Persisted %d chunks to %s", len(chunks), out_file)
    return out_file
