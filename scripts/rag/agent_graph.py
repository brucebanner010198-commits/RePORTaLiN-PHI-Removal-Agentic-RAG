"""ReAct agent for RePORTaLiN agentic RAG.

Uses ``create_react_agent`` from LangGraph prebuilt with ``MemorySaver``
for session persistence.  The agent autonomously decides which tools to
call and how to compose answers.

LLM provider is controlled by ``config.LLM_PROVIDER`` / ``config.LLM_MODEL``.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any, cast

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import create_react_agent

import config
from scripts.rag.agent_prompts import SYSTEM_PROMPT
from scripts.rag.agent_tools import ALL_TOOLS
from scripts.rag.tool_cache import tool_cache

logger = logging.getLogger(__name__)

# Module-level singletons (lazy-initialised)
_agent: CompiledStateGraph | None = None
_checkpointer: MemorySaver | None = None


def _init_llm() -> Any:
    """Initialise the chat model from config.LLM_PROVIDER / LLM_MODEL."""
    from langchain.chat_models import init_chat_model  # type: ignore[import-untyped]

    return init_chat_model(
        model=config.LLM_MODEL,
        model_provider=config.LLM_PROVIDER,
        max_tokens=config.AGENT_MAX_TOKENS,
        timeout=config.AGENT_TIMEOUT,
    )


def get_checkpointer() -> MemorySaver:
    """Return the module-level MemorySaver (create on first call)."""
    global _checkpointer
    if _checkpointer is None:
        _checkpointer = MemorySaver()
    return _checkpointer


def get_agent() -> CompiledStateGraph:
    """Return the compiled ReAct agent (create on first call)."""
    global _agent
    if _agent is None:
        llm = _init_llm()
        prompt = SYSTEM_PROMPT.format(study_name=config.STUDY_NAME)
        _agent = create_react_agent(
            model=llm,
            tools=ALL_TOOLS,
            prompt=prompt,
            checkpointer=get_checkpointer(),
        )
        logger.info(
            "ReAct agent initialised (provider=%s, model=%s, tools=%d)",
            config.LLM_PROVIDER,
            config.LLM_MODEL,
            len(ALL_TOOLS),
        )
    return _agent


def reset_agent() -> None:
    """Reset the agent and checkpointer (clears all sessions + tool cache)."""
    global _agent, _checkpointer
    _agent = None
    _checkpointer = None
    tool_cache.clear()
    logger.info("Agent and checkpointer reset")


def stream_query(
    query: str,
    *,
    thread_id: str = "default",
    callbacks: list[Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream a query through the ReAct agent.

    Args:
        query: User question.
        thread_id: Conversation thread ID for session persistence.
        callbacks: LangChain callbacks (e.g. TelemetryLogger).

    Yields:
        State updates from the agent (contains ``messages`` with the response).
    """
    agent = get_agent()

    runnable_config = RunnableConfig(
        configurable={"thread_id": thread_id},
    )
    if callbacks:
        runnable_config["callbacks"] = callbacks

    input_msg = {"messages": [HumanMessage(content=query)]}

    logger.info("Agent query [thread=%s]: %.80s", thread_id, query)
    return cast(
        Iterator[dict[str, Any]],
        agent.stream(input_msg, config=runnable_config),
    )


def invoke_query(
    query: str,
    *,
    thread_id: str = "default",
    callbacks: list[Any] | None = None,
) -> str:
    """Invoke the agent and return the final answer text.

    Convenience wrapper over :func:`stream_query` that collects the full
    response.

    Args:
        query: User question.
        thread_id: Conversation thread ID for session persistence.
        callbacks: LangChain callbacks (e.g. TelemetryLogger).

    Returns:
        The agent's final answer as a string.
    """
    agent = get_agent()

    runnable_config = RunnableConfig(
        configurable={"thread_id": thread_id},
    )
    if callbacks:
        runnable_config["callbacks"] = callbacks

    input_msg = {"messages": [HumanMessage(content=query)]}

    logger.info("Agent invoke [thread=%s]: %.80s", thread_id, query)
    result = agent.invoke(input_msg, config=runnable_config)
    messages: list[BaseMessage] = result.get("messages", [])

    # Extract the last AI message content
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and msg.content:
            return str(msg.content)
    return "(No response generated.)"
