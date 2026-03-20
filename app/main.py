"""Canonical Streamlit entrypoint for the RePORTaLiN local runtime.

This module initializes the multipage Streamlit shell, applies global page
configuration, initializes session state, and routes the user to the active UI
pages.

Design rules:
- ``st.set_page_config(...)`` is called before any other Streamlit command.
- Global UI state lives in Streamlit session state and is initialized through
  the centralized session-state component.
- Main-page routing stays thin and delegates page rendering to ``app.pages.*``.
- Authentication actions use the centralized auth component instead of ad hoc
  session clearing.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Final

# Ensure project root is on sys.path so `from app.pages...` and `from scripts...`
# resolve correctly regardless of how Streamlit is launched.
_PROJECT_ROOT: Final[str] = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import streamlit as st  # noqa: E402

# Page configuration must be set before other Streamlit commands in this entrypoint.
st.set_page_config(
    page_title="RePORTaLiN",
    page_icon="🔬",
    layout="wide",
    initial_sidebar_state="expanded",
    menu_items={
        "Get Help": "https://github.com/solomonsjoseph/RePORTaLiN-RAG",
        "Report a bug": "https://github.com/solomonsjoseph/RePORTaLiN-RAG/issues",
        "About": "RePORTaLiN - Single-Study Privacy-First RAG for Clinical Research",
    },
)

from app.components.auth import logout_user  # noqa: E402
from app.components.session_state import init_session_state  # noqa: E402

_APP_VERSION: Final[str] = "v2.0"


def load_css() -> None:
    """Load optional app-wide CSS from ``app/static/styles.css``."""
    css_path = Path(__file__).resolve().parent / "static" / "styles.css"
    if css_path.is_file():
        st.markdown(
            f"<style>{css_path.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True
        )


def render_sidebar() -> str:
    """Render sidebar navigation and return the selected page label."""
    with st.sidebar:
        st.markdown("## 🔬 RePORTaLiN")
        st.markdown("---")
        st.markdown("### Navigation")

        if not st.session_state.get("authenticated", False):
            pages = ["🔐 Login"]
        else:
            pages = [
                "💬 Chat",
                "📋 Variables",
                "⚙️ Settings",
                "🔐 Logout",
            ]

        selected_page = st.radio("Go to", pages, label_visibility="collapsed")
        st.markdown("---")

        if st.session_state.get("authenticated", False):
            st.markdown("### Session Info")
            st.caption(f"👤 User: {st.session_state.get('username')}")
            st.caption(f"🎭 Role: {st.session_state.get('user_role')}")

            llm_provider = st.session_state.get("llm_provider")
            if llm_provider:
                st.caption(f"🤖 LLM: {llm_provider}")

            message_count = len(st.session_state.get("messages", []))
            artifact_count = len(st.session_state.get("artifacts", []))
            st.caption(f"💬 Messages: {message_count}")
            st.caption(f"📦 Artifacts: {artifact_count}")

        st.markdown("---")
        st.caption(f"RePORTaLiN {_APP_VERSION}")
        st.caption("© 2025 RePORTaLiN Team")
        return selected_page


def render_welcome() -> None:
    """Render the fallback welcome page."""
    st.title("🔬 Welcome to RePORTaLiN")
    st.markdown(
        """
        ### Single-Study, Privacy-First RAG for Clinical Research

        RePORTaLiN is a retrieval-augmented generation system designed for
        secure analysis of one clinical research study. The runtime provides
        grounded retrieval, citations, deterministic variable warnings, and a
        pluggable LLM layer over a single processed study.

        #### Key Features

        - 🔍 **Grounded Retrieval**: Study-specific evidence with citations
        - 🤖 **Pluggable LLM**: OpenAI, Anthropic, Google, Ollama, or LlamaCpp
        - 🔐 **Secure by Design**: PHI sanitization, zone guards, encrypted keyvault
        - 📊 **Variable Registry**: Deterministic variable catalog with presence warnings
        - 🧪 **Single-Study Mode**: One processed study is always active

        #### Getting Started

        1. **Login** with your credentials
        2. **Configure** your LLM provider
        3. **Ask questions** about the active study
        4. **Review citations** and export findings
        """
    )

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Supported LLMs", "5", help="OpenAI, Anthropic, Google, Ollama, LlamaCpp")
    with col2:
        st.metric("Retrieval Mode", "Chunked", help="Chunked clean evidence for FAISS retrieval")
    with col3:
        st.metric(
            "Security Level",
            "High",
            help="PHI sanitization, zone guards, and encrypted keyvault mappings",
        )


def main() -> None:
    """Main application entrypoint."""
    load_css()
    init_session_state()

    selected_page = render_sidebar()

    if selected_page == "🔐 Login":
        from app.pages.login import render_login_page

        render_login_page()
        return

    if selected_page == "🔐 Logout":
        logout_user()
        st.rerun()
        return

    if selected_page == "💬 Chat":
        from app.pages.chat_page import render_chat_page

        render_chat_page()
        return

    if selected_page == "📋 Variables":
        from app.pages.variables_page import render_variables_page

        render_variables_page()
        return

    if selected_page == "⚙️ Settings":
        from app.pages.settings import render_settings_page

        render_settings_page()
        return

    render_welcome()


if __name__ == "__main__":
    main()
