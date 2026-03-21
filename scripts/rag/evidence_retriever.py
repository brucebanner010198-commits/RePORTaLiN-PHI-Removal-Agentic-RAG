"""Canonical FAISS-backed evidence retriever for RePORTaLiN.

This module is the single supported retrieval entry point for the active
single-study, privacy-first, local-first runtime. It loads a persisted
study-scoped FAISS index, embeds the user query with the same sentence-transformer
family used at index-build time, performs nearest-neighbor retrieval, and
returns deterministic evidence objects for downstream prompt construction.

Design rules:
- Retrieval operates only on clean-zone study indexes.
- Query embeddings are L2-normalized so ``IndexFlatIP`` behaves as cosine similarity.
- Cached index/model loading is allowed, but retrieved evidence objects must remain deterministic.
- Input validation must fail fast on malformed query or retrieval settings.
- Prompt formatting must cite real chunk IDs from the retrieved evidence.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from scripts.security.zone_guard import assert_not_keyvault, assert_not_raw, assert_output_zone
from scripts.utils import logging_system as log
from scripts.vector_db.embedder import (
    DEFAULT_EMBEDDING_MODEL,
    StudyIndex,
    load_faiss_index,
)

__all__ = [
    "EvidenceChunk",
    "EvidenceBlock",
    "EvidenceRetrieverError",
    "load_study_index",
    "retrieve_evidence",
]

logger = log.get_logger(__name__)


class EvidenceRetrieverError(ValueError):
    """Raised when retrieval input or evidence assembly is invalid."""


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
    """Top-k evidence assembled for downstream prompt injection."""

    chunks: tuple[EvidenceChunk, ...]
    query: str

    @property
    def texts(self) -> list[str]:
        return [chunk.text for chunk in self.chunks]

    def to_prompt_block(self, *, verbose: bool = False) -> str:
        """Format evidence with explicit chunk IDs for downstream citation use.

        Args:
            verbose: If True, include score and full metadata (legacy).
                     If False (default), use a cleaner format that is easier
                     for LLMs to read and cite.
        """
        parts: list[str] = []
        for chunk in self.chunks:
            if verbose:
                header = (
                    f"[chunk_id={chunk.chunk_id}] "
                    f"(source={chunk.source_file}, type={chunk.source_type}, "
                    f"score={chunk.score:.4f})"
                )
            else:
                # Clean format: source type provides useful context without noise
                source_label = chunk.source_type.replace("_", " ").title()
                header = f"[{chunk.chunk_id}] — {source_label} ({chunk.source_file})"
            parts.append(f"{header}\n{chunk.text}")
        return "\n\n---\n\n".join(parts)


@functools.lru_cache(maxsize=4)
def load_study_index(index_dir: str) -> StudyIndex:
    """Load and cache a study FAISS index from *index_dir*."""
    path = Path(index_dir)
    assert_not_raw(path)
    assert_not_keyvault(path)
    assert_output_zone(path)
    logger.info("Loading study index from %s (cached after first load)", path)
    return load_faiss_index(path)


@functools.lru_cache(maxsize=2)
def _get_sentence_transformer(model_name: str):
    """Return a cached SentenceTransformer instance for a validated model name."""
    if not isinstance(model_name, str) or not model_name.strip():
        raise EvidenceRetrieverError("model_name must be a non-empty string")

    from sentence_transformers import SentenceTransformer

    logger.info("Loading SentenceTransformer '%s' (cached after first load)", model_name)
    return SentenceTransformer(model_name)


def _embed_query(query: str, model_name: str) -> np.ndarray:
    """Embed a single query string as a normalized ``(1, dim)`` float32 array."""
    if not isinstance(query, str) or not query.strip():
        raise EvidenceRetrieverError("query must be a non-empty string")

    model = _get_sentence_transformer(model_name)
    vec = model.encode(
        [query],
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    arr = np.asarray(vec, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] != 1:
        raise EvidenceRetrieverError("query embedding must have shape (1, dim)")
    return arr


def retrieve_evidence(
    query: str,
    index_dir: str | Path,
    *,
    top_k: int = 15,
    model_name: str | None = None,
    score_threshold: float = 0.0,
) -> EvidenceBlock:
    """Retrieve top-k evidence chunks for *query* from a persisted FAISS index."""
    if not isinstance(query, str) or not query.strip():
        raise EvidenceRetrieverError("query must be a non-empty string")
    if not isinstance(top_k, int) or top_k <= 0:
        raise EvidenceRetrieverError("top_k must be a positive integer")
    if not isinstance(score_threshold, (int, float)):
        raise EvidenceRetrieverError("score_threshold must be numeric")

    index_path = Path(index_dir)
    assert_not_raw(index_path)
    assert_not_keyvault(index_path)
    assert_output_zone(index_path)

    study_idx: StudyIndex = load_study_index(str(index_path))
    if len(study_idx) == 0:
        logger.warning("Index is empty at %s; returning no evidence", index_path)
        return EvidenceBlock(chunks=(), query=query)

    actual_k = min(top_k, len(study_idx))
    effective_model = model_name or study_idx.model_name or DEFAULT_EMBEDDING_MODEL
    query_vec = _embed_query(query, effective_model)

    scores, indices = study_idx.index.search(query_vec, actual_k)

    chunks: list[EvidenceChunk] = []
    seen_chunk_ids: set[str] = set()
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0:
            continue
        if float(score) < float(score_threshold):
            continue
        cm = study_idx.chunk_map[idx]
        if cm.chunk_id in seen_chunk_ids:
            continue
        seen_chunk_ids.add(cm.chunk_id)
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

    chunks.sort(key=lambda chunk: (-chunk.score, chunk.chunk_id))

    logger.info(
        "Retrieved %d chunks for query | top_k=%d | model=%s | threshold=%.4f",
        len(chunks),
        top_k,
        effective_model,
        float(score_threshold),
    )
    return EvidenceBlock(chunks=tuple(chunks), query=query)
