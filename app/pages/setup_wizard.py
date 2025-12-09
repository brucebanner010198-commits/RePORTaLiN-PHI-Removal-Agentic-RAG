"""
Setup Wizard

Step-by-step configuration for LLM provider and data sources.
"""

import streamlit as st
from pathlib import Path
import sys

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def render_setup_wizard():
    """Render the setup wizard page."""

    st.title("⚙️ Setup Wizard")
    st.markdown("Configure your LLM provider and data sources to get started.")

    # Progress indicator
    steps = ["LLM Provider", "Data Sources", "Verification"]
    current_step = st.session_state.get("setup_step", 0)

    # Step indicator
    cols = st.columns(len(steps))
    for i, (col, step) in enumerate(zip(cols, steps)):
        with col:
            if i < current_step:
                st.success(f"✅ {step}")
            elif i == current_step:
                st.info(f"🔵 {step}")
            else:
                st.markdown(f"⚪ {step}")

    st.markdown("---")

    # Render current step
    if current_step == 0:
        render_llm_config_step()
    elif current_step == 1:
        render_data_config_step()
    elif current_step == 2:
        render_verification_step()


def render_llm_config_step():
    """Step 1: Configure LLM provider."""

    st.subheader("Step 1: Configure LLM Provider")

    st.markdown("""
    Select your LLM provider and configure the connection settings.

    **Available Providers:**
    - **OpenAI**: GPT-4, GPT-3.5-turbo (requires API key)
    - **Anthropic**: Claude 3.5 Sonnet, Claude 3 (requires API key)
    - **Google**: Gemini 1.5 Pro (requires API key)
    - **Ollama**: Local Ollama server (no API key required)
    - **LlamaCpp**: Local GGUF model (no API key required)
    """)

    # Provider selection
    provider = st.selectbox(
        "Select LLM Provider",
        options=["openai", "anthropic", "google", "ollama", "llamacpp"],
        format_func=lambda x: {
            "openai": "OpenAI (GPT-4, GPT-3.5)",
            "anthropic": "Anthropic (Claude 3.5)",
            "google": "Google (Gemini 1.5)",
            "ollama": "Ollama (Local Server)",
            "llamacpp": "LlamaCpp (Local GGUF)"
        }.get(x, x)
    )

    st.session_state.llm_provider = provider

    # Provider-specific configuration
    if provider in ["openai", "anthropic", "google"]:
        api_key = st.text_input(
            f"{provider.title()} API Key",
            type="password",
            placeholder=f"Enter your {provider.title()} API key"
        )
        st.session_state[f"{provider}_api_key"] = api_key

        if provider == "openai":
            model = st.selectbox(
                "Model",
                options=["gpt-4-turbo", "gpt-4", "gpt-3.5-turbo"],
                index=0
            )
        elif provider == "anthropic":
            model = st.selectbox(
                "Model",
                options=["claude-3-5-sonnet-20241022", "claude-3-opus-20240229", "claude-3-sonnet-20240229"],
                index=0
            )
        elif provider == "google":
            model = st.selectbox(
                "Model",
                options=["gemini-1.5-pro", "gemini-1.5-flash", "gemini-pro"],
                index=0
            )

        st.session_state.llm_model = model

    elif provider == "ollama":
        base_url = st.text_input(
            "Ollama Server URL",
            value="http://localhost:11434",
            placeholder="http://localhost:11434"
        )
        model = st.text_input(
            "Model Name",
            value="llama3:8b",
            placeholder="llama3:8b"
        )
        st.session_state.ollama_base_url = base_url
        st.session_state.llm_model = model

    elif provider == "llamacpp":
        # Check for default model path
        default_model = PROJECT_ROOT / "models" / "Meta-Llama-3-8B-Instruct.Q4_K_M.gguf"

        model_path = st.text_input(
            "GGUF Model Path",
            value=str(default_model) if default_model.exists() else "",
            placeholder="/path/to/model.gguf"
        )

        col1, col2 = st.columns(2)
        with col1:
            context_window = st.number_input(
                "Context Window",
                min_value=512,
                max_value=32768,
                value=4096,
                step=512
            )
        with col2:
            gpu_layers = st.number_input(
                "GPU Layers (-1 for all)",
                min_value=-1,
                max_value=100,
                value=-1
            )

        st.session_state.gguf_model_path = model_path
        st.session_state.llm_context_window = context_window
        st.session_state.llm_gpu_layers = gpu_layers
        st.session_state.llm_model = Path(model_path).stem if model_path else "unknown"

    # Navigation buttons
    st.markdown("---")
    col1, col2 = st.columns([3, 1])

    with col2:
        if st.button("Next →", type="primary", use_container_width=True):
            # Validate configuration
            if provider in ["openai", "anthropic", "google"]:
                if not st.session_state.get(f"{provider}_api_key"):
                    st.error(f"Please enter your {provider.title()} API key.")
                    return
            elif provider == "llamacpp":
                model_path = st.session_state.get("gguf_model_path", "")
                if not model_path or not Path(model_path).exists():
                    st.error("Please enter a valid GGUF model path.")
                    return

            st.session_state.setup_step = 1
            st.rerun()


def render_data_config_step():
    """Step 2: Configure data sources."""

    st.subheader("Step 2: Configure Data Sources")

    st.markdown("""
    Configure paths to your data indexes and user data.

    **Index Types:**
    - **Global Index**: Pre-built index of study protocols and documentation (read-only)
    - **Session Index**: Temporary index for BYO-Data (created per session)
    """)

    # Global index configuration
    st.markdown("### Global Index (Read-Only)")

    default_global = PROJECT_ROOT / "cache" / "global_index"
    global_index_path = st.text_input(
        "Global Index Path",
        value=str(default_global) if default_global.exists() else "",
        placeholder="/path/to/global_index"
    )
    st.session_state.global_index_path = global_index_path

    # Check if global index exists
    if global_index_path and Path(global_index_path).exists():
        st.success("✅ Global index found")

        # Show index info
        faiss_path = Path(global_index_path) / "faiss.index"
        bm25_path = Path(global_index_path) / "bm25.pkl"

        col1, col2 = st.columns(2)
        with col1:
            if faiss_path.exists():
                st.caption(f"FAISS: {faiss_path.stat().st_size / 1024:.1f} KB")
            else:
                st.caption("FAISS: Not found")
        with col2:
            if bm25_path.exists():
                st.caption(f"BM25: {bm25_path.stat().st_size / 1024:.1f} KB")
            else:
                st.caption("BM25: Not found")
    elif global_index_path:
        st.warning("⚠️ Global index not found at this path")

    # User data configuration
    st.markdown("### User Data (BYO-Data)")

    default_data = PROJECT_ROOT / "data"
    user_data_path = st.text_input(
        "User Data Path",
        value=str(default_data) if default_data.exists() else "",
        placeholder="/path/to/user/data"
    )
    st.session_state.user_data_path = user_data_path

    if user_data_path and Path(user_data_path).exists():
        st.success("✅ User data directory found")

        # Count files
        data_path = Path(user_data_path)
        csv_count = len(list(data_path.rglob("*.csv")))
        xlsx_count = len(list(data_path.rglob("*.xlsx")))
        pdf_count = len(list(data_path.rglob("*.pdf")))

        col1, col2, col3 = st.columns(3)
        col1.metric("CSV Files", csv_count)
        col2.metric("Excel Files", xlsx_count)
        col3.metric("PDF Files", pdf_count)
    elif user_data_path:
        st.warning("⚠️ User data directory not found")

    # Output configuration
    st.markdown("### Output Directory")

    default_output = PROJECT_ROOT / "output"
    output_path = st.text_input(
        "Output Path",
        value=str(default_output),
        placeholder="/path/to/output"
    )
    st.session_state.output_path = output_path

    # Navigation buttons
    st.markdown("---")
    col1, col2, col3 = st.columns([1, 2, 1])

    with col1:
        if st.button("← Back", use_container_width=True):
            st.session_state.setup_step = 0
            st.rerun()

    with col3:
        if st.button("Next →", type="primary", use_container_width=True):
            st.session_state.setup_step = 2
            st.rerun()


def render_verification_step():
    """Step 3: Verify configuration and complete setup."""

    st.subheader("Step 3: Verify Configuration")

    st.markdown("Review your configuration before completing setup.")

    # Configuration summary
    st.markdown("### Configuration Summary")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("**LLM Configuration**")
        st.markdown(f"- Provider: `{st.session_state.llm_provider}`")
        st.markdown(f"- Model: `{st.session_state.llm_model}`")

        if st.session_state.llm_provider == "llamacpp":
            st.markdown(f"- Context Window: `{st.session_state.get('llm_context_window', 4096)}`")
            st.markdown(f"- GPU Layers: `{st.session_state.get('llm_gpu_layers', -1)}`")

    with col2:
        st.markdown("**Data Configuration**")
        st.markdown(f"- Global Index: `{st.session_state.global_index_path or 'Not set'}`")
        st.markdown(f"- User Data: `{st.session_state.user_data_path or 'Not set'}`")
        st.markdown(f"- Output: `{st.session_state.output_path or 'Not set'}`")

    # Test connection
    st.markdown("### Connection Test")

    if st.button("🔍 Test LLM Connection"):
        with st.spinner("Testing connection..."):
            success, message = test_llm_connection()

            if success:
                st.success(f"✅ {message}")
            else:
                st.error(f"❌ {message}")

    # Navigation buttons
    st.markdown("---")
    col1, col2, col3 = st.columns([1, 2, 1])

    with col1:
        if st.button("← Back", use_container_width=True):
            st.session_state.setup_step = 1
            st.rerun()

    with col3:
        if st.button("✅ Complete Setup", type="primary", use_container_width=True):
            # Mark setup as complete
            st.session_state.setup_complete = True
            st.session_state.setup_step = 0

            st.success("🎉 Setup complete! Redirecting to chat...")
            st.balloons()
            st.rerun()


def test_llm_connection():
    """Test the LLM connection with current configuration.

    Returns:
        Tuple of (success, message)
    """
    try:
        provider = st.session_state.llm_provider

        if provider == "llamacpp":
            model_path = st.session_state.get("gguf_model_path", "")
            if not model_path or not Path(model_path).exists():
                return False, "GGUF model file not found"

            # Just verify the file exists for now
            # Full model loading test would be too slow
            return True, f"Model file found: {Path(model_path).name}"

        elif provider == "ollama":
            import httpx
            base_url = st.session_state.get("ollama_base_url", "http://localhost:11434")

            try:
                response = httpx.get(f"{base_url}/api/tags", timeout=5.0)
                if response.status_code == 200:
                    return True, "Connected to Ollama server"
                else:
                    return False, f"Ollama returned status {response.status_code}"
            except Exception as e:
                return False, f"Could not connect to Ollama: {e}"

        elif provider in ["openai", "anthropic", "google"]:
            api_key = st.session_state.get(f"{provider}_api_key", "")
            if not api_key:
                return False, "API key not configured"

            # Just verify API key format for now
            if provider == "openai" and api_key.startswith("sk-"):
                return True, "OpenAI API key format valid"
            elif provider == "anthropic" and api_key.startswith("sk-ant"):
                return True, "Anthropic API key format valid"
            elif provider == "google":
                return True, "Google API key configured"
            else:
                return True, f"{provider.title()} API key configured"

        return False, "Unknown provider"

    except Exception as e:
        return False, f"Error: {str(e)}"
