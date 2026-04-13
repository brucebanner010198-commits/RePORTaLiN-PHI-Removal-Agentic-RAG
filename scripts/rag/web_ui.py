"""Streamlit web UI for the RePORTaLiN agentic RAG system.

Provides a browser-based chat interface for researchers with support for
inline plots, formatted tables, and conversation persistence via
LangGraph MemorySaver.

Launch:
    ``uv run streamlit run scripts/rag/web_ui.py``
    or
    ``uv run python main.py --web``
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

import streamlit as st

import config
from scripts.rag.agent_graph import invoke_query, reset_agent

logger = logging.getLogger(__name__)


def _ensure_session_state() -> None:
    """Initialise Streamlit session state on first load."""
    if "thread_id" not in st.session_state:
        st.session_state.thread_id = str(uuid.uuid4())
    if "messages" not in st.session_state:
        st.session_state.messages = []


def _render_sidebar() -> None:
    """Render sidebar with session controls and study info."""
    with st.sidebar:
        st.title("RePORTaLiN RAG")
        st.caption(f"Study: **{config.STUDY_NAME}**")

        st.divider()
        st.subheader("Session")
        st.text(f"Thread: {st.session_state.thread_id[:8]}…")
        st.text(f"Messages: {len(st.session_state.messages)}")

        if st.button("New Conversation", use_container_width=True):
            st.session_state.thread_id = str(uuid.uuid4())
            st.session_state.messages = []
            reset_agent()
            st.rerun()

        st.divider()
        st.subheader("Example Questions")
        examples = [
            "What variables are collected in the Index Case Screening form?",
            "How many datasets are in this study?",
            "Which variables are marked as PHI and why?",
            "What is the study overview?",
            "Show me dataset statistics for the HHC Baseline form.",
        ]
        for example in examples:
            if st.button(example, key=f"ex_{hash(example)}", use_container_width=True):
                st.session_state.pending_question = example
                st.rerun()


def _render_chat_history() -> None:
    """Render all previous messages in the chat."""
    for msg in st.session_state.messages:
        role = msg["role"]
        content = msg["content"]
        with st.chat_message(role):
            st.markdown(content)


def _get_answer(question: str) -> str:
    """Get an answer from the ReAct agent."""
    try:
        callbacks: list[Any] = []
        try:
            from scripts.utils.telemetry import TelemetryLogger

            callbacks.append(TelemetryLogger())
        except ImportError:
            pass

        answer = invoke_query(
            question,
            thread_id=st.session_state.thread_id,
            callbacks=callbacks if callbacks else None,
        )
        return answer if answer else "(No answer generated. Try rephrasing your question.)"
    except Exception as exc:
        logger.exception("Agent error in web UI")
        return f"**Error:** {exc}"


def main() -> None:
    """Streamlit app entry point."""
    st.set_page_config(
        page_title=f"RePORTaLiN — {config.STUDY_NAME}",
        page_icon="🔬",
        layout="wide",
    )

    _ensure_session_state()
    _render_sidebar()

    st.header(f"RePORTaLiN RAG — {config.STUDY_NAME}")
    st.caption("Ask questions about the study's variables, datasets, forms, and PHI protections.")

    _render_chat_history()

    # Handle pending question from sidebar example buttons
    pending = st.session_state.pop("pending_question", None)
    user_input = st.chat_input("Ask a question about the study…")
    question = pending or user_input

    if question:
        # Display user message
        st.session_state.messages.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)

        # Get and display agent response
        with st.chat_message("assistant"):
            with st.spinner("Thinking…"):
                answer = _get_answer(question)
            st.markdown(answer)

        st.session_state.messages.append({"role": "assistant", "content": answer})


if __name__ == "__main__":
    main()
