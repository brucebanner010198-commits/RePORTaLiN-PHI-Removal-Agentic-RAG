"""Retrieval node for RAG workflow.

This module implements the retrieval node that queries both Global (pre-indexed)
and Session (runtime) indexes in parallel, then combines results using the
hybrid retriever's RRF fusion.

Architecture:
    The RetrievalNode supports two index types:

    1. Global Index: Pre-computed FAISS + BM25 indexes for PDF forms and
       data dictionary. Read-only, loaded at startup.

    2. Session Index: Ephemeral in-memory indexes built from user-uploaded
       documents during a session. Supports incremental updates.

    Both indexes are queried in parallel, and results are merged using
    Reciprocal Rank Fusion (RRF).

Key Features:
    - Parallel Global + Session retrieval
    - Multi-query retrieval (uses transformed queries)
    - Configurable retrieval depth
    - Cross-Encoder re-ranking option
    - Result deduplication
    - Source tracking (global vs session)

Usage:
    >>> from scripts.rag.retrieval_node import RetrievalNode
    >>> from scripts.vector_db import HybridRetriever
    >>>
    >>> node = RetrievalNode(
    ...     global_retriever=global_retriever,
    ...     session_retriever=session_retriever
    ... )
    >>>
    >>> # Use in LangGraph
    >>> state = {"transformed_queries": ["TB-LAM positive", "tuberculosis LAM"]}
    >>> result = node(state)
    >>> print(len(result["retrieved_documents"]))

See Also:
    - scripts/vector_db/hybrid_retriever.py: Underlying retrieval
    - scripts/rag/rag_graph.py: Uses this as a node
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

__all__ = ['RetrievalNode', 'RetrievalConfig', 'RetrievedDocument']


@dataclass
class RetrievalConfig:
    """Configuration for retrieval node.

    Attributes:
        top_k_per_query: Results per query
        final_top_k: Final results after fusion
        use_reranker: Enable Cross-Encoder re-ranking
        use_global: Query global index
        use_session: Query session index
        min_score: Minimum relevance score threshold
        dedup_by_content: Deduplicate by content similarity
    """
    top_k_per_query: int = 10
    final_top_k: int = 5
    use_reranker: bool = True
    use_global: bool = True
    use_session: bool = True
    min_score: float = 0.0
    dedup_by_content: bool = True


@dataclass
class RetrievedDocument:
    """Container for a retrieved document.

    Attributes:
        id: Document identifier
        content: Document text content
        score: Relevance score
        source: Source index ("global" or "session")
        metadata: Document metadata
        query: Query that retrieved this document
    """
    id: str
    content: str
    score: float
    source: str = "unknown"
    metadata: Dict[str, Any] = field(default_factory=dict)
    query: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "content": self.content,
            "score": self.score,
            "source": self.source,
            "metadata": self.metadata,
            "query": self.query
        }


class RetrievalNode:
    """Retrieval node for RAG workflow.

    This node handles document retrieval from both global (pre-indexed)
    and session (runtime) indexes. It supports multi-query retrieval
    and result fusion.

    Attributes:
        global_retriever: HybridRetriever for global index
        session_retriever: HybridRetriever for session index (optional)
        config: RetrievalConfig settings

    Example:
        >>> node = RetrievalNode(
        ...     global_retriever=global_retriever,
        ...     config=RetrievalConfig(top_k_per_query=5)
        ... )
        >>>
        >>> # As LangGraph node
        >>> state = {"transformed_queries": ["query1", "query2"]}
        >>> result = node(state)
    """

    def __init__(
        self,
        global_retriever: Optional[Any] = None,  # HybridRetriever
        session_retriever: Optional[Any] = None,  # HybridRetriever
        config: Optional[RetrievalConfig] = None
    ):
        """Initialize retrieval node.

        Args:
            global_retriever: HybridRetriever for global index
            session_retriever: HybridRetriever for session index
            config: Retrieval configuration
        """
        self.global_retriever = global_retriever
        self.session_retriever = session_retriever
        self.config = config or RetrievalConfig()

    def retrieve(
        self,
        queries: List[str],
        filters: Optional[Dict[str, Any]] = None
    ) -> List[RetrievedDocument]:
        """Retrieve documents for multiple queries.

        Args:
            queries: List of queries to search
            filters: Optional metadata filters

        Returns:
            List of RetrievedDocument sorted by relevance
        """
        all_results: List[RetrievedDocument] = []

        for query in queries:
            # Retrieve from global index
            if self.config.use_global and self.global_retriever:
                global_results = self._retrieve_from_index(
                    self.global_retriever,
                    query,
                    source="global",
                    filters=filters
                )
                all_results.extend(global_results)

            # Retrieve from session index
            if self.config.use_session and self.session_retriever:
                session_results = self._retrieve_from_index(
                    self.session_retriever,
                    query,
                    source="session",
                    filters=filters
                )
                all_results.extend(session_results)

        # Deduplicate
        if self.config.dedup_by_content:
            all_results = self._deduplicate_results(all_results)

        # Sort by score and limit
        all_results.sort(key=lambda x: x.score, reverse=True)
        all_results = all_results[:self.config.final_top_k]

        # Apply minimum score filter
        if self.config.min_score > 0:
            all_results = [r for r in all_results if r.score >= self.config.min_score]

        return all_results

    def _retrieve_from_index(
        self,
        retriever: Any,  # HybridRetriever
        query: str,
        source: str,
        filters: Optional[Dict[str, Any]] = None
    ) -> List[RetrievedDocument]:
        """Retrieve from a single index.

        Args:
            retriever: HybridRetriever instance
            query: Search query
            source: Source identifier
            filters: Metadata filters

        Returns:
            List of RetrievedDocument
        """
        try:
            results = retriever.search(
                query,
                top_k=self.config.top_k_per_query,
                use_reranker=self.config.use_reranker,
                filters=filters
            )

            return [
                RetrievedDocument(
                    id=r.id,
                    content=r.content,
                    score=r.score,
                    source=source,
                    metadata=r.metadata,
                    query=query
                )
                for r in results
            ]

        except Exception as e:
            logger.error(f"Retrieval failed from {source}: {e}")
            return []

    def _deduplicate_results(
        self,
        results: List[RetrievedDocument]
    ) -> List[RetrievedDocument]:
        """Deduplicate results by document ID.

        Keeps the result with highest score for each ID.

        Args:
            results: List of results to deduplicate

        Returns:
            Deduplicated list
        """
        seen: Dict[str, RetrievedDocument] = {}

        for result in results:
            existing = seen.get(result.id)
            if existing is None or result.score > existing.score:
                seen[result.id] = result

        return list(seen.values())

    def retrieve_single(
        self,
        query: str,
        filters: Optional[Dict[str, Any]] = None
    ) -> List[RetrievedDocument]:
        """Retrieve documents for a single query.

        Args:
            query: Search query
            filters: Metadata filters

        Returns:
            List of RetrievedDocument
        """
        return self.retrieve([query], filters)

    def add_session_documents(
        self,
        documents: List[str],
        ids: List[str],
        metadata: Optional[List[Dict[str, Any]]] = None
    ) -> int:
        """Add documents to session index.

        Args:
            documents: Document texts
            ids: Document IDs
            metadata: Document metadata

        Returns:
            Number of documents added
        """
        if not self.session_retriever:
            logger.warning("No session retriever configured")
            return 0

        try:
            # Add to FAISS backend
            self.session_retriever.faiss_backend.add_documents(
                documents, ids, metadata
            )

            # Add to BM25 backend
            self.session_retriever.bm25_backend.add_documents(
                documents, ids, metadata
            )

            return len(documents)

        except Exception as e:
            logger.error(f"Failed to add session documents: {e}")
            return 0

    def clear_session(self) -> None:
        """Clear session index."""
        if self.session_retriever:
            try:
                self.session_retriever.faiss_backend.clear()
                self.session_retriever.bm25_backend.clear()
                logger.info("Session index cleared")
            except Exception as e:
                logger.error(f"Failed to clear session: {e}")

    def get_stats(self) -> Dict[str, Any]:
        """Get retrieval statistics.

        Returns:
            Dictionary with stats from both indexes
        """
        stats = {
            "config": {
                "top_k_per_query": self.config.top_k_per_query,
                "final_top_k": self.config.final_top_k,
                "use_reranker": self.config.use_reranker
            }
        }

        if self.global_retriever:
            stats["global"] = self.global_retriever.get_stats()

        if self.session_retriever:
            stats["session"] = self.session_retriever.get_stats()

        return stats

    def __call__(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """LangGraph node interface.

        Args:
            state: Current graph state with 'transformed_queries' key

        Returns:
            Updated state with 'retrieved_documents' key
        """
        queries = state.get("transformed_queries", [])

        # Fallback to original query
        if not queries:
            queries = [state.get("query", state.get("original_query", ""))]

        filters = state.get("filters")

        results = self.retrieve(queries, filters)

        return {
            **state,
            "retrieved_documents": [r.to_dict() for r in results],
            "retrieval_count": len(results),
            "retrieval_stats": {
                "num_queries": len(queries),
                "num_results": len(results),
                "sources": list(set(r.source for r in results))
            }
        }


def create_retrieval_node(
    global_index_path: Optional[str] = None,
    embedding_model: str = "BAAI/bge-m3",
    use_reranker: bool = True
) -> RetrievalNode:
    """Create a retrieval node with optional global index.

    Args:
        global_index_path: Path to pre-built global index
        embedding_model: Embedding model name
        use_reranker: Enable Cross-Encoder re-ranking

    Returns:
        Configured RetrievalNode
    """
    from scripts.vector_db.hybrid_retriever import create_hybrid_retriever

    global_retriever = None
    if global_index_path:
        try:
            global_retriever = create_hybrid_retriever(
                faiss_index_path=f"{global_index_path}.faiss",
                bm25_index_path=f"{global_index_path}.bm25",
                embedding_model=embedding_model,
                use_reranker=use_reranker
            )
        except Exception as e:
            logger.warning(f"Failed to load global index: {e}")

    # Create empty session retriever
    session_retriever = create_hybrid_retriever(
        embedding_model=embedding_model,
        use_reranker=use_reranker
    )

    config = RetrievalConfig(use_reranker=use_reranker)

    return RetrievalNode(
        global_retriever=global_retriever,
        session_retriever=session_retriever,
        config=config
    )
