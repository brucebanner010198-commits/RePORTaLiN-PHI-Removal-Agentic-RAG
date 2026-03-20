"""Canonical chat page for the RePORTaLiN Streamlit runtime.

This page provides API-backed grounded Q&A against the active study through the
FastAPI backend. It renders chat history, answer text, citations, variable
warnings, and plot/table suggestions without reading study files directly.

An integrated **Variable Search** panel in the sidebar lets researchers look up
registry variables without leaving the chat, keeping the workflow streamlined.

Design rules:
- The page talks to FastAPI only and never reads study/runtime files directly.
- API base URL is read from Streamlit session state on each rerun.
- Auth headers come from the centralized auth component, not raw password state.
- Chat history is stored in Streamlit session state.
"""

from __future__ import annotations

from typing import Any

import httpx
import streamlit as st

import config
from app.components.auth import get_api_auth_header

# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------


def _get_api_base_url() -> str:
    """Return the current API base URL from session state."""
    return str(st.session_state.get("api_base_url", "http://localhost:8000")).rstrip("/")


def _post_query(study_id: str, question: str, *, _retries: int = 2) -> dict[str, Any]:
    """Call ``POST /query`` and return a normalized response payload.

    Retries once on a 500 to handle cold-start initialization delays.
    """
    import time

    last_exc: Exception | None = None
    for attempt in range(_retries + 1):
        try:
            response = httpx.post(
                f"{_get_api_base_url()}/query",
                json={"study_id": study_id, "question": question},
                headers=get_api_auth_header(),
                timeout=120.0,
            )
            response.raise_for_status()
            payload = response.json()
            return (
                payload
                if isinstance(payload, dict)
                else {"answer_markdown": "⚠️ Invalid API response."}
            )
        except httpx.HTTPStatusError as exc:
            last_exc = exc
            # Retry on 500 (cold-start), otherwise break immediately
            if exc.response.status_code == 500 and attempt < _retries:
                time.sleep(2)
                continue
            return {
                "answer_markdown": f"⚠️ API error: {exc.response.status_code}",
                "warnings": [str(exc)],
                "citations": [],
                "variable_warnings": [],
                "plot_table_suggestions": [],
            }
        except httpx.ConnectError:
            return {
                "answer_markdown": "⚠️ Cannot connect to API. Is the server running?",
                "warnings": ["Connection refused"],
                "citations": [],
                "variable_warnings": [],
                "plot_table_suggestions": [],
            }
        except httpx.TimeoutException:
            return {
                "answer_markdown": "⚠️ API request timed out.",
                "warnings": ["Timeout"],
                "citations": [],
                "variable_warnings": [],
                "plot_table_suggestions": [],
            }
        except ValueError as exc:
            return {
                "answer_markdown": "⚠️ API returned invalid JSON.",
                "warnings": [str(exc)],
                "citations": [],
                "variable_warnings": [],
                "plot_table_suggestions": [],
            }

    # All retries exhausted (only reachable for 500 errors)
    return {
        "answer_markdown": f"⚠️ API error after {_retries + 1} attempts: {last_exc}",
        "warnings": [str(last_exc)] if last_exc else [],
        "citations": [],
        "variable_warnings": [],
        "plot_table_suggestions": [],
    }


def _search_variables(query: str) -> list[dict[str, Any]]:
    """Call ``GET /variables/search`` and return result records."""
    try:
        response = httpx.get(
            f"{_get_api_base_url()}/variables/search",
            params={"q": query},
            headers=get_api_auth_header(),
            timeout=30.0,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return []
        results = payload.get("results", [])
        return results if isinstance(results, list) else []
    except (httpx.HTTPStatusError, httpx.ConnectError, httpx.TimeoutException, ValueError):
        return []


# ---------------------------------------------------------------------------
# Rendering helpers
# ---------------------------------------------------------------------------


def _presence_badge(present: bool) -> str:
    """Return a compact presence marker."""
    return "✅" if present else "❌"


def _render_citations(citations: list[dict[str, Any]]) -> None:
    """Render answer citations."""
    if not citations:
        return
    with st.expander(f"📎 Citations ({len(citations)})", expanded=False):
        for citation in citations:
            chunk_id = citation.get("chunk_id", "unknown")
            reason = citation.get("reason", "")
            st.markdown(f"- **{chunk_id}**: {reason}")


def _render_variable_warnings(var_warnings: list[dict[str, Any]]) -> None:
    """Render variable warning records."""
    if not var_warnings:
        return
    with st.expander(f"⚠️ Variable Warnings ({len(var_warnings)})", expanded=False):
        for warning in var_warnings:
            variable = warning.get("variable", "unknown")
            warnings = warning.get("warnings", [])
            st.markdown(f"- **{variable}**: {', '.join(str(item) for item in warnings)}")


def _render_suggestions(suggestions: list[dict[str, Any]]) -> None:
    """Render plot/table suggestions."""
    if not suggestions:
        return
    with st.expander(f"💡 Plot/Table Suggestions ({len(suggestions)})", expanded=False):
        for suggestion in suggestions:
            icon = "📈" if suggestion.get("type") == "plot" else "📊"
            description = suggestion.get("description", "")
            variables = ", ".join(str(value) for value in suggestion.get("variables", []))
            st.markdown(f"- {icon} **{description}** — variables: {variables}")


def _render_assistant_meta(meta: dict[str, Any]) -> None:
    """Render assistant response metadata blocks."""
    _render_citations(meta.get("citations", []))
    variables_used = meta.get("variables_used", [])
    if variables_used:
        st.caption(f"📋 Variables: {', '.join(str(value) for value in variables_used)}")
    _render_variable_warnings(meta.get("variable_warnings", []))
    _render_suggestions(meta.get("plot_table_suggestions", []))
    for warning in meta.get("warnings", []):
        st.warning(str(warning))


def _render_variable_search_sidebar() -> None:
    """Render the integrated variable-search panel inside the sidebar."""
    with st.sidebar:
        st.markdown("---")
        with st.expander("🔍 Variable Search", expanded=False):
            query = st.text_input(
                "Search variables",
                placeholder="e.g. AGE, SEX, SUBJID…",
                key="sidebar_var_search",
                label_visibility="collapsed",
            )
            if query:
                results = _search_variables(query)
                if not results:
                    st.caption("No variables found.")
                else:
                    st.caption(f"Found {len(results)} variable(s)")
                    for rec in results:
                        if not isinstance(rec, dict):
                            continue
                        variable = str(rec.get("variable", "UNKNOWN"))
                        label = str(rec.get("label", ""))
                        in_dict = _presence_badge(bool(rec.get("in_dictionary", False)))
                        in_data = _presence_badge(bool(rec.get("in_dataset", False)))
                        in_pdf = _presence_badge(bool(rec.get("in_pdf", False)))
                        st.markdown(
                            f"**{variable}** — {label}  \n"
                            f"Dict {in_dict} · Data {in_data} · PDF {in_pdf}"
                        )
                        warnings = rec.get("warnings", [])
                        for w in warnings:
                            st.warning(str(w), icon="⚠️")


# ---------------------------------------------------------------------------
# Main page
# ---------------------------------------------------------------------------


def render_chat_page() -> None:
    """Render the API-backed chat page with integrated variable search."""
    st.title("💬 Chat with RePORTaLiN")

    # Show current LLM info
    provider = st.session_state.get("llm_provider")
    model = st.session_state.get("llm_model") or st.session_state.get("gguf_model_path", "")
    if provider:
        from pathlib import Path as _P

        model_display = _P(model).name if model else "default"
        st.caption(f"🤖 **{provider}** · {model_display}")

    study_id = st.session_state.get("study_id", config.STUDY_NAME)

    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []

    # Render existing chat history
    for message in st.session_state.chat_history:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message["role"] == "assistant" and "meta" in message:
                _render_assistant_meta(message["meta"])

    # Chat input
    question = st.chat_input("Ask a question about your clinical data...")
    if question:
        st.session_state.chat_history.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)

        with st.chat_message("assistant"):
            with st.spinner("Retrieving evidence and generating answer..."):
                response_payload = _post_query(str(study_id), question)

            answer = str(response_payload.get("answer_markdown", "No answer returned."))
            st.markdown(answer)
            _render_assistant_meta(response_payload)

        st.session_state.chat_history.append(
            {
                "role": "assistant",
                "content": answer,
                "meta": response_payload,
            }
        )

    # Sidebar: variable search + clear chat
    _render_variable_search_sidebar()

    with st.sidebar:
        if st.button("🗑️ Clear Chat"):
            st.session_state.chat_history = []
            st.rerun()
