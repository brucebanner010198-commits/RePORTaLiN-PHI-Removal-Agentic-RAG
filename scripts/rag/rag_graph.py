"""Main RAG graph orchestrator using LangGraph.

This module implements the core RAG workflow as a LangGraph StateGraph,
connecting query transformation, retrieval, grading, and generation nodes
into a self-correcting agentic workflow.

Architecture:
    The RAG graph implements a cyclical flow with conditional edges:

    ```
    START
      ↓
    [Router] ────────────────────┐
      ↓                          │
    [Query Transformer]          │ (tool/clarification)
      ↓                          │
    [Retrieval]                  │
      ↓                          │
    [Generation]                 │
      ↓                          │
    [Grading] ──→ retry ──→ [Generation]
      ↓
    END
    ```

Key Features:
    - LangGraph-based state management
    - Self-correcting generation loop
    - Conditional routing based on intent
    - Configurable retry limits
    - Session state persistence
    - Streaming support

State Schema:
    - query: Original user query
    - transformed_queries: List of rewritten queries
    - retrieved_documents: Retrieved document list
    - generated_answer: Final answer
    - grading_result: Grading feedback
    - citations: Answer citations

Usage:
    >>> from scripts.rag import RAGGraph, RAGConfig
    >>>
    >>> graph = RAGGraph(llm_adapter=llm)
    >>> result = graph.invoke("What are the TB-LAM positive results?")
    >>> print(result["generated_answer"])

See Also:
    - LangGraph documentation
    - scripts/rag/query_transformer.py
    - scripts/rag/retrieval_node.py
    - scripts/rag/grading_node.py
    - scripts/rag/generation_node.py
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Literal, Optional, TypedDict, Union

logger = logging.getLogger(__name__)

__all__ = ['RAGGraph', 'RAGConfig', 'RAGState', 'create_rag_graph']


# Type definitions for state
class RAGState(TypedDict, total=False):
    """State schema for RAG graph."""
    # Input
    query: str
    session_id: Optional[str]
    filters: Optional[Dict[str, Any]]

    # Router
    intent: str
    intent_confidence: float
    routing_hints: Dict[str, Any]
    needs_clarification: bool

    # Query transformation
    original_query: str
    transformed_queries: List[str]
    transform_strategy: str

    # Retrieval
    retrieved_documents: List[Dict[str, Any]]
    retrieval_count: int
    retrieval_stats: Dict[str, Any]

    # Generation
    generated_answer: str
    citations: List[Dict[str, str]]
    answer_confidence: str
    answer_is_uncertain: bool

    # Grading
    grading_result: Dict[str, Any]
    grading_passed: bool
    should_retry_generation: bool
    retry_guidance: str
    grading_retry_count: int

    # Control
    error: Optional[str]
    completed: bool


@dataclass
class RAGConfig:
    """Configuration for RAG graph.

    Attributes:
        max_retries: Maximum generation retries
        use_router: Enable intent router
        use_query_transform: Enable query transformation
        use_reranker: Enable cross-encoder reranking
        use_grading: Enable answer grading
        min_retrieval_docs: Minimum docs to attempt generation
        stream_output: Enable streaming responses
    """
    max_retries: int = 2
    use_router: bool = True
    use_query_transform: bool = True
    use_reranker: bool = True
    use_grading: bool = True
    min_retrieval_docs: int = 1
    stream_output: bool = False


class RAGGraph:
    """RAG workflow graph using LangGraph.

    This class orchestrates the complete RAG workflow including
    query transformation, retrieval, generation, and grading.
    It supports self-correction through retry loops and
    conditional routing.

    Attributes:
        config: RAGConfig settings
        llm_adapter: LLM adapter for generation/grading
        graph: Compiled LangGraph StateGraph

    Example:
        >>> graph = RAGGraph(
        ...     llm_adapter=llm,
        ...     retriever=hybrid_retriever
        ... )
        >>> result = graph.invoke("TB-LAM results")
        >>> print(result["generated_answer"])
    """

    def __init__(
        self,
        llm_adapter: Optional[Any] = None,
        global_retriever: Optional[Any] = None,
        session_retriever: Optional[Any] = None,
        config: Optional[RAGConfig] = None
    ):
        """Initialize RAG graph.

        Args:
            llm_adapter: LLM adapter for generation
            global_retriever: HybridRetriever for global index
            session_retriever: HybridRetriever for session index
            config: RAG configuration
        """
        self.config = config or RAGConfig()
        self.llm_adapter = llm_adapter

        # Initialize nodes
        self._init_nodes(global_retriever, session_retriever)

        # Build graph
        self.graph = self._build_graph()

    def _init_nodes(
        self,
        global_retriever: Optional[Any],
        session_retriever: Optional[Any]
    ) -> None:
        """Initialize all graph nodes.

        Args:
            global_retriever: Global index retriever
            session_retriever: Session index retriever
        """
        from .router_node import RouterNode, RouterConfig
        from .query_transformer import QueryTransformer, TransformConfig
        from .retrieval_node import RetrievalNode, RetrievalConfig
        from .generation_node import GenerationNode, GenerationConfig
        from .grading_node import GradingNode, GradingConfig

        # Router node
        router_config = RouterConfig(use_llm=bool(self.llm_adapter))
        self.router = RouterNode(
            llm_adapter=self.llm_adapter,
            config=router_config
        )

        # Query transformer
        transform_config = TransformConfig(use_llm=bool(self.llm_adapter))
        self.query_transformer = QueryTransformer(
            llm_adapter=self.llm_adapter,
            config=transform_config
        )

        # Retrieval node
        retrieval_config = RetrievalConfig(
            use_reranker=self.config.use_reranker
        )
        self.retrieval_node = RetrievalNode(
            global_retriever=global_retriever,
            session_retriever=session_retriever,
            config=retrieval_config
        )

        # Generation node
        gen_config = GenerationConfig(
            include_citations=True,
            allow_uncertainty=True
        )
        self.generation_node = GenerationNode(
            llm_adapter=self.llm_adapter,
            config=gen_config
        )

        # Grading node
        grading_config = GradingConfig(max_retries=self.config.max_retries)
        self.grading_node = GradingNode(
            llm_adapter=self.llm_adapter,
            config=grading_config
        )

    def _build_graph(self) -> Any:
        """Build LangGraph StateGraph.

        Returns:
            Compiled graph
        """
        try:
            from langgraph.graph import StateGraph, END
        except ImportError:
            logger.warning("LangGraph not installed, using simple sequential execution")
            return None

        # Create graph with state schema
        graph = StateGraph(RAGState)

        # Add nodes
        if self.config.use_router:
            graph.add_node("router", self.router)

        if self.config.use_query_transform:
            graph.add_node("transform", self.query_transformer)

        graph.add_node("retrieve", self.retrieval_node)
        graph.add_node("generate", self.generation_node)

        if self.config.use_grading:
            graph.add_node("grade", self.grading_node)

        # Add edges
        if self.config.use_router:
            graph.set_entry_point("router")
            graph.add_conditional_edges(
                "router",
                self._route_after_router,
                {
                    "qa": "transform" if self.config.use_query_transform else "retrieve",
                    "clarification": END,
                    "other": END
                }
            )
        else:
            entry = "transform" if self.config.use_query_transform else "retrieve"
            graph.set_entry_point(entry)

        if self.config.use_query_transform:
            graph.add_edge("transform", "retrieve")

        graph.add_edge("retrieve", "generate")

        if self.config.use_grading:
            graph.add_edge("generate", "grade")
            graph.add_conditional_edges(
                "grade",
                self._route_after_grading,
                {
                    "pass": END,
                    "retry": "generate",
                    "fail": END
                }
            )
        else:
            graph.add_edge("generate", END)

        # Compile
        return graph.compile()

    def _route_after_router(self, state: RAGState) -> str:
        """Routing logic after router node.

        Args:
            state: Current state

        Returns:
            Next node name
        """
        intent = state.get("intent", "qa")

        if intent == "qa" or intent == "data":
            return "qa"
        elif intent == "clarification":
            return "clarification"
        else:
            return "other"

    def _route_after_grading(self, state: RAGState) -> str:
        """Routing logic after grading node.

        Args:
            state: Current state

        Returns:
            Next node name
        """
        if state.get("grading_passed", False):
            return "pass"

        retry_count = state.get("grading_retry_count", 0)
        if state.get("should_retry_generation") and retry_count < self.config.max_retries:
            return "retry"

        return "fail"

    def invoke(
        self,
        query: str,
        session_id: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
        **kwargs
    ) -> RAGState:
        """Execute RAG workflow.

        Args:
            query: User query
            session_id: Optional session identifier
            filters: Optional metadata filters
            **kwargs: Additional state overrides

        Returns:
            Final state with answer
        """
        # Initialize state
        initial_state: RAGState = {
            "query": query,
            "session_id": session_id,
            "filters": filters,
            "grading_retry_count": 0,
            "completed": False,
            **kwargs
        }

        # Execute graph
        if self.graph:
            try:
                result = self.graph.invoke(initial_state)
                result["completed"] = True
                return result
            except Exception as e:
                logger.error(f"Graph execution failed: {e}")
                initial_state["error"] = str(e)
                return self._execute_sequential(initial_state)
        else:
            return self._execute_sequential(initial_state)

    def _execute_sequential(self, state: RAGState) -> RAGState:
        """Execute nodes sequentially (fallback without LangGraph).

        Args:
            state: Initial state

        Returns:
            Final state
        """
        try:
            # Router
            if self.config.use_router:
                state = self.router(state)
                if state.get("needs_clarification"):
                    state["generated_answer"] = (
                        "I need more information to answer your question. "
                        f"{state.get('routing_hints', {}).get('suggested_clarification', '')}"
                    )
                    state["completed"] = True
                    return state

            # Query transform
            if self.config.use_query_transform:
                state = self.query_transformer(state)

            # Retrieval
            state = self.retrieval_node(state)

            # Generation with retry loop
            for attempt in range(self.config.max_retries + 1):
                state = self.generation_node(state)

                if self.config.use_grading:
                    state = self.grading_node(state)

                    if state.get("grading_passed", True):
                        break

                    if not state.get("should_retry_generation"):
                        break
                else:
                    break

            state["completed"] = True

        except Exception as e:
            logger.error(f"Sequential execution failed: {e}")
            state["error"] = str(e)
            state["generated_answer"] = "An error occurred while processing your query."

        return state

    async def ainvoke(
        self,
        query: str,
        session_id: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
        **kwargs
    ) -> RAGState:
        """Async execution of RAG workflow.

        Args:
            query: User query
            session_id: Optional session identifier
            filters: Optional metadata filters
            **kwargs: Additional state overrides

        Returns:
            Final state with answer
        """
        # For now, just wrap sync version
        # TODO: Implement true async with async LLM calls
        return self.invoke(query, session_id, filters, **kwargs)

    def stream(
        self,
        query: str,
        session_id: Optional[str] = None,
        **kwargs
    ):
        """Stream RAG workflow execution.

        Yields intermediate states and final answer.

        Args:
            query: User query
            session_id: Optional session identifier
            **kwargs: Additional arguments

        Yields:
            Intermediate and final states
        """
        if not self.graph:
            result = self.invoke(query, session_id, **kwargs)
            yield result
            return

        initial_state: RAGState = {
            "query": query,
            "session_id": session_id,
            "grading_retry_count": 0,
            **kwargs
        }

        try:
            for state in self.graph.stream(initial_state):
                yield state
        except Exception as e:
            logger.error(f"Stream failed: {e}")
            yield {"error": str(e)}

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
        return self.retrieval_node.add_session_documents(documents, ids, metadata)

    def clear_session(self) -> None:
        """Clear session index."""
        self.retrieval_node.clear_session()

    def get_stats(self) -> Dict[str, Any]:
        """Get graph statistics.

        Returns:
            Statistics dictionary
        """
        return {
            "config": {
                "use_router": self.config.use_router,
                "use_query_transform": self.config.use_query_transform,
                "use_grading": self.config.use_grading,
                "max_retries": self.config.max_retries
            },
            "retrieval": self.retrieval_node.get_stats(),
            "has_langgraph": self.graph is not None
        }


def create_rag_graph(
    llm_adapter: Optional[Any] = None,
    global_index_path: Optional[str] = None,
    embedding_model: str = "BAAI/bge-m3",
    use_grading: bool = True,
    max_retries: int = 2
) -> RAGGraph:
    """Create a RAG graph with common settings.

    Args:
        llm_adapter: LLM adapter for generation
        global_index_path: Path to pre-built global index
        embedding_model: Embedding model for retrieval
        use_grading: Enable answer grading
        max_retries: Maximum retries on grading failure

    Returns:
        Configured RAGGraph
    """
    from scripts.vector_db.hybrid_retriever import create_hybrid_retriever

    # Create retrievers
    global_retriever = None
    if global_index_path:
        try:
            global_retriever = create_hybrid_retriever(
                faiss_index_path=f"{global_index_path}",
                embedding_model=embedding_model
            )
        except Exception as e:
            logger.warning(f"Failed to load global index: {e}")

    session_retriever = create_hybrid_retriever(
        embedding_model=embedding_model
    )

    config = RAGConfig(
        use_grading=use_grading,
        max_retries=max_retries
    )

    return RAGGraph(
        llm_adapter=llm_adapter,
        global_retriever=global_retriever,
        session_retriever=session_retriever,
        config=config
    )
