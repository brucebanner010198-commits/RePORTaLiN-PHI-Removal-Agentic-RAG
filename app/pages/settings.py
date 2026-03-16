"""
Settings Page

View and update session configuration.
"""

from pathlib import Path

import streamlit as st

# ── Canonical provider list from config (import-safe) ────────────────────
try:
    from config import LLM_PROVIDER_LABELS, SUPPORTED_LLM_PROVIDERS
except ImportError:
    SUPPORTED_LLM_PROVIDERS = ["openai", "anthropic", "google", "ollama", "llamacpp"]
    LLM_PROVIDER_LABELS = {
        "openai": "OpenAI (GPT-4, GPT-3.5)",
        "anthropic": "Anthropic (Claude 3.5 Sonnet)",
        "google": "Google (Gemini 1.5)",
        "ollama": "Ollama (Local Server)",
        "llamacpp": "LlamaCpp (Local GGUF)",
    }


def render_settings():
    """Render the settings page."""

    st.title("⚙️ Settings")

    st.markdown("""
    View or change your current session settings.
    These apply only to the active session and are not persisted across restarts.
    """)

    # ── LLM Configuration ────────────────────────────────────────────────
    st.markdown("### 🤖 LLM Configuration")

    provider = st.selectbox(
        "LLM Provider",
        options=SUPPORTED_LLM_PROVIDERS,
        index=_index_of(
            SUPPORTED_LLM_PROVIDERS,
            st.session_state.get("llm_provider"),
        ),
        format_func=lambda x: LLM_PROVIDER_LABELS.get(x, x),
    )
    if provider != st.session_state.get("llm_provider"):
        st.session_state.llm_provider = provider
        # Reset the adapter so it is re-created on next query
        st.session_state.llm_adapter = None

    # ── Provider-specific settings ───────────────────────────────────────
    if provider in ("openai", "anthropic", "google"):
        col1, col2 = st.columns(2)
        with col1:
            api_key = st.text_input(
                f"{LLM_PROVIDER_LABELS.get(provider, provider)} API Key",
                type="password",
                value=st.session_state.get(f"{provider}_api_key", ""),
                placeholder=f"Enter your {provider.title()} API key",
            )
            if api_key != st.session_state.get(f"{provider}_api_key"):
                st.session_state[f"{provider}_api_key"] = api_key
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

    elif provider == "ollama":
        col1, col2 = st.columns(2)
        with col1:
            base_url = st.text_input(
                "Ollama Server URL",
                value=st.session_state.get("ollama_base_url", "http://localhost:11434"),
                placeholder="http://localhost:11434",
            )
            if base_url != st.session_state.get("ollama_base_url"):
                st.session_state.ollama_base_url = base_url
                st.session_state.llm_adapter = None
        with col2:
            model = st.text_input(
                "Model Name",
                value=st.session_state.get("llm_model") or "",
                placeholder="llama3:8b",
            )
            if model != st.session_state.get("llm_model"):
                st.session_state.llm_model = model
                st.session_state.llm_adapter = None

    elif provider == "llamacpp":
        model_path = st.text_input(
            "GGUF Model Path",
            value=st.session_state.get("gguf_model_path", ""),
            placeholder="/path/to/model.gguf",
        )
        if model_path != st.session_state.get("gguf_model_path"):
            st.session_state.gguf_model_path = model_path
            st.session_state.llm_model = Path(model_path).stem if model_path else ""
            st.session_state.llm_adapter = None

        col1, col2, col3 = st.columns(3)
        with col1:
            ctx = st.number_input(
                "Context Window",
                min_value=512,
                max_value=32768,
                value=int(st.session_state.get("llm_context_window", 4096)),
                step=512,
            )
            if ctx != st.session_state.get("llm_context_window"):
                st.session_state.llm_context_window = ctx
                st.session_state.llm_adapter = None
        with col2:
            mt = st.number_input(
                "Max Tokens",
                min_value=64,
                max_value=8192,
                value=int(st.session_state.get("llm_max_tokens", 1024)),
                step=128,
            )
            if mt != st.session_state.get("llm_max_tokens"):
                st.session_state.llm_max_tokens = mt
                st.session_state.llm_adapter = None
        with col3:
            gl = st.number_input(
                "GPU Layers",
                min_value=-1,
                max_value=100,
                value=int(st.session_state.get("llm_gpu_layers", 0)),
            )
            if gl != st.session_state.get("llm_gpu_layers"):
                st.session_state.llm_gpu_layers = gl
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
