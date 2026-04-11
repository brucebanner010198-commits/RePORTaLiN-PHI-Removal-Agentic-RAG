"""Hybrid retriever for RePORTaLiN — FAISS (dense, MMR) + BM25 (sparse).

The retriever loads indices built by scripts.vector_db.indexer and
returns ranked evidence chunks for the agent graph.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
from langchain_core.documents import Document

import config
from scripts.security.secure_env import assert_output_zone
from scripts.vector_db.indexer import load_index

logger = logging.getLogger(__name__)


def _bm25_retrieve(
    query: str,
    bm25: Any,
    corpus: list[str],
    k: int,
) -> list[Document]:
    """Retrieve top-k documents using BM25."""
    tokenized_query = query.lower().split()
    scores = bm25.get_scores(tokenized_query)
    top_indices = np.argsort(scores)[::-1][:k]

    results: list[Document] = [
        Document(
            page_content=corpus[idx],
            metadata={"retriever": "bm25", "score": float(scores[idx])},
        )
        for idx in top_indices
        if scores[idx] > 0
    ]
    return results


def retrieve_evidence(
    query: str,
    *,
    k: int | None = None,
    vector_db_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Retrieve evidence chunks using hybrid FAISS + BM25 retrieval.

    Args:
        query: The search query.
        k: Number of evidence chunks to return (default: config.AGENT_EVIDENCE_CHUNKS).
        vector_db_dir: Index directory (default: config.VECTOR_DB_DIR).

    Returns:
        List of evidence dicts with 'content', 'metadata', and 'score' keys.
    """
    db_path = Path(vector_db_dir or config.VECTOR_DB_DIR).resolve()
    assert_output_zone(db_path)
    num_results = k or config.AGENT_EVIDENCE_CHUNKS

    try:
        faiss_store, bm25, corpus = load_index(db_path)
    except FileNotFoundError:
        logger.error("Index not found at %s — run --build-index first", db_path)
        return []

    # FAISS MMR retrieval (diversity-aware)
    faiss_k = int(num_results * config.FAISS_WEIGHT * 2)
    faiss_docs = faiss_store.max_marginal_relevance_search(
        query,
        k=faiss_k,
        fetch_k=faiss_k * 3,
    )
    for doc in faiss_docs:
        doc.metadata["retriever"] = "faiss"

    # BM25 retrieval
    bm25_k = int(num_results * config.BM25_WEIGHT * 2)
    bm25_docs = _bm25_retrieve(query, bm25, corpus, k=bm25_k)

    # Merge and deduplicate (prefer FAISS for ties)
    seen_content: set[str] = set()
    merged: list[Document] = []

    for doc in faiss_docs + bm25_docs:
        content_key = doc.page_content[:200]
        if content_key not in seen_content:
            seen_content.add(content_key)
            merged.append(doc)

    # Truncate to requested k
    merged = merged[:num_results]

    evidence = [
        {
            "content": doc.page_content,
            "metadata": doc.metadata,
            "score": doc.metadata.get("score", 0.0),
        }
        for doc in merged
    ]

    logger.info("Retrieved %d evidence chunks for query: %.60s...", len(evidence), query)
    return evidence
