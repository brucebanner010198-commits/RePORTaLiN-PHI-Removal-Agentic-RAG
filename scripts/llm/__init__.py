"""Canonical LLM package for RePORTaLiN.

This package contains the active provider adapters, factory helpers, sync bridge,
and thin callable builder for the single-study, privacy-first, local-first
runtime. It exposes:

- ``BaseLLMAdapter``, ``LLMMessage``, ``LLMResponse``, ``LLMProvider``
- provider adapters for ``openai``, ``anthropic``, ``google``, ``ollama``, and ``llamacpp``
- adapter-factory helpers for validated provider construction
- the sync wrapper used by blocking runtime surfaces
- the canonical ``get_llm_callable()`` thin client

Design rules:
- This package is the only supported LLM entry point.
- Provider dependencies remain optional and are imported lazily where possible.
- Package exports must reflect the current runtime only, not legacy phases.
- Google support targets the current ``google-genai`` SDK, not the legacy client.
"""

from __future__ import annotations

import importlib.util
import os

from .adapter_factory import (
    AdapterConfig,
    AdapterFactoryError,
    create_adapter,
    get_adapter,
    get_adapter_sync,
    get_provider_requirements,
    list_providers,
)
from .base_adapter import BaseAdapterError, BaseLLMAdapter, LLMMessage, LLMProvider, LLMResponse
from .llm_client import LLMClientConfigError, get_llm_callable, load_llm_config
from .sync_adapter import (
    MockLLMAdapter,
    SyncAdapterError,
    SyncLLMAdapter,
    create_sync_adapter,
    get_sync_adapter_blocking,
)


def _module_available(module_name: str) -> bool:
    """Return True when a Python module can be imported."""
    return importlib.util.find_spec(module_name) is not None


try:
    from .openai_adapter import OpenAIAdapter, OpenAIAdapterError
except ImportError:
    OpenAIAdapter = None  # type: ignore
    OpenAIAdapterError = None  # type: ignore

try:
    from .anthropic_adapter import AnthropicAdapter, AnthropicAdapterError
except ImportError:
    AnthropicAdapter = None  # type: ignore
    AnthropicAdapterError = None  # type: ignore

try:
    from .google_adapter import GoogleAdapter, GoogleAdapterError
except ImportError:
    GoogleAdapter = None  # type: ignore
    GoogleAdapterError = None  # type: ignore

try:
    from .ollama_adapter import OllamaAdapter, OllamaAdapterError
except ImportError:
    OllamaAdapter = None  # type: ignore
    OllamaAdapterError = None  # type: ignore

try:
    from .llamacpp_adapter import (
        LlamaCppAdapter,
        LlamaCppAdapterError,
        LlamaCppConfig,
        create_llamacpp_adapter,
    )
except ImportError:
    LlamaCppAdapter = None  # type: ignore
    LlamaCppAdapterError = None  # type: ignore
    LlamaCppConfig = None  # type: ignore
    create_llamacpp_adapter = None  # type: ignore


__all__ = [
    "AdapterConfig",
    "AdapterFactoryError",
    "BaseAdapterError",
    "BaseLLMAdapter",
    "LLMClientConfigError",
    "LLMMessage",
    "LLMProvider",
    "LLMResponse",
    "create_adapter",
    "get_adapter",
    "get_adapter_sync",
    "list_providers",
    "get_provider_requirements",
    "get_llm_callable",
    "load_llm_config",
    "SyncAdapterError",
    "SyncLLMAdapter",
    "MockLLMAdapter",
    "create_sync_adapter",
    "get_sync_adapter_blocking",
    "OpenAIAdapter",
    "OpenAIAdapterError",
    "AnthropicAdapter",
    "AnthropicAdapterError",
    "GoogleAdapter",
    "GoogleAdapterError",
    "OllamaAdapter",
    "OllamaAdapterError",
    "LlamaCppAdapter",
    "LlamaCppAdapterError",
    "LlamaCppConfig",
    "create_llamacpp_adapter",
    "get_default_provider",
    "is_provider_available",
    "get_available_providers",
]


def get_default_provider() -> str:
    """Return the default provider from environment or config, with local fallback."""
    provider = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if provider:
        return provider

    try:
        import config as app_config

        configured = str(getattr(app_config, "LLM_PROVIDER", "") or "").strip().lower()
        if configured:
            return configured
    except ImportError:
        pass

    return "llamacpp"


def is_provider_available(provider: str) -> bool:
    """Return True when the provider's runtime dependency is installed."""
    normalized = provider.strip().lower()
    if normalized == "openai":
        return _module_available("openai")
    if normalized == "anthropic":
        return _module_available("anthropic")
    if normalized == "google":
        return _module_available("google.genai")
    if normalized == "ollama":
        return _module_available("httpx")
    if normalized == "llamacpp":
        return _module_available("llama_cpp")
    if normalized == "custom":
        return _module_available("openai")
    if normalized == "vllm":
        return _module_available("openai")
    return False


def get_available_providers() -> list[str]:
    """Return supported providers whose runtime dependencies are installed."""
    return [provider for provider in list_providers() if is_provider_available(provider)]
