"""Cross-Encoder re-ranking for precision improvement in RePORTaLiN v2.0.

This module provides Cross-Encoder based re-ranking to improve the precision
of retrieved documents. Cross-Encoders jointly encode query-document pairs,
providing more accurate relevance scores than bi-encoder approaches.

Architecture:
    Cross-Encoders process query and document together through a transformer,
    producing a single relevance score. This is more accurate than bi-encoders
    (like FAISS) but more computationally expensive, hence used only for
    re-ranking top candidates.

    Query + Document → [Cross-Encoder] → Relevance Score (0-1)

Key Features:
    - High-precision relevance scoring
    - Batch processing for efficiency
    - Configurable score thresholds
    - Support for multiple Cross-Encoder models
    - Integration with HybridRetriever
    - Medical/clinical domain optimization with BGE reranker

Recommended Models:
    - BAAI/bge-reranker-v2-m3: Best for medical/clinical data (default)
    - cross-encoder/ms-marco-MiniLM-L-6-v2: Fast, good quality
    - cross-encoder/ms-marco-MiniLM-L-12-v2: Better quality, slower
    - BAAI/bge-reranker-large: High accuracy, larger model

Model Selection for Clinical Data:
    The BAAI/bge-reranker-v2-m3 model is recommended for medical/clinical data
    because it:
    - Has multilingual support for diverse clinical terminology
    - Better handles domain-specific vocabulary (ICD codes, drug names)
    - Provides improved accuracy on scientific/technical text
    - Supports longer context (up to 8192 tokens)

Usage:
    >>> from scripts.vector_db.cross_encoder_reranker import CrossEncoderReranker
    >>> reranker = CrossEncoderReranker()
    >>> scores = reranker.rerank(
    ...     query="TB diagnosis criteria",
    ...     documents=["Patient TB-LAM+", "Normal chest X-ray"]
    ... )
    >>> print(scores)  # [0.92, 0.15]

See Also:
    - scripts/vector_db/hybrid_retriever.py: Uses this for final re-ranking
    - scripts/vector_db/hyde_expansion.py: Query expansion with HyDE
    - RePORTaLiN v2.0 Architecture Specification Section 3.2
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, Union

try:
    from sentence_transformers import CrossEncoder
    CROSSENCODER_AVAILABLE = True
except ImportError:
    CROSSENCODER_AVAILABLE = False
    CrossEncoder = None

logger = logging.getLogger(__name__)

__all__ = ['CrossEncoderReranker', 'RerankerConfig', 'RerankResult']


@dataclass
class RerankerConfig:
    """Configuration for Cross-Encoder reranker.

    Attributes:
        model_name: HuggingFace model name or local path
        max_length: Maximum sequence length for encoding
        batch_size: Batch size for scoring
        device: Device for inference ("cpu", "cuda", "mps", or None for auto)
        show_progress: Whether to show progress bar during scoring
    """
    model_name: str = "BAAI/bge-reranker-v2-m3"
    max_length: int = 8192  # BGE reranker supports longer context
    batch_size: int = 32
    device: Optional[str] = None
    show_progress: bool = False


@dataclass
class RerankResult:
    """Container for a re-ranked document result.

    Attributes:
        id: Document identifier (if provided)
        content: Document text
        score: Cross-Encoder relevance score (typically 0-1 after sigmoid)
        original_rank: Position before re-ranking
        new_rank: Position after re-ranking
    """
    id: Optional[str]
    content: str
    score: float
    original_rank: int
    new_rank: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            'id': self.id,
            'content': self.content,
            'score': self.score,
            'original_rank': self.original_rank,
            'new_rank': self.new_rank
        }


class CrossEncoderReranker:
    """Cross-Encoder based document re-ranker.

    This class provides high-precision re-ranking of retrieved documents
    using Cross-Encoder models. It's designed to work as the final
    precision-boosting stage in the retrieval pipeline.

    The Cross-Encoder jointly encodes query and document, allowing it to
    capture fine-grained semantic relationships that bi-encoders miss.
    However, this comes at the cost of not being able to pre-compute
    document embeddings.

    Attributes:
        config: RerankerConfig instance
        model: CrossEncoder model instance

    Example:
        >>> reranker = CrossEncoderReranker()
        >>>
        >>> # Simple scoring
        >>> scores = reranker.rerank(
        ...     query="What are the symptoms of TB?",
        ...     documents=[
        ...         "TB symptoms include cough, fever, and weight loss.",
        ...         "The weather forecast shows rain tomorrow."
        ...     ]
        ... )
        >>> print(scores)  # [0.95, 0.02]
        >>>
        >>> # Full re-ranking with results
        >>> results = reranker.rerank_with_details(
        ...     query="TB diagnosis",
        ...     documents=["doc1", "doc2"],
        ...     ids=["id1", "id2"],
        ...     top_k=5
        ... )
    """

    # Recommended models with their characteristics
    RECOMMENDED_MODELS = {
        'fast': 'cross-encoder/ms-marco-MiniLM-L-6-v2',
        'balanced': 'BAAI/bge-reranker-v2-m3',
        'accurate': 'BAAI/bge-reranker-large',
        'medical': 'BAAI/bge-reranker-v2-m3',  # Best for clinical/medical data
    }

    def __init__(
        self,
        config: Optional[RerankerConfig] = None,
        model_name: Optional[str] = None,
        device: Optional[str] = None
    ):
        """Initialize Cross-Encoder reranker.

        Args:
            config: RerankerConfig instance (takes precedence)
            model_name: Model name or "fast"/"balanced"/"accurate"
            device: Device for inference

        Raises:
            ImportError: If sentence-transformers is not installed
        """
        if not CROSSENCODER_AVAILABLE:
            raise ImportError(
                "sentence-transformers is required for CrossEncoderReranker. "
                "Install with: pip install sentence-transformers"
            )

        # Resolve model name shortcuts
        if model_name and model_name in self.RECOMMENDED_MODELS:
            model_name = self.RECOMMENDED_MODELS[model_name]

        # Build config
        if config is None:
            config = RerankerConfig(
                model_name=model_name or "BAAI/bge-reranker-v2-m3",
                device=device
            )

        self.config = config
        self._model: Optional[CrossEncoder] = None

    @property
    def model(self) -> CrossEncoder:
        """Lazy-load the Cross-Encoder model."""
        if self._model is None:
            logger.info(f"Loading Cross-Encoder: {self.config.model_name}")
            self._model = CrossEncoder(
                self.config.model_name,
                max_length=self.config.max_length,
                device=self.config.device
            )
        return self._model

    def rerank(
        self,
        query: str,
        documents: List[str],
        return_sorted: bool = False
    ) -> Union[List[float], List[Tuple[int, float]]]:
        """Score documents for relevance to query.

        Args:
            query: Query text
            documents: List of document texts to score
            return_sorted: If True, return (original_idx, score) sorted by score

        Returns:
            List of relevance scores in document order, or
            List of (original_idx, score) tuples sorted by score if return_sorted
        """
        if not documents:
            return []

        # Create query-document pairs
        pairs = [[query, doc] for doc in documents]

        # Score all pairs
        scores = self.model.predict(
            pairs,
            batch_size=self.config.batch_size,
            show_progress_bar=self.config.show_progress
        )

        # Convert to Python floats
        scores = [float(s) for s in scores]

        if return_sorted:
            # Return sorted (idx, score) tuples
            indexed_scores = list(enumerate(scores))
            indexed_scores.sort(key=lambda x: x[1], reverse=True)
            return indexed_scores

        return scores

    def rerank_with_details(
        self,
        query: str,
        documents: List[str],
        ids: Optional[List[str]] = None,
        top_k: Optional[int] = None,
        score_threshold: Optional[float] = None
    ) -> List[RerankResult]:
        """Re-rank documents and return detailed results.

        Args:
            query: Query text
            documents: List of document texts
            ids: Optional document identifiers
            top_k: Maximum number of results to return
            score_threshold: Minimum score threshold

        Returns:
            List of RerankResult sorted by relevance
        """
        if not documents:
            return []

        # Generate IDs if not provided
        if ids is None:
            ids = [str(i) for i in range(len(documents))]

        # Score documents
        scores = self.rerank(query, documents, return_sorted=False)

        # Build result objects
        results = []
        for i, (doc_id, content, score) in enumerate(zip(ids, documents, scores), start=1):
            results.append(RerankResult(
                id=doc_id,
                content=content,
                score=score,
                original_rank=i
            ))

        # Sort by score
        results.sort(key=lambda r: r.score, reverse=True)

        # Apply filters
        if score_threshold is not None:
            results = [r for r in results if r.score >= score_threshold]

        if top_k is not None:
            results = results[:top_k]

        # Update new ranks
        for new_rank, result in enumerate(results, start=1):
            result.new_rank = new_rank

        return results

    def get_best(
        self,
        query: str,
        documents: List[str],
        ids: Optional[List[str]] = None
    ) -> Optional[RerankResult]:
        """Get the single most relevant document.

        Args:
            query: Query text
            documents: List of document texts
            ids: Optional document identifiers

        Returns:
            RerankResult for most relevant document, or None if empty
        """
        results = self.rerank_with_details(
            query,
            documents,
            ids=ids,
            top_k=1
        )
        return results[0] if results else None

    def batch_rerank(
        self,
        queries: List[str],
        documents_per_query: List[List[str]]
    ) -> List[List[float]]:
        """Batch re-rank multiple queries.

        More efficient than calling rerank() multiple times when
        processing multiple queries.

        Args:
            queries: List of query texts
            documents_per_query: List of document lists (one per query)

        Returns:
            List of score lists (one per query)
        """
        if len(queries) != len(documents_per_query):
            raise ValueError("Number of queries must match number of document lists")

        # Build all pairs
        all_pairs = []
        pair_counts = []

        for query, docs in zip(queries, documents_per_query):
            pairs = [[query, doc] for doc in docs]
            all_pairs.extend(pairs)
            pair_counts.append(len(docs))

        if not all_pairs:
            return [[] for _ in queries]

        # Score all at once
        all_scores = self.model.predict(
            all_pairs,
            batch_size=self.config.batch_size,
            show_progress_bar=self.config.show_progress
        )

        # Split back into per-query scores
        results = []
        offset = 0
        for count in pair_counts:
            query_scores = [float(s) for s in all_scores[offset:offset + count]]
            results.append(query_scores)
            offset += count

        return results

    def get_stats(self) -> Dict[str, Any]:
        """Get reranker statistics.

        Returns:
            Dictionary with model info
        """
        return {
            'model_name': self.config.model_name,
            'max_length': self.config.max_length,
            'batch_size': self.config.batch_size,
            'device': str(self.model.device) if self._model else self.config.device,
            'model_loaded': self._model is not None
        }


def create_reranker(
    quality: str = "balanced",
    device: Optional[str] = None
) -> CrossEncoderReranker:
    """Create a Cross-Encoder reranker with preset quality level.

    Args:
        quality: Quality level ("fast", "balanced", "accurate", "medical")
        device: Device for inference

    Returns:
        Configured CrossEncoderReranker
    """
    models = {
        'fast': 'cross-encoder/ms-marco-MiniLM-L-6-v2',
        'balanced': 'BAAI/bge-reranker-v2-m3',
        'accurate': 'BAAI/bge-reranker-large',
        'medical': 'BAAI/bge-reranker-v2-m3',  # Best for clinical/medical data
    }

    model_name = models.get(quality, models['balanced'])

    # Use longer max_length for BGE models
    max_length = 8192 if 'bge-reranker' in model_name else 512

    config = RerankerConfig(model_name=model_name, max_length=max_length, device=device)

    return CrossEncoderReranker(config=config)
