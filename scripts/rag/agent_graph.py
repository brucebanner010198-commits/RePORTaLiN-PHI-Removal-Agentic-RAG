"""5-node LangGraph agent for RePORTaLiN agentic RAG.

Graph flow: understand -> retrieve -> evaluate -> answer -> self_check

Uses init_chat_model() for flexible LLM provider selection (OpenAI, Anthropic,
Google, Ollama) controlled by config.LLM_PROVIDER / config.LLM_MODEL.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from typing import Any, cast

from langchain_core.callbacks import dispatch_custom_event
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph

import config
from scripts.rag.agent_prompts import (
    ANSWER_PROMPT,
    SELF_CHECK_PROMPT,
    SYSTEM_PROMPT,
    UNDERSTAND_PROMPT,
)
from scripts.rag.agent_state import AgentState
from scripts.rag.disclosure import get_disclosure
from scripts.rag.retriever import retrieve_evidence

logger = logging.getLogger(__name__)


def _init_llm() -> Any:
    """Initialise the chat model from config.LLM_PROVIDER / LLM_MODEL."""
    # Lazy import to avoid loading heavy deps at module level
    from langchain.chat_models import init_chat_model  # type: ignore[import-untyped]

    return init_chat_model(
        model=config.LLM_MODEL,
        model_provider=config.LLM_PROVIDER,
        max_tokens=config.AGENT_MAX_TOKENS,
        timeout=config.AGENT_TIMEOUT,
    )


# ── Graph nodes ──────────────────────────────────────────────────────────────


def node_understand(state: AgentState) -> dict[str, Any]:
    """Classify intent and detect follow-up questions."""
    query = state["query"]
    messages = state.get("messages", [])

    # Build context from last 2 exchanges
    context_parts: list[str] = []
    for msg in messages[-4:]:
        role = "User" if isinstance(msg, HumanMessage) else "Assistant"
        context_parts.append(f"{role}: {msg.content[:200]}")
    context = "\n".join(context_parts) if context_parts else "No prior context."

    llm = _init_llm()
    prompt = UNDERSTAND_PROMPT.format(query=query, context=context)
    response = llm.invoke(prompt)
    content = response.content if hasattr(response, "content") else str(response)

    # Parse intent (simple extraction)
    intent = "general_question"
    for candidate in (
        "variable_lookup",
        "statistical_analysis",
        "study_overview",
        "methodology",
        "data_quality",
    ):
        if candidate in content.lower():
            intent = candidate
            break

    is_follow_up = (
        "true" in content.lower().split("follow-up")[-1][:20]
        if "follow-up" in content.lower()
        else False
    )

    logger.info("Intent: %s | Follow-up: %s", intent, is_follow_up)

    # Detect follow-up for adaptive behaviour
    if is_follow_up:
        dispatch_custom_event("follow_up_detected", {"query": query, "intent": intent})

    return {
        "intent": intent,
        "is_follow_up": is_follow_up,
    }


def node_retrieve(state: AgentState) -> dict[str, Any]:
    """Retrieve evidence chunks using hybrid FAISS + BM25."""
    if state.get("evidence_locked"):
        logger.info("Evidence locked — reusing prior evidence")
        return {}

    query = state["query"]

    # Adaptive k: use 5 for follow-ups, full for new queries
    k = 5 if state.get("is_follow_up") else config.AGENT_EVIDENCE_CHUNKS

    evidence = retrieve_evidence(query, k=k)
    return {"evidence": evidence}


def node_evaluate(state: AgentState) -> dict[str, Any]:
    """Score evidence quality (0.0-1.0)."""
    evidence = state.get("evidence", [])

    if not evidence:
        return {"evidence_score": 0.0}

    # Simple quality heuristic: ratio of evidence with content
    non_empty = sum(1 for e in evidence if len(e.get("content", "")) > 50)
    score = non_empty / max(len(evidence), 1)

    logger.info("Evidence quality score: %.2f (%d/%d useful)", score, non_empty, len(evidence))
    return {"evidence_score": score}


def node_answer(state: AgentState) -> dict[str, Any]:
    """Generate the final answer using evidence and disclosure."""
    query = state["query"]
    intent = state.get("intent", "general_question")
    evidence = state.get("evidence", [])
    messages = state.get("messages", [])

    # Format evidence for the prompt
    evidence_text = (
        "\n\n---\n\n".join(
            f"[Source: {e.get('metadata', {}).get('source_file', 'unknown')}]\n{e.get('content', '')}"
            for e in evidence
        )
        or "No evidence retrieved."
    )

    # Disclosure
    is_first = len(messages) < 2
    disclosure = get_disclosure(query, study_name=config.STUDY_NAME, is_first_turn=is_first)

    # Build system + answer prompt
    system = SYSTEM_PROMPT.format(study_name=config.STUDY_NAME)
    prompt = ANSWER_PROMPT.format(
        query=query,
        intent=intent,
        evidence=evidence_text,
        max_tokens=config.AGENT_MAX_TOKENS,
    )

    llm = _init_llm()
    response = llm.invoke(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ]
    )
    answer = response.content if hasattr(response, "content") else str(response)

    # Prepend disclosure if any
    if disclosure:
        answer = f"{disclosure}\n\n---\n\n{answer}"

    # Update message history
    new_messages = [*messages, HumanMessage(content=query), AIMessage(content=answer)]

    return {
        "answer": answer,
        "messages": new_messages,
        "disclosure_text": disclosure,
    }


def node_self_check(state: AgentState) -> dict[str, Any]:
    """Check answer for hallucinations against evidence."""
    answer = state.get("answer", "")
    evidence = state.get("evidence", [])
    query = state.get("query", "")

    if not answer or not evidence:
        return {"hallucination_flag": False}

    evidence_text = "\n".join(e.get("content", "")[:300] for e in evidence[:5])

    prompt = SELF_CHECK_PROMPT.format(
        query=query,
        evidence=evidence_text,
        answer=answer[:2000],
    )

    llm = _init_llm()
    response = llm.invoke(prompt)
    content = response.content if hasattr(response, "content") else str(response)

    hallucination = (
        "true" in content.lower().split("hallucination_detected")[-1][:20]
        if "hallucination_detected" in content.lower()
        else False
    )

    if hallucination:
        logger.warning("Hallucination detected in answer")
        dispatch_custom_event(
            "hallucination_detected",
            {
                "query": query,
                "answer_preview": answer[:200],
            },
        )

    return {"hallucination_flag": hallucination}


# ── Graph construction ───────────────────────────────────────────────────────


def _build_graph() -> StateGraph:
    """Construct the 5-node agent graph."""
    graph = StateGraph(AgentState)

    graph.add_node("understand", node_understand)
    graph.add_node("retrieve", node_retrieve)
    graph.add_node("evaluate", node_evaluate)
    graph.add_node("answer", node_answer)
    graph.add_node("self_check", node_self_check)

    graph.set_entry_point("understand")
    graph.add_edge("understand", "retrieve")
    graph.add_edge("retrieve", "evaluate")
    graph.add_edge("evaluate", "answer")
    graph.add_edge("answer", "self_check")
    graph.add_edge("self_check", END)

    return graph


# Module-level compiled graph (singleton)
_compiled_graph = _build_graph().compile()


def stream_query(
    query: str,
    *,
    messages: list[Any] | None = None,
    callbacks: list[Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream a query through the agent graph.

    Args:
        query: User question.
        messages: Prior conversation messages.
        callbacks: LangChain callbacks (e.g. TelemetryLogger).

    Returns:
        Iterator of state updates from each node.
    """
    run_id = str(uuid.uuid4())
    initial_state: AgentState = {
        "query": query,
        "messages": messages or [],
        "run_id": run_id,
        "intent": "",
        "evidence": [],
        "evidence_score": 0.0,
        "answer": "",
        "hallucination_flag": False,
        "is_follow_up": False,
        "evidence_locked": False,
        "disclosure_text": "",
        "error": "",
    }

    runnable_config = RunnableConfig(configurable={"thread_id": run_id})
    if callbacks:
        runnable_config["callbacks"] = callbacks

    logger.info("Agent run %s: %.60s", run_id, query)
    return cast(
        Iterator[dict[str, Any]],
        _compiled_graph.stream(initial_state, config=runnable_config),
    )
