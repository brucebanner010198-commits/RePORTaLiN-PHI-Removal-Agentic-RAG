"""Build a file-based FAISS index from CLEAN JSONL chunks.

Phase 5 (Indexing pipeline, §5.2):
  * Embed chunks via sentence-transformers (default: all-MiniLM-L6-v2).
  * Write FAISS IndexFlatIP to ``data/index/{study}/clean.faiss``.
  * Write sidecar metadata (chunk_id → provenance) to ``clean_meta.json``.
  * Hard-fail if any input path touches data/raw/ or data/keyvault/.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from scripts.security.zone_guard import assert_not_raw, assert_not_keyvault
from scripts.vector_db.clean_chunker import Chunk

__all__ = ["IndexResult", "build_faiss_index"]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------

@dataclass
class IndexResult:
    """Outcome of a FAISS indexing run."""

    index_path: str
    meta_path: str
    num_chunks: int
    embedding_dim: int
    model_name: str


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_faiss_index(
    chunks: Sequence[Chunk],
    index_dir: str | Path,
    *,
    model_name: str = "all-MiniLM-L6-v2",
    batch_size: int = 64,
    normalize: bool = True,
    index_filename: str = "clean.faiss",
    meta_filename: str = "clean_meta.json",
) -> IndexResult:
    """Embed *chunks* and persist a FAISS flat-IP index + sidecar metadata.

    Args:
        chunks: Sequence of :class:`Chunk` objects (from ``chunk_clean_jsonl``).
        index_dir: Output directory for FAISS artifacts.  Must NOT be under
                   ``data/raw/`` or ``data/keyvault/``.
        model_name: Sentence-transformer model identifier.
        batch_size: Encoding batch size.
        normalize: L2-normalize embeddings (enables cosine via inner-product).
        index_filename: Name of the FAISS index file.
        meta_filename: Name of the sidecar metadata JSON file.

    Returns:
        :class:`IndexResult` with paths and statistics.

    Raises:
        ZoneViolationError: if *index_dir* is under raw or keyvault zones.
        ValueError: if *chunks* is empty.
        ImportError: if ``faiss`` is not installed.
    """
    # ── Zone guardrails ──
    index_dir = Path(index_dir)
    assert_not_raw(index_dir)
    assert_not_keyvault(index_dir)

    if not chunks:
        raise ValueError("Cannot build index from zero chunks.")

    # ── Lazy import heavy deps ──
    try:
        import faiss
    except ImportError as exc:
        raise ImportError(
            "faiss-cpu (or faiss-gpu) is required for indexing. "
            "Install via: pip install faiss-cpu"
        ) from exc

    from sentence_transformers import SentenceTransformer

    # ── Embed ──
    logger.info("Loading embedding model: %s", model_name)
    model = SentenceTransformer(model_name)
    texts = [c.text for c in chunks]

    logger.info("Encoding %d chunks (batch_size=%d)…", len(texts), batch_size)
    embeddings: np.ndarray = model.encode(
        texts,
        batch_size=batch_size,
        show_progress_bar=False,
        normalize_embeddings=normalize,
    )
    if embeddings.ndim == 1:
        embeddings = embeddings.reshape(1, -1)

    dim = embeddings.shape[1]
    logger.info("Embedding dimension: %d", dim)

    # ── Build FAISS index ──
    index = faiss.IndexFlatIP(dim)
    index.add(embeddings.astype(np.float32))
    logger.info("FAISS index built: %d vectors", index.ntotal)

    # ── Persist ──
    index_dir.mkdir(parents=True, exist_ok=True)
    idx_path = index_dir / index_filename
    meta_path = index_dir / meta_filename

    faiss.write_index(index, str(idx_path))
    logger.info("Index written → %s", idx_path)

    # Sidecar metadata: ordered list aligned with FAISS vector IDs
    meta: list[dict] = []
    for i, c in enumerate(chunks):
        meta.append(
            {
                "vector_id": i,
                "chunk_id": c.chunk_id,
                "source_file": c.source_file,
                "record_index": c.record_index,
                "source_type": c.source_type,
                "chunk_seq": c.chunk_seq,
                "doc_id": c.doc_id,
                "text_preview": c.text[:120],
            }
        )
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Metadata written → %s (%d entries)", meta_path, len(meta))

    return IndexResult(
        index_path=str(idx_path),
        meta_path=str(meta_path),
        num_chunks=len(chunks),
        embedding_dim=dim,
        model_name=model_name,
    )
