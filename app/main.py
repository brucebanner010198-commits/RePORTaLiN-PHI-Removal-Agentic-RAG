"""Canonical Streamlit entrypoint for the RePORTaLiN local runtime.

This module initializes the multipage Streamlit shell, applies global page
configuration, initializes session state, and routes the user through the
streamlined workflow:

    Login → LLM Configuration → Chat

Design rules:
- ``st.set_page_config(...)`` is called before any other Streamlit command.
- Global UI state lives in Streamlit session state and is initialized through
  the centralized session-state component.
- After login, the settings page is shown first so the researcher configures
  the LLM (provider, API key or local GGUF model) before chatting.
- Variable search is integrated into the chat sidebar — no separate page.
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
    """Render sidebar navigation and return the selected page label.

    Navigation adapts to the current session state:
    - Not authenticated → login only.
    - Authenticated but LLM not yet configured → settings only.
    - Authenticated and LLM configured → chat + settings + logout.
    """
    with st.sidebar:
        st.markdown("## 🔬 RePORTaLiN")
        st.markdown("---")

        if not st.session_state.get("authenticated", False):
            # Not logged in — show nothing in nav, login is forced below
            st.markdown("---")
            st.caption(f"RePORTaLiN {_APP_VERSION}")
            st.caption("© 2025 RePORTaLiN Team")
            return "🔐 Login"

        # Logged-in sidebar info
        st.markdown("### 👤 Session")
        st.caption(f"User: {st.session_state.get('username')}")
        st.caption(f"Role: {st.session_state.get('user_role')}")

        llm_provider = st.session_state.get("llm_provider")
        if llm_provider:
            st.caption(f"🤖 LLM: {llm_provider}")

        if not st.session_state.get("llm_configured", False):
            # LLM not configured yet — force settings first
            st.markdown("---")
            st.info("Configure your LLM to begin chatting.")
            st.markdown("---")
            st.caption(f"RePORTaLiN {_APP_VERSION}")
            st.caption("© 2025 RePORTaLiN Team")
            return "⚙️ Setup LLM"

        # Fully operational — show navigation
        st.markdown("---")
        st.markdown("### Navigation")
        pages = [
            "💬 Chat",
            "⚙️ Settings",
            "🔐 Logout",
        ]
        selected_page = st.radio("Go to", pages, label_visibility="collapsed")

        message_count = len(st.session_state.get("chat_history", []))
        if message_count:
            st.caption(f"💬 Messages: {message_count}")

        artifact_count = len(st.session_state.get("artifacts", []))
        if artifact_count:
            st.caption(f"📦 Artifacts: {artifact_count}")

        st.markdown("---")
        st.caption(f"RePORTaLiN {_APP_VERSION}")
        st.caption("© 2025 RePORTaLiN Team")
        return selected_page


def main() -> None:
    """Main application entrypoint."""
    load_css()
    init_session_state()

    selected_page = render_sidebar()

    # ---- Not authenticated → Login ----
    if selected_page == "🔐 Login":
        from app.pages.login import render_login_page

        render_login_page()
        return

    # ---- Logout ----
    if selected_page == "🔐 Logout":
        logout_user()
        st.session_state.llm_configured = False
        st.rerun()
        return

    # ---- First-run LLM setup (mandatory after login) ----
    if selected_page == "⚙️ Setup LLM":
        from app.pages.settings import render_settings_page

        render_settings_page(first_run=True)
        return

    # ---- Chat (main workspace) ----
    if selected_page == "💬 Chat":
        from app.pages.chat_page import render_chat_page

        render_chat_page()
        return

    # ---- Settings (subsequent visits) ----
    if selected_page == "⚙️ Settings":
        from app.pages.settings import render_settings_page

        render_settings_page(first_run=False)
        return


if __name__ == "__main__":
    main()
