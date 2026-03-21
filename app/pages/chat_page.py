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

import time
from typing import Any

import httpx
import streamlit as st

import config
from app.components.auth import get_api_auth_header

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_STARTER_QUESTIONS: list[str] = [
    "What variables are available in this study?",
    "Summarize the key endpoints in the dataset",
    "What inclusion criteria are described in the protocol?",
    "Are there any missing data patterns in the study?",
    "Describe the demographic variables collected",
]

_WELCOME_TIPS: list[str] = [
    "💡 Ask about **variables**, **endpoints**, or **protocol details**",
    "📎 Answers include **citations** linked to source documents",
    "🔍 Use the **Variable Search** in the sidebar for quick lookups",
    "⚠️ Variable warnings flag discrepancies across data sources",
]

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
    """Render answer citations as styled source cards."""
    if not citations:
        return

    n = len(citations)
    label = f"📎 {n} Source{'s' if n != 1 else ''}"

    with st.expander(label, expanded=False):
        for idx, citation in enumerate(citations, 1):
            chunk_id = citation.get("chunk_id", "unknown")
            reason = citation.get("reason", "")
            score = citation.get("score")

            # Build the badge
            score_badge = ""
            if score is not None:
                try:
                    pct = float(score) * 100
                    if pct >= 80:
                        score_badge = f"  🟢 {pct:.0f}%"
                    elif pct >= 50:
                        score_badge = f"  🟡 {pct:.0f}%"
                    else:
                        score_badge = f"  🔴 {pct:.0f}%"
                except (TypeError, ValueError):
                    pass

            st.markdown(
                f"**[{idx}] `{chunk_id}`**{score_badge}\n\n> {reason}"
                if reason
                else f"**[{idx}] `{chunk_id}`**{score_badge}"
            )
            if idx < n:
                st.markdown("---")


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
    with st.expander(f"💡 Suggested Visualizations ({len(suggestions)})", expanded=False):
        for suggestion in suggestions:
            icon = "📈" if suggestion.get("type") == "plot" else "📊"
            description = suggestion.get("description", "")
            variables = ", ".join(str(value) for value in suggestion.get("variables", []))
            st.markdown(f"- {icon} **{description}** — variables: `{variables}`")


def _render_assistant_meta(meta: dict[str, Any]) -> None:
    """Render assistant response metadata blocks."""
    _render_citations(meta.get("citations", []))

    variables_used = meta.get("variables_used", [])
    if variables_used:
        var_tags = " ".join(f"`{v}`" for v in variables_used)
        st.caption(f"📋 Variables referenced: {var_tags}")

    _render_variable_warnings(meta.get("variable_warnings", []))
    _render_suggestions(meta.get("plot_table_suggestions", []))

    for warning in meta.get("warnings", []):
        st.warning(str(warning))

    # Show response time if available
    elapsed = meta.get("elapsed_sec")
    if elapsed is not None:
        st.caption(f"⏱ {elapsed:.1f}s")


def _render_welcome_screen() -> None:
    """Show a branded welcome when the chat is empty."""
    st.markdown(
        """
        <div class="rp-welcome">
            <div class="rp-welcome-icon">🔬</div>
            <h2 class="rp-welcome-title">Welcome to RePORTaLiN</h2>
            <p class="rp-welcome-subtitle">
                Ask questions about your clinical study data.<br/>
                Answers are grounded in your registry documents with full citations.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Tips row
    cols = st.columns(2)
    for idx, tip in enumerate(_WELCOME_TIPS):
        with cols[idx % 2]:
            st.info(tip)

    st.markdown("")  # spacer

    # Starter questions
    st.markdown("##### 💬 Try asking:")
    q_cols = st.columns(min(len(_STARTER_QUESTIONS), 3))
    for idx, q in enumerate(_STARTER_QUESTIONS):
        with q_cols[idx % 3]:
            if st.button(
                q,
                key=f"starter_{idx}",
                use_container_width=True,
            ):
                st.session_state["_pending_question"] = q
                st.rerun()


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

    # ---- Header bar ----
    header_left, header_right = st.columns([3, 1])
    with header_left:
        st.markdown("## 💬 Chat with RePORTaLiN")
    with header_right:
        provider = st.session_state.get("llm_provider")
        model = st.session_state.get("llm_model") or st.session_state.get("gguf_model_path", "")
        if provider:
            from pathlib import Path as _P

            model_display = _P(model).name if model else "default"
            st.markdown(
                f'<div class="rp-llm-badge">🤖 {provider} · {model_display}</div>',
                unsafe_allow_html=True,
            )

    study_id = st.session_state.get("study_id", config.STUDY_NAME)

    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []

    # ---- Welcome screen (empty state) ----
    if not st.session_state.chat_history:
        _render_welcome_screen()

    # ---- Render existing chat history ----
    for message in st.session_state.chat_history:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message["role"] == "assistant" and "meta" in message:
                _render_assistant_meta(message["meta"])

    # ---- Resolve pending question from starter buttons ----
    question = st.session_state.pop("_pending_question", None)

    # ---- Chat input ----
    user_input = st.chat_input("Ask a question about your clinical data…")
    if user_input:
        question = user_input

    if question:
        # Add user message
        st.session_state.chat_history.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)

        # Generate assistant response
        with st.chat_message("assistant"):
            # Typing indicator
            status_placeholder = st.empty()
            status_placeholder.markdown(
                '<div class="rp-typing">'
                '<span class="rp-dot"></span>'
                '<span class="rp-dot"></span>'
                '<span class="rp-dot"></span>'
                " Retrieving evidence…"
                "</div>",
                unsafe_allow_html=True,
            )

            t0 = time.perf_counter()
            response_payload = _post_query(str(study_id), question)
            elapsed = time.perf_counter() - t0
            response_payload["elapsed_sec"] = elapsed

            # Replace typing indicator with the answer
            status_placeholder.empty()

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

    # ---- Sidebar ----
    _render_variable_search_sidebar()

    with st.sidebar:
        if st.session_state.chat_history:
            msg_count = len(st.session_state.chat_history)
            st.caption(f"📝 {msg_count} message{'s' if msg_count != 1 else ''} in this session")

        if st.button("🗑️ Clear Chat", use_container_width=True):
            st.session_state.chat_history = []
            st.rerun()
