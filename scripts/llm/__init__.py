"""LLM adapters package for multi-provider AI integration.

This package provides a unified interface for interacting with multiple Large
Language Model (LLM) providers including OpenAI, Anthropic, Google Gemini,
Ollama, and local GGUF models via llama-cpp-python. It implements the adapter
pattern to abstract away provider-specific APIs and provide consistent
messaging across all platforms.

Package Architecture:
    **Base Infrastructure** (base_adapter.py):
        - BaseLLMAdapter: Abstract base class for all adapters
        - LLMMessage: Standardized message format (role + content)
        - LLMResponse: Standardized response format
        - LLMProvider: Enum of supported providers

    **Provider Adapters**:
        - openai_adapter.py: OpenAI GPT models (GPT-4, GPT-3.5-turbo)
        - anthropic_adapter.py: Anthropic Claude models (Claude 3, Claude 2)
        - google_adapter.py: Google Gemini models
        - ollama_adapter.py: Local Ollama models
        - llamacpp_adapter.py: Local GGUF models via llama-cpp-python

    **Factory Functions** (adapter_factory.py):
        - create_adapter(): Sync factory for adapter creation
        - get_adapter(): Async factory for adapter creation
        - list_providers(): List all supported providers

Design Patterns:
    **Adapter Pattern**: Each provider (OpenAI, Anthropic, etc.) implements
    the same BaseLLMAdapter interface, allowing seamless switching between
    providers without code changes.

    **Factory Pattern**: The adapter_factory module provides centralized
    adapter instantiation with configuration from env/config.py.

    **Lazy Loading**: Provider-specific SDKs are imported only when that
    provider is requested, avoiding unnecessary dependencies.

Supported Providers:
    - **openai**: OpenAI GPT models (GPT-4, GPT-4-turbo, GPT-3.5-turbo)
    - **anthropic**: Anthropic Claude models (Claude 3 Opus/Sonnet/Haiku)
    - **google**: Google Gemini models (Gemini 1.5 Pro, Gemini Pro)
    - **ollama**: Local Ollama server (Llama 3, Mistral, Gemma, etc.)
    - **llamacpp**: Local GGUF models (Llama, Mistral, etc.)
    - **custom**: OpenAI-compatible custom endpoints

Environment Variables:
    Provider Selection:
        - LLM_PROVIDER: Provider name (openai, anthropic, google, ollama, llamacpp)

    OpenAI:
        - OPENAI_API_KEY: API key
        - OPENAI_MODEL: Model name (default: gpt-4)
        - OPENAI_BASE_URL: Custom endpoint (for Azure, proxies)

    Anthropic:
        - ANTHROPIC_API_KEY: API key
        - ANTHROPIC_MODEL: Model name (default: claude-3-5-sonnet)

    Google:
        - GOOGLE_API_KEY: API key
        - GOOGLE_MODEL: Model name (default: gemini-1.5-pro)

    Ollama:
        - OLLAMA_BASE_URL: Server URL (default: http://localhost:11434)
        - OLLAMA_MODEL: Model name (default: llama3:8b)

    LlamaCpp:
        - GGUF_MODEL_PATH: Path to GGUF model file
        - LLM_GPU_LAYERS: GPU layers (-1 for all, 0 for CPU)
        - LLM_CONTEXT_WINDOW: Context window size

Example:
    >>> # Auto-detect provider from environment
    >>> from scripts.llm import create_adapter
    >>> adapter = create_adapter()
    >>>
    >>> # Explicit provider
    >>> adapter = create_adapter(provider="openai", model="gpt-4")
    >>>
    >>> # Async usage
    >>> from scripts.llm import get_adapter, LLMMessage
    >>> adapter = await get_adapter(provider="anthropic")
    >>>
    >>> messages = [
    ...     LLMMessage(role='system', content='You are a helpful assistant.'),
    ...     LLMMessage(role='user', content='What is tuberculosis?')
    ... ]
    >>> response = await adapter.generate_chat(messages)
    >>> print(response.content)
    >>>
    >>> # Stream generation
    >>> async for chunk in adapter.stream_generate("Explain TB"):
    ...     print(chunk, end='', flush=True)

Notes:
    - Requires async/await for all adapter operations
    - Provider-specific packages are lazy-loaded
    - API keys must be set for cloud providers
    - Local providers (ollama, llamacpp) don't require API keys

See Also:
    scripts.llm.base_adapter: Abstract base class and types
    scripts.llm.adapter_factory: Adapter factory functions
    scripts.rag: RAG workflow integration
    config.py: Default configuration values
"""

from typing import Optional
import logging
import os

# Base classes and types
from .base_adapter import (
    BaseLLMAdapter,
    LLMMessage,
    LLMResponse,
    LLMProvider
)

# Adapter factory (main API)
from .adapter_factory import (
    AdapterConfig,
    create_adapter,
    get_adapter,
    get_adapter_sync,
    list_providers,
    get_provider_requirements,
)

# Sync adapter wrapper
from .sync_adapter import (
    SyncLLMAdapter,
    MockLLMAdapter,
    get_sync_adapter_blocking
)

# Unified thin client (Phase 9)
from .llm_client import get_llm_callable, load_llm_config

# Provider adapters (lazy-loaded in factory, but available for direct import)
# These will raise ImportError if their dependencies aren't installed
try:
    from .openai_adapter import OpenAIAdapter
except ImportError:
    OpenAIAdapter = None  # type: ignore

try:
    from .anthropic_adapter import AnthropicAdapter
except ImportError:
    AnthropicAdapter = None  # type: ignore

try:
    from .google_adapter import GoogleAdapter
except ImportError:
    GoogleAdapter = None  # type: ignore

try:
    from .ollama_adapter import OllamaAdapter
except ImportError:
    OllamaAdapter = None  # type: ignore

try:
    from .llamacpp_adapter import (
        LlamaCppAdapter,
        LlamaCppConfig,
        create_llamacpp_adapter
    )
except ImportError:
    LlamaCppAdapter = None  # type: ignore
    LlamaCppConfig = None  # type: ignore
    create_llamacpp_adapter = None  # type: ignore

logger = logging.getLogger(__name__)


# ============================================================================
# Package Exports
# ============================================================================

__all__ = [
    # Main API - Factory Functions
    "create_adapter",
    "get_adapter",
    "get_adapter_sync",
    "list_providers",
    "get_provider_requirements",
    "AdapterConfig",

    # Base classes and types
    "BaseLLMAdapter",
    "LLMMessage",
    "LLMResponse",
    "LLMProvider",

    # Sync adapter wrapper
    "SyncLLMAdapter",
    "MockLLMAdapter",
    "get_sync_adapter_blocking",

    # Unified thin client (Phase 9)
    "get_llm_callable",
    "load_llm_config",

    # Provider adapters (may be None if dependencies not installed)
    "OpenAIAdapter",
    "AnthropicAdapter",
    "GoogleAdapter",
    "OllamaAdapter",
    "LlamaCppAdapter",
    "LlamaCppConfig",
    "create_llamacpp_adapter",

    # Utility functions
    "get_default_provider",
    "is_provider_available",
    "get_available_providers",
]


# ============================================================================
# Convenience Functions
# ============================================================================

def get_default_provider() -> str:
    """Get the default LLM provider from environment or config.

    Returns:
        Provider name string
    """
    # Check environment first
    provider = os.environ.get("LLM_PROVIDER", "").lower()

    if provider:
        return provider

    # Try config module
    try:
        import config as app_config
        return getattr(app_config, 'LLM_PROVIDER', 'llamacpp').lower()
    except ImportError:
        pass

    # Default fallback
    return "llamacpp"


def is_provider_available(provider: str) -> bool:
    """Check if a provider's dependencies are installed.

    Args:
        provider: Provider name

    Returns:
        True if provider can be used
    """
    provider = provider.lower()

    try:
        if provider == "openai":
            import openai
            return True
        elif provider == "anthropic":
            import anthropic
            return True
        elif provider == "google":
            import google.generativeai
            return True
        elif provider == "ollama":
            import httpx
            return True
        elif provider == "llamacpp":
            import llama_cpp
            return True
        elif provider == "custom":
            import openai
            return True
        else:
            return False
    except ImportError:
        return False


def get_available_providers() -> list[str]:
    """Get list of providers with installed dependencies.

    Returns:
        List of available provider names
    """
    return [p for p in list_providers() if is_provider_available(p)]
