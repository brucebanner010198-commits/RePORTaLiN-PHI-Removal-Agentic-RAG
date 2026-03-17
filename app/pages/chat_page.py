"""Chat page — Q&A via FastAPI backend.

Phase 8.1 (main.instructions.md §8.1):
  * Input question → POST /query
  * Display answer (markdown), citations, variables_used with warnings, suggestions.
  * NEVER reads files directly — API only.
"""

from __future__ import annotations

import base64

import httpx
import streamlit as st

import config

API_BASE = st.session_state.get("api_base_url", "http://localhost:8000")


def _auth_headers() -> dict[str, str]:
    """Build Bearer auth header from session credentials."""
    username = st.session_state.get("username", "")
    password = st.session_state.get("password", "")
    if not username:
        return {}
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Bearer {token}"}


def _post_query(study_id: str, question: str) -> dict:
    """Call POST /query and return JSON response."""
    try:
        r = httpx.post(
            f"{API_BASE}/query",
            json={"study_id": study_id, "question": question},
            headers=_auth_headers(),
            timeout=120.0,
        )
        r.raise_for_status()
        return r.json()
    except httpx.HTTPStatusError as e:
        return {"answer_markdown": f"⚠️ API error: {e.response.status_code}", "warnings": [str(e)]}
    except httpx.ConnectError:
        return {
            "answer_markdown": "⚠️ Cannot connect to API. Is the server running?",
            "warnings": ["Connection refused"],
        }


def _render_citations(citations: list[dict]) -> None:
    if not citations:
        return
    with st.expander(f"📎 Citations ({len(citations)})", expanded=False):
        for c in citations:
            st.markdown(f"- **{c['chunk_id']}**: {c.get('reason', '')}")


def _render_variable_warnings(var_warnings: list[dict]) -> None:
    if not var_warnings:
        return
    with st.expander(f"⚠️ Variable Warnings ({len(var_warnings)})", expanded=False):
        for vw in var_warnings:
            st.markdown(f"- **{vw['variable']}**: {', '.join(vw['warnings'])}")


def _render_suggestions(suggestions: list[dict]) -> None:
    if not suggestions:
        return
    with st.expander(f"💡 Plot/Table Suggestions ({len(suggestions)})", expanded=False):
        for s in suggestions:
            icon = "📈" if s.get("type") == "plot" else "📊"
            st.markdown(
                f"- {icon} **{s.get('description', '')}** — variables: {', '.join(s.get('variables', []))}"
            )


def render_chat_page() -> None:
    """Render the API-backed chat page."""
    st.title("💬 Chat with RePORTaLiN")

    study_id = st.session_state.get("study_id", config.STUDY_NAME)

    # Chat history
    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []

    # Display history
    for msg in st.session_state.chat_history:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg["role"] == "assistant" and "meta" in msg:
                meta = msg["meta"]
                _render_citations(meta.get("citations", []))
                if meta.get("variables_used"):
                    st.caption(f"📋 Variables: {', '.join(meta['variables_used'])}")
                _render_variable_warnings(meta.get("variable_warnings", []))
                _render_suggestions(meta.get("plot_table_suggestions", []))
                for w in meta.get("warnings", []):
                    st.warning(w)

    # Input
    if question := st.chat_input("Ask a question about your clinical data..."):
        st.session_state.chat_history.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)

        with st.chat_message("assistant"):
            with st.spinner("Retrieving evidence and generating answer..."):
                resp = _post_query(study_id, question)

            answer = resp.get("answer_markdown", "No answer returned.")
            st.markdown(answer)
            _render_citations(resp.get("citations", []))
            if resp.get("variables_used"):
                st.caption(f"📋 Variables: {', '.join(resp['variables_used'])}")
            _render_variable_warnings(resp.get("variable_warnings", []))
            _render_suggestions(resp.get("plot_table_suggestions", []))
            for w in resp.get("warnings", []):
                st.warning(w)

        st.session_state.chat_history.append(
            {
                "role": "assistant",
                "content": answer,
                "meta": resp,
            }
        )

    # Sidebar controls
    with st.sidebar:
        if st.button("🗑️ Clear Chat"):
            st.session_state.chat_history = []
            st.rerun()
