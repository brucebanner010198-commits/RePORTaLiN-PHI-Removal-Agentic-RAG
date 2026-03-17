"""
RePORTaLiN v2.0 Streamlit Application (Single-Study Mode)

Main entry point for the web interface.
After login, users land directly in chat (no upload page, no study chooser).
The active study is auto-detected from data/raw/{STUDY_NAME}/ by config.py.

Usage:
    streamlit run app/main.py
"""

import sys
from pathlib import Path

# Ensure project root is on sys.path so `from app.pages…` and `from scripts…`
# resolve correctly regardless of how Streamlit is launched.
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import streamlit as st  # noqa: E402

# Page configuration - must be first Streamlit command
st.set_page_config(
    page_title="RePORTaLiN v2.0",
    page_icon="🔬",
    layout="wide",
    initial_sidebar_state="expanded",
    menu_items={
        "Get Help": "https://github.com/your-org/RePORTaLiN",
        "Report a bug": "https://github.com/your-org/RePORTaLiN/issues",
        "About": "RePORTaLiN v2.0 - Single-Study Privacy-First RAG for Clinical Research",
    },
)


def load_css():
    """Load custom CSS styling."""
    css_path = Path(__file__).parent / "static" / "styles.css"
    if css_path.exists():
        with open(css_path) as f:
            st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)


def init_session_state():
    """Initialize session state variables."""
    defaults = {
        # Authentication
        "authenticated": False,
        "user_role": None,  # "admin" | "analyst" | "clinician"
        "username": None,
        # Single-study mode — study is auto-detected from data/raw/, not user-selected
        "active_study_name": None,
        "active_study_path": None,
        # Configuration
        "setup_complete": False,
        "llm_provider": None,
        "llm_model": None,
        "global_index_path": None,
        "session_index_path": None,
        "user_data_path": None,
        "output_path": None,
        # Chat state
        "messages": [],
        "current_query": "",
        # Artifacts
        "artifacts": [],
        "exports": [],
        # RAG components (lazy loaded)
        "retriever": None,
        "llm_adapter": None,
    }

    for key, default_value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = default_value


def render_sidebar():
    """Render the sidebar navigation."""
    with st.sidebar:
        st.image("https://via.placeholder.com/150x50?text=RePORTaLiN", width=150)
        st.markdown("---")

        # Navigation
        st.markdown("### Navigation")

        # Determine available pages based on state
        if not st.session_state.authenticated:
            pages = ["🔐 Login"]
        elif not st.session_state.setup_complete:
            pages = ["⚙️ Setup Wizard", "🔐 Logout"]
        else:
            pages = [
                "💬 Chat",
                "📋 Variables",
                "📊 Analyst Dashboard",
                "⚙️ Settings",
                "🔐 Logout",
            ]

        selected_page = st.radio("Go to", pages, label_visibility="collapsed")

        st.markdown("---")

        # Session info
        if st.session_state.authenticated:
            st.markdown("### Session Info")
            st.caption(f"👤 User: {st.session_state.username}")
            st.caption(f"🎭 Role: {st.session_state.user_role}")

            if st.session_state.llm_provider:
                st.caption(f"🤖 LLM: {st.session_state.llm_provider}")

            msg_count = len(st.session_state.messages)
            st.caption(f"💬 Messages: {msg_count}")

        st.markdown("---")
        st.caption("RePORTaLiN v2.0")
        st.caption("© 2025 RePORTaLiN Team")

        return selected_page


def main():
    """Main application entry point."""

    # Load custom styles
    load_css()

    # Initialize session state
    init_session_state()

    # Render sidebar and get selected page
    selected_page = render_sidebar()

    # Route to appropriate page
    if selected_page == "🔐 Login":
        from app.pages.login import render_login_page

        render_login_page()

    elif selected_page == "🔐 Logout":
        # Clear session state
        for key in list(st.session_state.keys()):
            del st.session_state[key]
        st.rerun()

    elif selected_page == "⚙️ Setup Wizard":
        from app.pages.setup_wizard import render_setup_wizard

        render_setup_wizard()

    elif selected_page == "💬 Chat":
        from app.pages.chat_page import render_chat_page

        render_chat_page()

    elif selected_page == "📋 Variables":
        from app.pages.variables_page import render_variables_page

        render_variables_page()

    elif selected_page == "📊 Analyst Dashboard":
        from app.pages.analyst_dashboard import render_analyst_dashboard

        render_analyst_dashboard()

    elif selected_page == "⚙️ Settings":
        from app.pages.settings import render_settings

        render_settings()

    else:
        # Default: show welcome page
        render_welcome()


def render_welcome():
    """Render the welcome page."""
    st.title("🔬 Welcome to RePORTaLiN v2.0")

    st.markdown("""
    ### Single-Study, Privacy-First RAG for Clinical Research

    RePORTaLiN is a **Retrieval-Augmented Generation (RAG)** system designed for
    secure analysis of one clinical research study. The system provides
    study-specific RAG, grounded retrieval, citations, and deterministic warnings.
    **You provide the LLM; the system provides the study context.**

    #### Key Features

    - 🔍 **Grounded Retrieval**: Study-specific evidence with citations
    - 🤖 **Pluggable LLM**: Bring your own provider (OpenAI, Anthropic, Google, Ollama, LlamaCpp)
    - 🔐 **Secure by Design**: PHI sanitization, zone guards, encrypted keyvault
    - 📊 **Variable Registry**: Deterministic variable catalog with presence warnings
    - � **Study-Specific**: One study, fully processed, always available

    #### Getting Started

    1. **Login** with your credentials
    2. **Configure** your LLM provider (Setup Wizard)
    3. **Ask questions** about the study data
    4. **Analyze** and export your findings
    """)

    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric("Supported LLMs", "5", help="OpenAI, Anthropic, Google, Ollama, LlamaCpp")

    with col2:
        st.metric("Search Types", "Chunked", help="Document chunking for retrieval")

    with col3:
        st.metric(
            "Security Level", "High", help="PHI sanitization, zone guards, keyvault encryption"
        )


if __name__ == "__main__":
    main()
