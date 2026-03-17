"""Retrieve top-k evidence chunks from a FAISS index for RAG.

Phase 11 — Retrieval Pipeline:
  * Load a persisted FAISS index (built in Phase 10).
  * Embed the user query with the same sentence-transformers model.
  * Search for the top-k nearest chunks (cosine similarity via inner product).
  * Return an EvidenceBlock suitable for LLM prompt injection.
  * Zone guards enforce that index paths are clean-zone only.

The embedding model runs locally — no API key required.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from scripts.security.zone_guard import assert_not_keyvault, assert_not_raw
from scripts.utils import logging_system as log
from scripts.vector_db.embedder import (
    DEFAULT_EMBEDDING_MODEL,
    StudyIndex,
    load_faiss_index,
)

__all__ = ["EvidenceChunk", "EvidenceBlock", "retrieve_evidence", "load_study_index"]

logger = log.get_logger(__name__)


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EvidenceChunk:
    """Single retrieved chunk with score and provenance."""

    chunk_id: str
    text: str
    score: float
    source_file: str
    source_type: str
    record_index: int
    chunk_seq: int
    doc_id: str


@dataclass(frozen=True, slots=True)
class EvidenceBlock:
    """Top-k evidence assembled for downstream LLM prompt."""

    chunks: tuple[EvidenceChunk, ...]
    query: str

    @property
    def texts(self) -> list[str]:
        return [c.text for c in self.chunks]

    def to_prompt_block(self) -> str:
        """Format as a numbered EVIDENCE block for LLM context injection."""
        parts: list[str] = []
        for i, c in enumerate(self.chunks, 1):
            parts.append(
                f"[{i}] (chunk_id={c.chunk_id}, source={c.source_file}, "
                f"type={c.source_type})\n{c.text}"
            )
        return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Index loading (cached)
# ---------------------------------------------------------------------------

# Cache the loaded index to avoid re-reading from disk on every query.
# The lru_cache uses the string form of index_dir as the cache key.


@functools.lru_cache(maxsize=4)
def load_study_index(index_dir: str) -> StudyIndex:
    """Load and cache a study FAISS index from *index_dir*.

    Args:
        index_dir: Path to directory containing ``faiss.index`` + ``chunk_map.json``.

    Returns:
        :class:`StudyIndex` with loaded index and metadata.

    Raises:
        FileNotFoundError: If index files are missing.
    """
    logger.info("Loading study index from %s (first load — will be cached)...", index_dir)
    return load_faiss_index(index_dir)


# ---------------------------------------------------------------------------
# Query embedding
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=2)
def _get_sentence_transformer(model_name: str):
    """Return a cached SentenceTransformer instance (one per model name)."""
    from sentence_transformers import SentenceTransformer

    logger.info("Loading SentenceTransformer '%s' (first load — will be cached)...", model_name)
    return SentenceTransformer(model_name)


def _embed_query(query: str, model_name: str) -> np.ndarray:
    """Embed a single query string using the same model as the index.

    Returns a (1, dim) float32 array, L2-normalized for cosine via inner product.
    """
    model = _get_sentence_transformer(model_name)
    vec = model.encode(
        [query],
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return np.array(vec, dtype=np.float32)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def retrieve_evidence(
    query: str,
    index_dir: str | Path,
    *,
    top_k: int = 5,
    model_name: str | None = None,
    score_threshold: float = 0.0,
) -> EvidenceBlock:
    """Retrieve top-k evidence chunks for *query* from a FAISS index.

    Args:
        query: User question (post-PHI-gate).
        index_dir: Directory containing ``faiss.index`` and ``chunk_map.json``.
        top_k: Number of chunks to retrieve.
        model_name: Embedding model name.  Defaults to the model recorded in the
            index metadata; falls back to ``DEFAULT_EMBEDDING_MODEL``.
        score_threshold: Minimum cosine similarity score to include a chunk.
            Chunks below this threshold are excluded.  Default 0.0 (include all).

    Returns:
        :class:`EvidenceBlock` with up to *top_k* ranked chunks.

    Raises:
        FileNotFoundError: If the FAISS index or chunk map is missing.
        ZoneViolationError: If *index_dir* is in a forbidden zone.
    """
    index_dir = Path(index_dir)
    assert_not_raw(index_dir)
    assert_not_keyvault(index_dir)

    # Load index (cached after first call)
    study_idx: StudyIndex = load_study_index(str(index_dir))

    # Clamp top_k to the actual number of vectors in the index
    actual_k = min(top_k, len(study_idx))
    if actual_k == 0:
        logger.warning("Index is empty — returning no evidence.")
        return EvidenceBlock(chunks=(), query=query)

    # Resolve model name: caller override > index metadata > default
    effective_model = model_name or study_idx.model_name or DEFAULT_EMBEDDING_MODEL

    # Embed the query
    query_vec = _embed_query(query, effective_model)

    # Search
    scores, indices = study_idx.index.search(query_vec, actual_k)

    # Build evidence chunks
    chunks: list[EvidenceChunk] = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0:
            # FAISS returns -1 for padding when there are fewer results than k
            continue
        if score < score_threshold:
            continue
        cm = study_idx.chunk_map[idx]
        chunks.append(
            EvidenceChunk(
                chunk_id=cm.chunk_id,
                text=cm.text,
                score=float(score),
                source_file=cm.source_file,
                source_type=cm.source_type,
                record_index=cm.record_index,
                chunk_seq=cm.chunk_seq,
                doc_id=cm.doc_id,
            )
        )

    logger.info(
        "Retrieved %d chunks for query (top_k=%d, model=%s, threshold=%.2f)",
        len(chunks),
        top_k,
        effective_model,
        score_threshold,
    )
    return EvidenceBlock(chunks=tuple(chunks), query=query)
