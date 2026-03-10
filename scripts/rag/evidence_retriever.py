"""Retrieve top-k evidence chunks from FAISS and assemble an EVIDENCE block.

Phase 6.1 (main.instructions.md §6.1):
  * Embed user query via sentence-transformers.
  * Search FAISS index (built from CLEAN JSONL only).
  * Return ranked evidence with chunk text + provenance metadata.
  * Hard-fail if index path is under data/raw/ or data/keyvault/.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from scripts.security.zone_guard import assert_not_keyvault, assert_not_raw
from scripts.utils import logging_system as log

__all__ = ["EvidenceChunk", "EvidenceBlock", "retrieve_evidence"]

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
# Public API
# ---------------------------------------------------------------------------


def _read_manifest_model(index_dir: Path) -> str | None:
    """Read embedding model name from version_manifest.json sidecar."""
    manifest = index_dir / "version_manifest.json"
    if not manifest.exists():
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        return data.get("model_name_used") or data.get("embedding_model")
    except (json.JSONDecodeError, OSError):
        return None


def retrieve_evidence(
    query: str,
    index_dir: str | Path,
    *,
    top_k: int = 5,
    model_name: str | None = None,
    index_filename: str = "clean.faiss",
    meta_filename: str = "clean_meta.json",
) -> EvidenceBlock:
    """Embed *query*, search FAISS, return :class:`EvidenceBlock`.

    Args:
        query: User question (post-PHI-gate).
        index_dir: Directory containing FAISS index + sidecar metadata.
                   Must NOT be under data/raw/ or data/keyvault/.
        top_k: Number of chunks to retrieve.
        model_name: Sentence-transformer model.  When *None* (default) the
                    model is auto-detected from ``version_manifest.json``
                    inside *index_dir*, guaranteeing query embeddings match
                    the index.
        index_filename: FAISS index filename.
        meta_filename: Sidecar metadata filename.

    Returns:
        :class:`EvidenceBlock` with ranked evidence chunks.

    Raises:
        ZoneViolationError: if *index_dir* is raw or keyvault.
        FileNotFoundError: if index or metadata file is missing.
    """
    index_dir = Path(index_dir)
    assert_not_raw(index_dir)
    assert_not_keyvault(index_dir)

    idx_path = index_dir / index_filename
    meta_path = index_dir / meta_filename
    if not idx_path.exists():
        raise FileNotFoundError(f"FAISS index not found: {idx_path}")
    if not meta_path.exists():
        raise FileNotFoundError(f"Metadata not found: {meta_path}")

    # Auto-detect model from sidecar manifest (matches whatever was indexed)
    RECOMMENDED_MODEL = "BAAI/bge-m3"
    if model_name is None:
        model_name = _read_manifest_model(index_dir) or RECOMMENDED_MODEL
    if model_name != RECOMMENDED_MODEL:
        logger.warning(
            "Index built with '%s' (not recommended '%s'). "
            "Rebuild with `make gc-indexes && make build-index` for optimal retrieval.",
            model_name,
            RECOMMENDED_MODEL,
        )
    logger.info("Retrieval embedding model: %s", model_name)

    # Lazy imports
    import faiss
    from sentence_transformers import SentenceTransformer

    # Load index + metadata
    index = faiss.read_index(str(idx_path))
    meta: list[dict] = json.loads(meta_path.read_text(encoding="utf-8"))
    logger.info("Loaded FAISS index: %d vectors, metadata: %d entries", index.ntotal, len(meta))

    # Embed query
    model = SentenceTransformer(model_name)
    q_emb = model.encode([query], normalize_embeddings=True).astype(np.float32)

    # Search
    k = min(top_k, index.ntotal)
    scores, ids = index.search(q_emb, k)

    # Assemble evidence chunks
    chunks: list[EvidenceChunk] = []
    for score, vid in zip(scores[0], ids[0]):
        if vid < 0:
            continue  # FAISS returns -1 for missing results
        m = meta[vid]
        chunks.append(
            EvidenceChunk(
                chunk_id=m["chunk_id"],
                text=m.get("text", m.get("text_preview", "")),
                score=float(score),
                source_file=m["source_file"],
                source_type=m["source_type"],
                record_index=m["record_index"],
                chunk_seq=m["chunk_seq"],
                doc_id=m.get("doc_id", ""),
            )
        )

    logger.info("Retrieved %d evidence chunks for query (top_k=%d)", len(chunks), top_k)
    return EvidenceBlock(chunks=tuple(chunks), query=query)
