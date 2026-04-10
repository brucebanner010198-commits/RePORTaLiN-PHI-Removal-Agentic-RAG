"""LangGraph agent state definitions for RePORTaLiN."""

from __future__ import annotations

from typing import Any, TypedDict

from langchain_core.messages import BaseMessage


class AgentState(TypedDict, total=False):
    """State passed between LangGraph nodes.

    Attributes:
        messages: Conversation history (LangChain message objects).
        query: The current user query (raw text).
        intent: Classified intent from node_understand.
        evidence: Retrieved document chunks from node_retrieve.
        evidence_score: Quality score from node_evaluate (0.0-1.0).
        answer: Final answer text from node_answer.
        hallucination_flag: True if self-check detects unsupported claims.
        is_follow_up: True if query is a follow-up to the previous turn.
        evidence_locked: If True, skip retrieval (reuse prior evidence).
        disclosure_text: Tiered disclosure preamble to prepend.
        run_id: Unique run identifier for telemetry.
        error: Error message if a node fails.
    """

    messages: list[BaseMessage]
    query: str
    intent: str
    evidence: list[dict[str, Any]]
    evidence_score: float
    answer: str
    hallucination_flag: bool
    is_follow_up: bool
    evidence_locked: bool
    disclosure_text: str
    run_id: str
    error: str
