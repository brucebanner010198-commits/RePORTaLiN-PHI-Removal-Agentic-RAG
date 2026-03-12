"""Build a file-based FAISS index from CLEAN JSONL chunks.

Phase 5 (Indexing pipeline, §5.2):
  * Embed chunks via sentence-transformers (default: BAAI/bge-m3, 1024-dim).
  * Write FAISS IndexFlatIP to ``output/index/{study}/clean.faiss``.
  * Write sidecar metadata (chunk_id → provenance) to ``clean_meta.json``.
  * Hard-fail if any input path touches data/raw/ or output/keyvault/.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from scripts.security.zone_guard import assert_not_keyvault, assert_not_raw
from scripts.utils import logging_system as log
from scripts.vector_db.clean_chunker import Chunk

__all__ = ["IndexResult", "build_faiss_index"]

logger = log.get_logger(__name__)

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
    model_name: str = "BAAI/bge-m3",
    batch_size: int = 64,
    normalize: bool = True,
    index_filename: str = "clean.faiss",
    meta_filename: str = "clean_meta.json",
) -> IndexResult:
    """Embed *chunks* and persist a FAISS flat-IP index + sidecar metadata.

    Uses **streaming batched encoding** to avoid OOM on large chunk counts.
    Embeddings are accumulated in a pre-allocated numpy array rather than
    held entirely in sentence-transformers' internal buffer.

    Args:
        chunks: Sequence of :class:`Chunk` objects (from ``chunk_clean_jsonl``).
        index_dir: Output directory for FAISS artifacts.  Must NOT be under
                   ``data/raw/`` or ``output/keyvault/``.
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
            "faiss-cpu (or faiss-gpu) is required for indexing. Install via: pip install faiss-cpu"
        ) from exc

    from sentence_transformers import SentenceTransformer

    # ── Embed in streaming batches ──
    logger.info("Loading embedding model: %s", model_name)
    model = SentenceTransformer(model_name)
    texts = [c.text for c in chunks]
    n = len(texts)

    # Probe dimension with a single-item encode
    probe = model.encode(["probe"], normalize_embeddings=normalize)
    dim = probe.shape[1]
    logger.info("Embedding dimension: %d, total chunks: %d", dim, n)

    # Pre-allocate output array
    embeddings = np.empty((n, dim), dtype=np.float32)

    # Encode in batches to keep peak memory bounded
    logger.info("Encoding %d chunks in batches of %d…", n, batch_size)
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        batch_emb = model.encode(
            texts[start:end],
            batch_size=batch_size,
            show_progress_bar=False,
            normalize_embeddings=normalize,
        )
        embeddings[start:end] = batch_emb.astype(np.float32)
        if (start // batch_size) % 50 == 0:
            logger.info("  encoded %d / %d", end, n)

    logger.info("Encoding complete: %d vectors", n)

    # ── Build FAISS index ──
    index = faiss.IndexFlatIP(dim)
    index.add(embeddings)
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
                "text": c.text,
            }
        )
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Metadata written → %s (%d entries)", meta_path, len(meta))

    # ── Version manifest (ties artifacts to schema/model versions) ──
    try:
        from scripts.artifact_versions import VERSIONS

        manifest = {
            "embedding_model": VERSIONS["embedding_model"],
            "faiss_index_format": VERSIONS["faiss_index_format"],
            "chunking_strategy": VERSIONS["chunking_strategy"],
            "model_name_used": model_name,
            "num_chunks": len(chunks),
            "embedding_dim": dim,
        }
        manifest_path = index_dir / "version_manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        logger.info("Version manifest written → %s", manifest_path)
    except ImportError:
        logger.debug("config.artifact_versions not available; skipping manifest.")

    return IndexResult(
        index_path=str(idx_path),
        meta_path=str(meta_path),
        num_chunks=len(chunks),
        embedding_dim=dim,
        model_name=model_name,
    )
