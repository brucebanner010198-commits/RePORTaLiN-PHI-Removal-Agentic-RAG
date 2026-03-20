"""Canonical embedding and FAISS index builder for RePORTaLiN.

This module is the single supported embedding/indexing entry point for the
active single-study, privacy-first, local-first pipeline. It loads deterministic
clean chunks from ``output/{STUDY}/chunks/chunks.jsonl``, generates local
sentence-transformer embeddings, builds a study-scoped FAISS index, and
persists both the index and chunk metadata map under ``output/{STUDY}/index/``.

Design rules:
- Inputs must come from the clean output zone only.
- Chunk JSONL lines must be valid JSON objects.
- Embeddings are L2-normalized before ``IndexFlatIP`` so inner product behaves
  as cosine similarity for retrieval.
- Index and metadata writes are atomic.
- Persisted chunk-map metadata must remain deterministic.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

from scripts.security.zone_guard import assert_not_keyvault, assert_not_raw, assert_output_zone
from scripts.utils import logging_system as log

__all__ = [
    "DEFAULT_EMBEDDING_MODEL",
    "ChunkMeta",
    "StudyIndex",
    "EmbeddingIndexError",
    "build_faiss_index",
    "build_and_persist_index",
    "embed_chunks",
    "load_chunks_jsonl",
    "load_faiss_index",
    "persist_index",
]

logger = log.get_logger(__name__)

ATOMIC_WRITE_SUFFIX = ".tmp"
NAMED_TEMP_PREFIX = "reportalin_index_"


class EmbeddingIndexError(ValueError):
    """Raised when chunk input or persisted index metadata is malformed."""


def _atomic_write_json(output_path: Path, payload: dict[str, Any]) -> None:
    """Write JSON atomically using a named temporary sibling file."""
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
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        tmp_path.replace(output_path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _atomic_write_faiss_index(index: faiss.Index, output_path: Path) -> None:
    """Write a FAISS index atomically using a temporary sibling path and replace-on-success."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ATOMIC_WRITE_SUFFIX)
    try:
        faiss.write_index(index, str(tmp_path))
        tmp_path.replace(output_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _load_json_object_line(line: str, *, source_path: Path, line_number: int) -> dict[str, Any]:
    """Parse one JSONL line and require a top-level JSON object."""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise EmbeddingIndexError(
            f"Malformed JSON in {source_path} at line {line_number}: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise EmbeddingIndexError(f"Non-object JSON record in {source_path} at line {line_number}")
    return payload


def _chunk_meta_from_dict(payload: dict[str, Any]) -> ChunkMeta:
    """Validate and convert one chunk-map payload into a ChunkMeta object."""
    chunk_id = payload.get("chunk_id")
    text = payload.get("text")
    if not isinstance(chunk_id, str) or not chunk_id:
        raise EmbeddingIndexError("Chunk map entry missing non-empty 'chunk_id'")
    if not isinstance(text, str):
        raise EmbeddingIndexError(f"Chunk map entry {chunk_id!r} has non-string 'text'")
    return ChunkMeta(
        chunk_id=chunk_id,
        text=text,
        source_file=str(payload.get("source_file", "")),
        source_type=str(payload.get("source_type", "")),
        record_index=int(payload.get("record_index", 0)),
        chunk_seq=int(payload.get("chunk_seq", 0)),
        doc_id=str(payload.get("doc_id", "")),
    )


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
"""Default embedding model: 384-dim, local, no API key required."""

INDEX_FILENAME = "faiss.index"
CHUNK_MAP_FILENAME = "chunk_map.json"


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ChunkMeta:
    """Metadata for a single chunk, stored in chunk_map.jsonl."""

    chunk_id: str
    text: str
    source_file: str
    source_type: str
    record_index: int
    chunk_seq: int
    doc_id: str


@dataclass(slots=True)
class StudyIndex:
    """A loaded FAISS index with its chunk metadata map."""

    index: faiss.Index
    chunk_map: list[ChunkMeta]
    model_name: str
    dimension: int

    def __len__(self) -> int:
        return self.index.ntotal


# ---------------------------------------------------------------------------
# Load chunks
# ---------------------------------------------------------------------------


def load_chunks_jsonl(chunks_path: str | Path) -> list[dict]:
    """Load chunks from a JSONL file.

    Args:
        chunks_path: Path to ``output/{STUDY}/chunks/chunks.jsonl``.

    Returns:
        List of chunk dicts with keys: chunk_id, text, source_file, etc.

    Raises:
        FileNotFoundError: If chunks file does not exist.
        ValueError: If chunks file is empty.
    """
    chunks_path = Path(chunks_path)
    assert_not_raw(chunks_path)
    assert_not_keyvault(chunks_path)
    assert_output_zone(chunks_path)

    chunks: list[dict[str, Any]] = []
    seen_chunk_ids: set[str] = set()
    with open(chunks_path, encoding="utf-8") as fh:
        for line_number, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            payload = _load_json_object_line(line, source_path=chunks_path, line_number=line_number)
            chunk_id = payload.get("chunk_id")
            text = payload.get("text")
            if not isinstance(chunk_id, str) or not chunk_id:
                raise EmbeddingIndexError(
                    f"Chunk record missing non-empty 'chunk_id' in {chunks_path} at line {line_number}"
                )
            if not isinstance(text, str) or not text:
                raise EmbeddingIndexError(
                    f"Chunk record missing non-empty 'text' in {chunks_path} at line {line_number}"
                )
            if chunk_id in seen_chunk_ids:
                raise EmbeddingIndexError(f"Duplicate chunk_id in {chunks_path}: {chunk_id}")
            seen_chunk_ids.add(chunk_id)
            chunks.append(payload)

    if not chunks:
        raise ValueError(f"Chunks file is empty: {chunks_path}")

    logger.info("Loaded %d chunks from %s", len(chunks), chunks_path)
    return chunks


# ---------------------------------------------------------------------------
# Embed
# ---------------------------------------------------------------------------


def embed_chunks(
    texts: list[str],
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    *,
    batch_size: int = 64,
    normalize: bool = True,
) -> tuple[np.ndarray, SentenceTransformer]:
    """Generate embeddings for a list of texts.

    Args:
        texts: List of chunk text strings.
        model_name: HuggingFace model name for sentence-transformers.
        batch_size: Batch size for encoding.
        normalize: If True, L2-normalize vectors (required for cosine via inner product).

    Returns:
        Tuple of (embeddings array [N, dim], loaded model).
    """
    if not texts:
        raise EmbeddingIndexError("embed_chunks() requires at least one text")
    if batch_size <= 0:
        raise EmbeddingIndexError(f"batch_size must be > 0, got {batch_size}")

    logger.info(
        "Loading embedding model '%s' (%d texts to embed)...",
        model_name,
        len(texts),
    )
    model = SentenceTransformer(model_name)
    logger.info(
        "Encoding %d texts (batch_size=%d, normalize=%s)...", len(texts), batch_size, normalize
    )

    embeddings = model.encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=normalize,
        show_progress_bar=False,
    )
    embeddings = np.array(embeddings, dtype=np.float32)

    logger.info("Embeddings shape: %s", embeddings.shape)
    return embeddings, model


# ---------------------------------------------------------------------------
# Build FAISS index
# ---------------------------------------------------------------------------


def build_faiss_index(
    chunks: list[dict],
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    *,
    batch_size: int = 64,
) -> tuple[faiss.Index, list[ChunkMeta], int]:
    """Build a FAISS index from chunk dicts.

    Uses IndexFlatIP (inner product on L2-normalized vectors = cosine similarity).

    Args:
        chunks: List of chunk dicts (must have 'text' and 'chunk_id' keys).
        model_name: Embedding model name.
        batch_size: Encoding batch size.

    Returns:
        Tuple of (FAISS index, chunk metadata list, embedding dimension).
    """
    if not chunks:
        raise EmbeddingIndexError("build_faiss_index() requires at least one chunk")

    texts = [c["text"] for c in chunks]
    embeddings, _model = embed_chunks(texts, model_name, batch_size=batch_size)

    dimension = embeddings.shape[1]
    logger.info("Building FAISS IndexFlatIP (dim=%d, n=%d)...", dimension, len(texts))

    index = faiss.IndexFlatIP(dimension)
    index.add(embeddings)

    chunk_map = [
        ChunkMeta(
            chunk_id=c["chunk_id"],
            text=c["text"],
            source_file=c.get("source_file", ""),
            source_type=c.get("source_type", ""),
            record_index=c.get("record_index", 0),
            chunk_seq=c.get("chunk_seq", 0),
            doc_id=c.get("doc_id", ""),
        )
        for c in chunks
    ]

    logger.info("FAISS index built: %d vectors, dim=%d", index.ntotal, dimension)
    return index, chunk_map, dimension


# ---------------------------------------------------------------------------
# Persist / Load
# ---------------------------------------------------------------------------


def persist_index(
    index: faiss.Index,
    chunk_map: list[ChunkMeta],
    index_dir: str | Path,
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    dimension: int = 384,
) -> Path:
    """Persist FAISS index and chunk map to disk.

    Args:
        index: FAISS index to save.
        chunk_map: Chunk metadata list (parallel to index vectors).
        index_dir: Directory to write to (e.g. ``output/{STUDY}/index/``).
        model_name: Embedding model name (stored in metadata).
        dimension: Embedding dimension (stored in metadata).

    Returns:
        Path to the index directory.
    """
    index_dir = Path(index_dir)
    assert_not_raw(index_dir)
    assert_not_keyvault(index_dir)
    assert_output_zone(index_dir)

    index_dir.mkdir(parents=True, exist_ok=True)

    # Write FAISS index
    index_path = index_dir / INDEX_FILENAME
    _atomic_write_faiss_index(index, index_path)
    logger.info("FAISS index written to %s (%d vectors)", index_path, index.ntotal)

    # Write chunk map + metadata
    map_path = index_dir / CHUNK_MAP_FILENAME
    map_data = {
        "model_name": model_name,
        "dimension": dimension,
        "num_vectors": index.ntotal,
        "chunks": [
            {
                "chunk_id": cm.chunk_id,
                "text": cm.text,
                "source_file": cm.source_file,
                "source_type": cm.source_type,
                "record_index": cm.record_index,
                "chunk_seq": cm.chunk_seq,
                "doc_id": cm.doc_id,
            }
            for cm in chunk_map
        ],
    }
    _atomic_write_json(map_path, map_data)
    logger.info("Chunk map written to %s (%d entries)", map_path, len(chunk_map))

    return index_dir


def load_faiss_index(index_dir: str | Path) -> StudyIndex:
    """Load a persisted FAISS index and chunk map from disk.

    Args:
        index_dir: Directory containing ``faiss.index`` and ``chunk_map.json``.

    Returns:
        :class:`StudyIndex` with loaded index and metadata.

    Raises:
        FileNotFoundError: If index files are missing.
    """
    index_dir = Path(index_dir)
    assert_not_raw(index_dir)
    assert_not_keyvault(index_dir)

    index_path = index_dir / INDEX_FILENAME
    map_path = index_dir / CHUNK_MAP_FILENAME

    if not index_path.exists():
        raise FileNotFoundError(f"FAISS index not found: {index_path}")
    if not map_path.exists():
        raise FileNotFoundError(f"Chunk map not found: {map_path}")

    # Load FAISS index
    index = faiss.read_index(str(index_path))

    # Load chunk map
    with open(map_path, encoding="utf-8") as fh:
        map_data = json.load(fh)

    model_name = map_data.get("model_name", DEFAULT_EMBEDDING_MODEL)
    dimension = map_data.get("dimension", 384)
    chunk_map = [
        ChunkMeta(
            chunk_id=c["chunk_id"],
            text=c["text"],
            source_file=c.get("source_file", ""),
            source_type=c.get("source_type", ""),
            record_index=c.get("record_index", 0),
            chunk_seq=c.get("chunk_seq", 0),
            doc_id=c.get("doc_id", ""),
        )
        for c in map_data["chunks"]
    ]

    logger.info(
        "Loaded FAISS index from %s: %d vectors, dim=%d, model=%s",
        index_dir,
        index.ntotal,
        dimension,
        model_name,
    )
    return StudyIndex(
        index=index,
        chunk_map=chunk_map,
        model_name=model_name,
        dimension=dimension,
    )


# ---------------------------------------------------------------------------
# High-level convenience
# ---------------------------------------------------------------------------


def build_and_persist_index(
    chunks_path: str | Path,
    index_dir: str | Path,
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    *,
    batch_size: int = 64,
) -> StudyIndex:
    """End-to-end: load chunks → embed → build FAISS index → persist.

    This is the canonical entry point for ``main.py --build-index``.

    Args:
        chunks_path: Path to ``output/{STUDY}/chunks/chunks.jsonl``.
        index_dir: Directory to write index to (e.g. ``output/{STUDY}/index/``).
        model_name: Embedding model name.
        batch_size: Encoding batch size.

    Returns:
        :class:`StudyIndex` with the freshly built index.
    """
    chunks = load_chunks_jsonl(chunks_path)
    index, chunk_map, dimension = build_faiss_index(chunks, model_name, batch_size=batch_size)
    persist_index(index, chunk_map, index_dir, model_name, dimension)

    return StudyIndex(
        index=index,
        chunk_map=chunk_map,
        model_name=model_name,
        dimension=dimension,
    )
