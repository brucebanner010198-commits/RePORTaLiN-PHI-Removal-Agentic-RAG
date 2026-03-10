"""
Settings Page

View and update session configuration.
"""

import streamlit as st


def render_settings():
    """Render the settings page."""

    st.title("⚙️ Settings")

    st.markdown("""
    View or change your current session settings.
    These apply only to the active session and are not persisted across restarts.
    """)

    # ── LLM Configuration ────────────────────────────────────────────────
    st.markdown("### 🤖 LLM Configuration")

    col1, col2 = st.columns(2)

    with col1:
        provider = st.selectbox(
            "LLM Provider",
            options=["openai", "anthropic", "google", "ollama", "llamacpp", "vllm"],
            index=_index_of(
                ["openai", "anthropic", "google", "ollama", "llamacpp", "vllm"],
                st.session_state.get("llm_provider"),
            ),
        )
        if provider != st.session_state.get("llm_provider"):
            st.session_state.llm_provider = provider
            # Reset the adapter so it is re-created on next query
            st.session_state.llm_adapter = None

    with col2:
        model = st.text_input(
            "Model Name",
            value=st.session_state.get("llm_model") or "",
            placeholder="e.g. gpt-4o, claude-3-5-sonnet-20241022",
        )
        if model != st.session_state.get("llm_model"):
            st.session_state.llm_model = model
            st.session_state.llm_adapter = None

    # ── Data Paths (read-only display) ───────────────────────────────────
    st.markdown("### 📂 Data Paths")

    paths = {
        "Global Index": st.session_state.get("global_index_path"),
        "Session Index": st.session_state.get("session_index_path"),
        "User Data": st.session_state.get("user_data_path"),
        "Output": st.session_state.get("output_path"),
    }

    for label, value in paths.items():
        st.text_input(label, value=value or "Not configured", disabled=True)

    st.caption("To change data paths, re-run the **Setup Wizard** from the sidebar.")

    # ── Session Info ─────────────────────────────────────────────────────
    st.markdown("### 📋 Session Info")

    info = {
        "Username": st.session_state.get("username"),
        "Role": st.session_state.get("user_role"),
        "Messages": len(st.session_state.get("messages", [])),
        "Artifacts": len(st.session_state.get("artifacts", [])),
    }

    for label, value in info.items():
        st.text(f"{label}: {value}")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _index_of(options: list, value) -> int:
    """Return the index of *value* in *options*, or 0 if not found."""
    try:
        return options.index(value)
    except (ValueError, TypeError):
        return 0
