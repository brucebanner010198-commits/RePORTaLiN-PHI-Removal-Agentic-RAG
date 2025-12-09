"""Hybrid retrieval combining FAISS dense and BM25 sparse search.

This module implements a hybrid retrieval system that combines dense vector
search (FAISS) with sparse keyword search (BM25) using Reciprocal Rank Fusion
(RRF) for optimal retrieval quality.

Architecture:
    The HybridRetriever performs parallel searches on both backends,
    merges results using RRF, and optionally applies Cross-Encoder
    re-ranking for maximum precision.

    Query → [FAISS Search] ─┬─→ [RRF Fusion] → [Cross-Encoder] → Results
           [BM25 Search]  ─┘

Key Features:
    - Parallel dense and sparse retrieval
    - Reciprocal Rank Fusion for score combination
    - Optional Cross-Encoder re-ranking
    - Configurable fusion weights
    - Support for both Global and Session indexes

Reciprocal Rank Fusion (RRF):
    RRF combines multiple ranked lists by summing reciprocal ranks:

    score(d) = Σ 1 / (k + rank_i(d))

    where k is a constant (default 60) that dampens the influence
    of outlier rankings.

Usage:
    >>> from scripts.vector_db.hybrid_retriever import HybridRetriever
    >>> from scripts.vector_db.faiss_backend import FAISSBackend
    >>> from scripts.vector_db.bm25_backend import BM25Backend
    >>>
    >>> faiss = FAISSBackend()
    >>> bm25 = BM25Backend()
    >>> retriever = HybridRetriever(faiss_backend=faiss, bm25_backend=bm25)
    >>> results = retriever.search("TB-LAM positive diagnosis", top_k=5)

See Also:
    - scripts/vector_db/faiss_backend.py: Dense vector retrieval
    - scripts/vector_db/bm25_backend.py: Sparse keyword retrieval
    - scripts/vector_db/cross_encoder_reranker.py: Re-ranking
    - RePORTaLiN v2.0 Architecture Specification Section 3
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from scripts.vector_db.faiss_backend import FAISSBackend, SearchResult
from scripts.vector_db.bm25_backend import BM25Backend, BM25SearchResult

logger = logging.getLogger(__name__)

__all__ = [
    'HybridRetriever',
    'HybridSearchResult',
    'HybridConfig',
    'ReciprocalRankFusion'
]


@dataclass
class HybridSearchResult:
    """Container for a hybrid search result.

    Attributes:
        id: Unique identifier for the document
        content: Original text content of the document
        score: Combined RRF score
        dense_score: Score from FAISS (if retrieved)
        sparse_score: Score from BM25 (if retrieved)
        metadata: Optional metadata dictionary
        rank: Position in final results (1-indexed)
        source: Which backends found this document ("dense", "sparse", "both")
    """
    id: str
    content: str
    score: float
    dense_score: Optional[float] = None
    sparse_score: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    rank: int = 0
    source: str = "unknown"

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            'id': self.id,
            'content': self.content,
            'score': self.score,
            'dense_score': self.dense_score,
            'sparse_score': self.sparse_score,
            'metadata': self.metadata,
            'rank': self.rank,
            'source': self.source
        }


@dataclass
class HybridConfig:
    """Configuration for hybrid retrieval.

    Attributes:
        rrf_k: RRF constant k (default 60, standard value)
        dense_weight: Weight for dense retrieval scores (0-1)
        sparse_weight: Weight for sparse retrieval scores (0-1)
        retrieval_multiplier: Multiplier for initial retrieval (e.g., 3x top_k)
        use_reranker: Whether to apply Cross-Encoder re-ranking
        reranker_model: Cross-Encoder model name
        reranker_top_k: Number of results to keep after re-ranking
    """
    rrf_k: int = 60
    dense_weight: float = 0.5
    sparse_weight: float = 0.5
    retrieval_multiplier: int = 3
    use_reranker: bool = True
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    reranker_top_k: int = 5


class ReciprocalRankFusion:
    """Reciprocal Rank Fusion algorithm implementation.

    RRF is a simple but effective method for combining multiple ranked lists.
    It assigns scores based on rank position rather than raw scores, making
    it robust to different score distributions across retrieval methods.

    Formula:
        RRF_score(d) = Σ (weight_i / (k + rank_i(d)))

    Attributes:
        k: RRF constant (default 60)

    Example:
        >>> rrf = ReciprocalRankFusion(k=60)
        >>> dense_results = [("doc1", 0.95), ("doc2", 0.85)]  # (id, score)
        >>> sparse_results = [("doc2", 5.2), ("doc3", 3.1)]
        >>> fused = rrf.fuse(
        ...     [dense_results, sparse_results],
        ...     weights=[0.5, 0.5]
        ... )
    """

    def __init__(self, k: int = 60):
        """Initialize RRF.

        Args:
            k: RRF constant. Higher values give more weight to lower-ranked
               documents. Standard value is 60.
        """
        self.k = k

    def fuse(
        self,
        ranked_lists: List[List[Tuple[str, float]]],
        weights: Optional[List[float]] = None
    ) -> List[Tuple[str, float]]:
        """Fuse multiple ranked lists using RRF.

        Args:
            ranked_lists: List of ranked lists, each containing (id, score) tuples
                         sorted by relevance (highest first)
            weights: Optional weights for each list (must sum to 1)

        Returns:
            Fused list of (id, score) tuples sorted by RRF score
        """
        if not ranked_lists:
            return []

        # Default equal weights
        if weights is None:
            weights = [1.0 / len(ranked_lists)] * len(ranked_lists)

        # Normalize weights
        total_weight = sum(weights)
        weights = [w / total_weight for w in weights]

        # Calculate RRF scores
        rrf_scores: Dict[str, float] = {}

        for list_idx, ranked_list in enumerate(ranked_lists):
            weight = weights[list_idx]

            for rank, (doc_id, _score) in enumerate(ranked_list, start=1):
                rrf_contribution = weight / (self.k + rank)

                if doc_id in rrf_scores:
                    rrf_scores[doc_id] += rrf_contribution
                else:
                    rrf_scores[doc_id] = rrf_contribution

        # Sort by RRF score
        sorted_results = sorted(
            rrf_scores.items(),
            key=lambda x: x[1],
            reverse=True
        )

        return sorted_results


class HybridRetriever:
    """Hybrid retriever combining FAISS and BM25 search.

    This class orchestrates parallel retrieval from dense (FAISS) and
    sparse (BM25) backends, combines results using Reciprocal Rank Fusion,
    and optionally applies Cross-Encoder re-ranking.

    Workflow:
        1. Query is sent to both FAISS and BM25 backends in parallel
        2. Results are merged using Reciprocal Rank Fusion
        3. (Optional) Cross-Encoder re-ranks top candidates
        4. Final results are returned

    Attributes:
        faiss_backend: FAISS dense retrieval backend
        bm25_backend: BM25 sparse retrieval backend
        config: HybridConfig settings
        rrf: ReciprocalRankFusion instance
        reranker: Optional CrossEncoderReranker instance

    Example:
        >>> from scripts.vector_db.faiss_backend import FAISSBackend
        >>> from scripts.vector_db.bm25_backend import BM25Backend
        >>>
        >>> # Initialize backends with same documents
        >>> faiss = FAISSBackend(embedding_model="BAAI/bge-m3")
        >>> bm25 = BM25Backend(tokenizer="medical")
        >>>
        >>> docs = ["Patient TB-LAM+", "IGRA test negative"]
        >>> ids = ["doc1", "doc2"]
        >>> faiss.add_documents(docs, ids)
        >>> bm25.add_documents(docs, ids)
        >>>
        >>> # Create hybrid retriever
        >>> retriever = HybridRetriever(faiss, bm25)
        >>> results = retriever.search("TB-LAM diagnosis", top_k=5)
    """

    def __init__(
        self,
        faiss_backend: FAISSBackend,
        bm25_backend: BM25Backend,
        config: Optional[HybridConfig] = None,
        reranker: Optional[Any] = None  # CrossEncoderReranker
    ):
        """Initialize hybrid retriever.

        Args:
            faiss_backend: Initialized FAISSBackend
            bm25_backend: Initialized BM25Backend
            config: HybridConfig settings
            reranker: Optional CrossEncoderReranker instance
        """
        self.faiss_backend = faiss_backend
        self.bm25_backend = bm25_backend
        self.config = config or HybridConfig()
        self.rrf = ReciprocalRankFusion(k=self.config.rrf_k)
        self._reranker = reranker

        # Lazy load reranker if needed
        self._reranker_loaded = reranker is not None

    @property
    def reranker(self):
        """Lazy-load Cross-Encoder reranker."""
        if not self.config.use_reranker:
            return None

        if not self._reranker_loaded:
            try:
                from scripts.vector_db.cross_encoder_reranker import CrossEncoderReranker
                self._reranker = CrossEncoderReranker(
                    model_name=self.config.reranker_model
                )
                self._reranker_loaded = True
                logger.info(f"Loaded reranker: {self.config.reranker_model}")
            except ImportError as e:
                logger.warning(f"Could not load reranker: {e}")
                self._reranker = None
                self._reranker_loaded = True

        return self._reranker

    def search(
        self,
        query: str,
        top_k: int = 10,
        use_dense: bool = True,
        use_sparse: bool = True,
        use_reranker: Optional[bool] = None,
        filters: Optional[Dict[str, Any]] = None
    ) -> List[HybridSearchResult]:
        """Search using hybrid retrieval.

        Args:
            query: Query text string
            top_k: Maximum number of final results
            use_dense: Whether to include FAISS results
            use_sparse: Whether to include BM25 results
            use_reranker: Override config.use_reranker
            filters: Metadata filters for FAISS backend

        Returns:
            List of HybridSearchResult sorted by relevance
        """
        if not use_dense and not use_sparse:
            logger.warning("Both dense and sparse search disabled")
            return []

        # Calculate retrieval count (get more for fusion)
        retrieval_k = top_k * self.config.retrieval_multiplier

        # Collect results from each backend
        dense_results: List[SearchResult] = []
        sparse_results: List[BM25SearchResult] = []

        if use_dense:
            logger.debug(f"FAISS search: '{query[:50]}...' top_k={retrieval_k}")
            dense_results = self.faiss_backend.search(
                query,
                top_k=retrieval_k,
                filters=filters
            )

        if use_sparse:
            logger.debug(f"BM25 search: '{query[:50]}...' top_k={retrieval_k}")
            sparse_results = self.bm25_backend.search(
                query,
                top_k=retrieval_k
            )

        # Convert to ranked lists for RRF
        dense_ranked = [(r.id, r.score) for r in dense_results]
        sparse_ranked = [(r.id, r.score) for r in sparse_results]

        # Determine weights
        weights = []
        ranked_lists = []

        if dense_ranked:
            ranked_lists.append(dense_ranked)
            weights.append(self.config.dense_weight)

        if sparse_ranked:
            ranked_lists.append(sparse_ranked)
            weights.append(self.config.sparse_weight)

        if not ranked_lists:
            return []

        # Apply RRF
        fused = self.rrf.fuse(ranked_lists, weights)

        # Build result objects with full document info
        results = self._build_results(
            fused,
            dense_results,
            sparse_results,
            top_k if not (use_reranker if use_reranker is not None else self.config.use_reranker) else retrieval_k
        )

        # Apply re-ranking if enabled
        should_rerank = use_reranker if use_reranker is not None else self.config.use_reranker

        if should_rerank and self.reranker and len(results) > 1:
            logger.debug(f"Re-ranking {len(results)} results")
            results = self._apply_reranking(query, results, top_k)

        # Final top_k
        results = results[:top_k]

        # Update ranks
        for i, result in enumerate(results, start=1):
            result.rank = i

        return results

    def _build_results(
        self,
        fused: List[Tuple[str, float]],
        dense_results: List[SearchResult],
        sparse_results: List[BM25SearchResult],
        limit: int
    ) -> List[HybridSearchResult]:
        """Build HybridSearchResult objects from fused scores.

        Args:
            fused: RRF-fused (id, score) list
            dense_results: Original FAISS results
            sparse_results: Original BM25 results
            limit: Maximum results to build

        Returns:
            List of HybridSearchResult
        """
        # Build lookup tables
        dense_lookup = {r.id: r for r in dense_results}
        sparse_lookup = {r.id: r for r in sparse_results}

        results = []
        for doc_id, rrf_score in fused[:limit]:
            dense_result = dense_lookup.get(doc_id)
            sparse_result = sparse_lookup.get(doc_id)

            # Get content and metadata from whichever backend has it
            if dense_result:
                content = dense_result.content
                metadata = dense_result.metadata
            elif sparse_result:
                content = sparse_result.content
                metadata = sparse_result.metadata
            else:
                continue  # Skip if we can't find the document

            # Determine source
            if dense_result and sparse_result:
                source = "both"
            elif dense_result:
                source = "dense"
            else:
                source = "sparse"

            results.append(HybridSearchResult(
                id=doc_id,
                content=content,
                score=rrf_score,
                dense_score=dense_result.score if dense_result else None,
                sparse_score=sparse_result.score if sparse_result else None,
                metadata=metadata,
                source=source
            ))

        return results

    def _apply_reranking(
        self,
        query: str,
        results: List[HybridSearchResult],
        top_k: int
    ) -> List[HybridSearchResult]:
        """Apply Cross-Encoder re-ranking to results.

        Args:
            query: Original query
            results: Current results to re-rank
            top_k: Final number of results

        Returns:
            Re-ranked results
        """
        if not self.reranker:
            return results

        # Prepare documents for reranker
        documents = [r.content for r in results]
        doc_ids = [r.id for r in results]

        # Get reranked scores
        try:
            reranked_scores = self.reranker.rerank(query, documents)

            # Sort by reranked score
            scored_results = list(zip(results, reranked_scores))
            scored_results.sort(key=lambda x: x[1], reverse=True)

            # Update scores and return top_k
            reranked = []
            for result, new_score in scored_results[:top_k]:
                result.score = new_score
                reranked.append(result)

            return reranked

        except Exception as e:
            logger.error(f"Re-ranking failed: {e}")
            return results[:top_k]

    def search_dense_only(
        self,
        query: str,
        top_k: int = 10,
        filters: Optional[Dict[str, Any]] = None
    ) -> List[HybridSearchResult]:
        """Search using only dense (FAISS) retrieval.

        Args:
            query: Query text
            top_k: Number of results
            filters: Metadata filters

        Returns:
            List of HybridSearchResult
        """
        return self.search(
            query,
            top_k=top_k,
            use_dense=True,
            use_sparse=False,
            use_reranker=False,
            filters=filters
        )

    def search_sparse_only(
        self,
        query: str,
        top_k: int = 10
    ) -> List[HybridSearchResult]:
        """Search using only sparse (BM25) retrieval.

        Args:
            query: Query text
            top_k: Number of results

        Returns:
            List of HybridSearchResult
        """
        return self.search(
            query,
            top_k=top_k,
            use_dense=False,
            use_sparse=True,
            use_reranker=False
        )

    def get_stats(self) -> Dict[str, Any]:
        """Get retriever statistics.

        Returns:
            Dictionary with retriever stats
        """
        return {
            'faiss_stats': self.faiss_backend.get_stats(),
            'bm25_stats': self.bm25_backend.get_stats(),
            'config': {
                'rrf_k': self.config.rrf_k,
                'dense_weight': self.config.dense_weight,
                'sparse_weight': self.config.sparse_weight,
                'use_reranker': self.config.use_reranker,
                'reranker_model': self.config.reranker_model
            },
            'reranker_loaded': self._reranker is not None
        }


def create_hybrid_retriever(
    faiss_index_path: Optional[str] = None,
    bm25_index_path: Optional[str] = None,
    embedding_model: str = "BAAI/bge-m3",
    use_reranker: bool = True
) -> HybridRetriever:
    """Create a hybrid retriever with default configuration.

    Args:
        faiss_index_path: Path to existing FAISS index
        bm25_index_path: Path to existing BM25 index
        embedding_model: Embedding model for FAISS
        use_reranker: Whether to enable Cross-Encoder re-ranking

    Returns:
        Configured HybridRetriever
    """
    from scripts.vector_db.faiss_backend import create_faiss_backend
    from scripts.vector_db.bm25_backend import create_bm25_backend

    faiss = create_faiss_backend(
        embedding_model=embedding_model,
        index_path=faiss_index_path
    )

    bm25 = create_bm25_backend(
        tokenizer="medical",
        index_path=bm25_index_path
    )

    config = HybridConfig(use_reranker=use_reranker)

    return HybridRetriever(
        faiss_backend=faiss,
        bm25_backend=bm25,
        config=config
    )
