"""Agentic RAG (Retrieval-Augmented Generation) module for RePORTaLiN v2.0.

This package implements a self-correcting RAG workflow using LangGraph for
orchestrating query transformation, retrieval, grading, and generation nodes.
The system is designed for clinical research data analysis with hallucination
detection and graceful ignorance acknowledgment.

Architecture:
    The RAG system uses a cyclical graph architecture with the following nodes:

    1. Router Node: Classifies intent (Q&A vs Code Interpreter vs Tool)
    2. Query Transformer: Rewrites queries for better retrieval
    3. Retrieval Node: Parallel Global + Session index queries
    4. Grading Node: Hallucination detection with self-check
    5. Generation Node: Answer synthesis with citations

    The graph supports cycles for self-correction when hallucination is detected.

Key Features:
    - LangGraph-based stateful execution
    - Self-correcting RAG with hallucination grading
    - Query transformation for improved retrieval
    - Parallel Global/Session index retrieval
    - Citation generation with evidence linking
    - Graceful "I don't know" for insufficient evidence
    - Model-agnostic via LLM adapter pattern

Graph Flow:
    ```
    [Router] → [Query Transformer] → [Retrieval] → [Grading]
                                          ↓
                                   [Generation] ← (retry if hallucination)
                                          ↓
                                      [Output]
    ```

Usage:
    >>> from scripts.rag import RAGGraph, RAGConfig
    >>> from scripts.llm import LLMAdapter
    >>>
    >>> # Initialize with LLM adapter
    >>> llm = LLMAdapter(provider="ollama", model="llama3")
    >>> graph = RAGGraph(llm_adapter=llm)
    >>>
    >>> # Execute query
    >>> result = graph.invoke("What TB-LAM results are in the dataset?")
    >>> print(result["answer"])

Module Contents:
    - RAGGraph: Main graph orchestrator
    - RAGConfig: Configuration dataclass
    - QueryTransformer: Query rewriting node
    - RetrievalNode: Hybrid retrieval node
    - GradingNode: Hallucination grading node
    - GenerationNode: Answer synthesis node
    - RouterNode: Intent classification node

See Also:
    - scripts/vector_db/hybrid_retriever.py: Underlying retrieval
    - scripts/llm/base_adapter.py: LLM adapter interface
    - RePORTaLiN v2.0 Architecture Specification Section 4
"""

from typing import TYPE_CHECKING

# Lazy imports for performance
if TYPE_CHECKING:
    from .generation_node import GenerationNode
    from .grading_node import GradingNode
    from .query_transformer import QueryTransformer
    from .rag_graph import RAGConfig, RAGGraph
    from .retrieval_node import RetrievalNode
    from .router_node import RouterNode


def __getattr__(name: str):
    """Lazy load RAG components."""
    if name == "RAGGraph":
        from .rag_graph import RAGGraph

        return RAGGraph
    elif name == "RAGConfig":
        from .rag_graph import RAGConfig

        return RAGConfig
    elif name == "QueryTransformer":
        from .query_transformer import QueryTransformer

        return QueryTransformer
    elif name == "RetrievalNode":
        from .retrieval_node import RetrievalNode

        return RetrievalNode
    elif name == "GradingNode":
        from .grading_node import GradingNode

        return GradingNode
    elif name == "GenerationNode":
        from .generation_node import GenerationNode

        return GenerationNode
    elif name == "RouterNode":
        from .router_node import RouterNode

        return RouterNode
    elif name == "Intent":
        from .router_node import Intent

        return Intent
    elif name == "RouteResult":
        from .router_node import RouteResult

        return RouteResult
    # ReAct Agent components
    elif name == "ReActAgent":
        from .react_agent import ReActAgent

        return ReActAgent
    elif name == "ReActConfig":
        from .react_agent import ReActConfig

        return ReActConfig
    elif name == "ReActTool":
        from .react_agent import ReActTool

        return ReActTool
    elif name == "create_react_agent":
        from .react_agent import create_react_agent

        return create_react_agent
    elif name == "create_retriever_tool":
        from .react_agent import create_retriever_tool

        return create_retriever_tool
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "RAGGraph",
    "RAGConfig",
    "QueryTransformer",
    "RetrievalNode",
    "GradingNode",
    "GenerationNode",
    "RouterNode",
    # ReAct Agent
    "ReActAgent",
    "ReActConfig",
    "ReActTool",
    "create_react_agent",
    "create_retriever_tool",
]
