"""Agentic RAG subsystem for RePORTaLiN.

Provides the 5-node LangGraph agent graph, retrieval tools, tiered disclosure,
telemetry, and interactive CLI for clinical research question answering.
"""

from .agent_graph import stream_query

__all__ = ["stream_query"]
