"""Canonical settings page for the RePORTaLiN Streamlit runtime.

This page lets the user inspect and update session-scoped runtime settings for
LLM provider selection and provider-specific parameters. It does not persist
configuration to disk and does not read or write study/runtime files directly.

Design rules:
- Settings are stored in Streamlit session state for the active session only.
- Provider labels and supported options come from ``config`` when available.
- Widget defaults are read from session state on each rerun.
- Changing provider settings resets the cached ``llm_adapter`` so the next
  query recreates it with fresh parameters.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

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


def _index_of(options: list[Any], value: Any) -> int:
    """Return the index of *value* in *options*, or 0 if not found."""
    try:
        return options.index(value)
    except (ValueError, TypeError):
        return 0


def _set_if_changed(key: str, value: Any) -> bool:
    """Store *value* in session state if it changed.

    Returns ``True`` when the value changed.
    """
    if st.session_state.get(key) != value:
        st.session_state[key] = value
        st.session_state.llm_adapter = None
        return True
    return False


def _render_api_provider_settings(provider: str) -> None:
    """Render settings for API-backed providers."""
    col1, col2 = st.columns(2)

    with col1:
        api_key = st.text_input(
            f"{LLM_PROVIDER_LABELS.get(provider, provider)} API Key",
            type="password",
            value=st.session_state.get(f"{provider}_api_key", ""),
            placeholder=f"Enter your {provider.title()} API key",
            key=f"settings_{provider}_api_key",
        )
        _set_if_changed(f"{provider}_api_key", api_key)

    with col2:
        model = st.text_input(
            "Model Name",
            value=st.session_state.get("llm_model") or "",
            placeholder="e.g. gpt-4o, claude-3-5-sonnet-20241022, gemini-1.5-pro",
            key=f"settings_{provider}_model",
        )
        _set_if_changed("llm_model", model)


def _render_ollama_settings() -> None:
    """Render settings for the Ollama provider."""
    col1, col2 = st.columns(2)

    with col1:
        base_url = st.text_input(
            "Ollama Server URL",
            value=st.session_state.get("ollama_base_url", "http://localhost:11434"),
            placeholder="http://localhost:11434",
            key="settings_ollama_base_url",
        )
        _set_if_changed("ollama_base_url", base_url)

    with col2:
        model = st.text_input(
            "Model Name",
            value=st.session_state.get("llm_model") or "",
            placeholder="llama3:8b",
            key="settings_ollama_model",
        )
        _set_if_changed("llm_model", model)


def _render_llamacpp_settings() -> None:
    """Render settings for the local LlamaCpp provider."""
    model_path = st.text_input(
        "GGUF Model Path",
        value=st.session_state.get("gguf_model_path", ""),
        placeholder="/path/to/model.gguf",
        key="settings_gguf_model_path",
    )
    if _set_if_changed("gguf_model_path", model_path):
        st.session_state.llm_model = Path(model_path).stem if model_path else ""

    col1, col2, col3 = st.columns(3)
    with col1:
        context_window = st.number_input(
            "Context Window",
            min_value=512,
            max_value=32768,
            value=int(st.session_state.get("llm_context_window", 4096)),
            step=512,
            key="settings_llm_context_window",
        )
        _set_if_changed("llm_context_window", int(context_window))

    with col2:
        max_tokens = st.number_input(
            "Max Tokens",
            min_value=64,
            max_value=8192,
            value=int(st.session_state.get("llm_max_tokens", 1024)),
            step=128,
            key="settings_llm_max_tokens",
        )
        _set_if_changed("llm_max_tokens", int(max_tokens))

    with col3:
        gpu_layers = st.number_input(
            "GPU Layers",
            min_value=-1,
            max_value=100,
            value=int(st.session_state.get("llm_gpu_layers", 0)),
            step=1,
            key="settings_llm_gpu_layers",
        )
        _set_if_changed("llm_gpu_layers", int(gpu_layers))


def render_settings_page() -> None:
    """Render the settings page."""
    st.title("⚙️ Settings")

    st.markdown(
        """
        View or change your current session settings.
        These apply only to the active session and are not persisted across restarts.
        """
    )

    st.markdown("### 🤖 LLM Configuration")

    provider = st.selectbox(
        "LLM Provider",
        options=SUPPORTED_LLM_PROVIDERS,
        index=_index_of(SUPPORTED_LLM_PROVIDERS, st.session_state.get("llm_provider")),
        format_func=lambda option: LLM_PROVIDER_LABELS.get(option, option),
        key="settings_llm_provider",
    )
    _set_if_changed("llm_provider", provider)

    if provider in {"openai", "anthropic", "google"}:
        _render_api_provider_settings(provider)
    elif provider == "ollama":
        _render_ollama_settings()
    elif provider == "llamacpp":
        _render_llamacpp_settings()

    st.markdown("### 📂 Data Paths")
    paths = {
        "Global Index": st.session_state.get("global_index_path"),
        "Session Index": st.session_state.get("session_index_path"),
        "User Data": st.session_state.get("user_data_path"),
        "Output": st.session_state.get("output_path"),
    }
    for label, value in paths.items():
        st.text_input(
            label,
            value=value or "Not configured",
            disabled=True,
            key=f"settings_readonly_{label.lower().replace(' ', '_')}",
        )

    st.caption("To change data paths, re-run the **Setup Wizard** from the sidebar.")

    st.markdown("### 📋 Session Info")
    info = {
        "Username": st.session_state.get("username"),
        "Role": st.session_state.get("user_role"),
        "Messages": len(st.session_state.get("messages", [])),
        "Artifacts": len(st.session_state.get("artifacts", [])),
    }
    for label, value in info.items():
        st.text(f"{label}: {value}")


# Backward-compatible alias for any existing imports.
render_settings = render_settings_page


__all__ = ["render_settings", "render_settings_page"]
