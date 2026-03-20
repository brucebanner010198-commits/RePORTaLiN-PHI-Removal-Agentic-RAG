"""Canonical LLM adapter factory for RePORTaLiN.

This module is the single supported provider-factory entry point for the active
single-study, privacy-first, local-first runtime. It resolves provider
configuration from explicit arguments first, then environment variables, then
``config.py`` defaults, and finally constructs the appropriate adapter class by
lazy-importing provider-specific implementations.

Supported providers:
- ``openai``
- ``anthropic``
- ``google``
- ``ollama``
- ``llamacpp``
- ``custom`` (OpenAI-compatible endpoint)

Design rules:
- Provider selection must be explicit and validated.
- Provider-specific secrets must never be logged.
- Adapter creation must fail fast on malformed configuration.
- Lazy imports are kept so optional provider dependencies remain optional.
"""

import os
from dataclasses import dataclass, field
from typing import Any

from scripts.utils import logging_system as log

from .base_adapter import BaseLLMAdapter, LLMProvider

logger = log.get_logger(__name__)


__all__ = [
    "AdapterConfig",
    "AdapterFactoryError",
    "create_adapter",
    "get_adapter",
    "get_adapter_sync",
    "list_providers",
    "get_provider_requirements",
]


class AdapterFactoryError(ValueError):
    """Raised when provider selection or adapter configuration is invalid."""


_SUPPORTED_FACTORY_PROVIDERS = tuple(dict.fromkeys([p.value for p in LLMProvider] + ["custom"]))


def _normalize_provider(provider: str | None) -> str | None:
    """Normalize provider input to a validated lowercase identifier."""
    if provider is None:
        return None
    normalized = provider.strip().lower()
    if not normalized:
        return None
    if normalized not in _SUPPORTED_FACTORY_PROVIDERS:
        raise AdapterFactoryError(
            f"Unsupported LLM provider: {normalized}. Supported providers: {', '.join(_SUPPORTED_FACTORY_PROVIDERS)}"
        )
    return normalized


def _get_int_env(name: str, default: int) -> int:
    """Load an integer environment variable with a fail-fast error on invalid input."""
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise AdapterFactoryError(f"Environment variable {name} must be an integer") from exc


def _get_float_env(name: str, default: float) -> float:
    """Load a float environment variable with a fail-fast error on invalid input."""
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise AdapterFactoryError(f"Environment variable {name} must be a float") from exc


def _redacted_target(provider: str, adapter_kwargs: dict[str, Any]) -> str:
    """Return a safe log label for the selected model target without leaking secrets."""
    if provider == "llamacpp":
        model_path = adapter_kwargs.get("model_path")
        if isinstance(model_path, str) and model_path:
            return os.path.basename(model_path)
        return "<unset-model-path>"
    model = adapter_kwargs.get("model")
    if isinstance(model, str) and model:
        return model
    return "default"


def _validate_required_settings(provider: str, adapter_kwargs: dict[str, Any]) -> None:
    """Fail fast when a provider-specific required setting is missing."""
    if provider in {"openai", "anthropic", "google"} and not adapter_kwargs.get("api_key"):
        raise AdapterFactoryError(f"{provider} provider requires api_key")
    if provider == "llamacpp" and not adapter_kwargs.get("model_path"):
        raise AdapterFactoryError("llamacpp provider requires model_path")
    if provider == "custom":
        if not adapter_kwargs.get("api_key"):
            raise AdapterFactoryError("custom provider requires api_key")
        if not adapter_kwargs.get("base_url"):
            raise AdapterFactoryError("custom provider requires base_url")


@dataclass(slots=True)
class AdapterConfig:
    """Configuration for LLM adapter creation.

    This dataclass holds all configuration options for creating an LLM adapter.
    It supports all providers and their specific options.

    Attributes:
        provider: LLM provider name (openai, anthropic, google, ollama, llamacpp)
        api_key: API key for cloud providers
        model: Model name or identifier
        base_url: Custom API endpoint URL
        timeout: Request timeout in seconds
        max_retries: Maximum retry attempts

        # Provider-specific options
        model_path: Path to GGUF model (llamacpp)
        n_gpu_layers: GPU layers for llamacpp
        n_ctx: Context window size
        organization: OpenAI organization ID
        safety_settings: Google AI safety settings

    Example:
        >>> config = AdapterConfig(
        ...     provider="openai",
        ...     model="gpt-4",
        ...     temperature=0.5
        ... )
        >>> adapter = create_adapter(config=config)
    """

    provider: str | None = None
    api_key: str | None = None
    model: str | None = None
    base_url: str | None = None
    timeout: int = 60
    max_retries: int = 3

    # Generation defaults
    temperature: float = 0.7
    max_tokens: int = 1024
    top_p: float = 0.95
    top_k: int = 40

    # LlamaCpp specific
    model_path: str | None = None
    n_gpu_layers: int = 0
    n_ctx: int = 4096
    n_threads: int | None = None
    n_batch: int = 512
    use_mmap: bool = True
    use_mlock: bool = False

    # OpenAI specific
    organization: str | None = None

    # Google specific
    safety_settings: dict | None = None

    # Extra options
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_env(cls, provider: str | None = None) -> "AdapterConfig":
        """Create config from environment variables.

        Args:
            provider: Override provider (default: from LLM_PROVIDER env)

        Returns:
            AdapterConfig populated from environment
        """
        provider = _normalize_provider(provider or os.environ.get("LLM_PROVIDER", ""))

        config = cls(provider=provider)

        # Load provider-specific env vars
        if provider == "openai":
            config.api_key = os.environ.get("OPENAI_API_KEY")
            config.model = os.environ.get("OPENAI_MODEL", "gpt-4")
            config.base_url = os.environ.get("OPENAI_BASE_URL")
            config.organization = os.environ.get("OPENAI_ORGANIZATION")

        elif provider == "anthropic":
            config.api_key = os.environ.get("ANTHROPIC_API_KEY")
            config.model = os.environ.get("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022")
            config.base_url = os.environ.get("ANTHROPIC_BASE_URL")

        elif provider == "google":
            config.api_key = os.environ.get("GOOGLE_API_KEY")
            config.model = os.environ.get("GOOGLE_MODEL", "gemini-1.5-pro")

        elif provider == "ollama":
            config.base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
            config.model = os.environ.get("OLLAMA_MODEL", "llama3:8b")

        elif provider == "llamacpp":
            config.model_path = os.environ.get("GGUF_MODEL_PATH")
            config.n_gpu_layers = _get_int_env("LLM_GPU_LAYERS", 0)
            config.n_ctx = _get_int_env("LLM_CONTEXT_WINDOW", 4096)

        # Common settings
        config.timeout = _get_int_env("LLM_TIMEOUT", 60)
        config.temperature = _get_float_env("LLM_TEMPERATURE", 0.7)
        config.max_tokens = _get_int_env("LLM_MAX_TOKENS", 1024)

        return config

    @classmethod
    def from_config_module(cls, provider: str | None = None) -> "AdapterConfig":
        """Create config from config.py module.

        Args:
            provider: Override provider (default: from config.LLM_PROVIDER)

        Returns:
            AdapterConfig populated from config module
        """
        try:
            import config as app_config
        except ImportError:
            logger.warning("config.py not found, using defaults")
            return cls.from_env(provider)

        # Empty string means "not yet configured" — do NOT fall back to
        # any single provider here.  Let the caller handle the empty case.
        provider = _normalize_provider(provider or getattr(app_config, "LLM_PROVIDER", "") or "")

        config = cls(provider=provider)

        # Load provider-specific settings from config module
        if provider == "openai":
            config.api_key = getattr(app_config, "OPENAI_API_KEY", None)
            config.model = getattr(app_config, "OPENAI_MODEL", "gpt-4")
            config.base_url = getattr(app_config, "OPENAI_BASE_URL", None)
            config.organization = getattr(app_config, "OPENAI_ORGANIZATION", None)

        elif provider == "anthropic":
            config.api_key = getattr(app_config, "ANTHROPIC_API_KEY", None)
            config.model = getattr(app_config, "ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022")
            config.base_url = getattr(app_config, "ANTHROPIC_BASE_URL", None)

        elif provider == "google":
            config.api_key = getattr(app_config, "GOOGLE_API_KEY", None)
            config.model = getattr(app_config, "GOOGLE_MODEL", "gemini-1.5-pro")

        elif provider == "ollama":
            config.base_url = getattr(app_config, "OLLAMA_BASE_URL", "http://localhost:11434")
            config.model = getattr(app_config, "OLLAMA_MODEL", "llama3:8b")

        elif provider == "llamacpp":
            config.model_path = getattr(app_config, "GGUF_MODEL_PATH", None)
            config.n_gpu_layers = getattr(app_config, "LLM_GPU_LAYERS", 0)
            config.n_ctx = getattr(app_config, "LLM_CONTEXT_WINDOW", 4096)
            config.n_threads = getattr(app_config, "LLM_CPU_THREADS", None)
            config.n_batch = getattr(app_config, "LLM_BATCH_SIZE", 512)
            config.use_mmap = getattr(app_config, "LLM_USE_MMAP", True)
            config.use_mlock = getattr(app_config, "LLM_USE_MLOCK", False)

        # Common settings (apply regardless of provider)
        config.temperature = getattr(app_config, "LLM_TEMPERATURE", 0.7)
        config.max_tokens = getattr(app_config, "LLM_MAX_TOKENS", 1024)
        config.top_p = getattr(app_config, "LLM_TOP_P", 0.95)
        config.top_k = getattr(app_config, "LLM_TOP_K", 40)

        return config


def _get_adapter_class(provider: str) -> type[BaseLLMAdapter]:
    """Get adapter class for provider (lazy import).

    Args:
        provider: Provider name

    Returns:
        Adapter class

    Raises:
        AdapterFactoryError: If provider not supported
        ImportError: If provider dependencies not installed
    """
    provider = _normalize_provider(provider)
    if not provider:
        raise AdapterFactoryError("LLM provider not specified")

    if provider == "openai":
        from .openai_adapter import OpenAIAdapter

        return OpenAIAdapter

    elif provider == "anthropic":
        from .anthropic_adapter import AnthropicAdapter

        return AnthropicAdapter

    elif provider == "google":
        from .google_adapter import GoogleAdapter

        return GoogleAdapter

    elif provider == "ollama":
        from .ollama_adapter import OllamaAdapter

        return OllamaAdapter

    elif provider == "llamacpp":
        from .llamacpp_adapter import LlamaCppAdapter

        return LlamaCppAdapter

    elif provider == "custom":
        # Custom provider uses OpenAI adapter with custom base_url
        from .openai_adapter import OpenAIAdapter

        return OpenAIAdapter

    valid = list_providers()
    raise AdapterFactoryError(
        f"Unsupported LLM provider: {provider}. Supported providers: {', '.join(valid)}"
    )


def create_adapter(
    provider: str | None = None, config: AdapterConfig | None = None, **kwargs
) -> BaseLLMAdapter:
    """Create an LLM adapter based on provider and configuration.

    This is the main factory function for creating LLM adapters. It supports
    dynamic provider selection from environment, config, or explicit parameters.

    Args:
        provider: Provider name (openai, anthropic, google, ollama, llamacpp)
            If None, uses LLM_PROVIDER env var or config.py setting.
        config: AdapterConfig object with all settings
            If None, config is auto-loaded from environment/config.py.
        **kwargs: Provider-specific options passed to adapter constructor.
            These override config settings.

    Returns:
        BaseLLMAdapter: Configured adapter instance

    Raises:
        ValueError: If provider not specified or unsupported
        ImportError: If provider dependencies not installed

    Example:
        >>> # Auto-detect provider from environment
        >>> adapter = create_adapter()

        >>> # Explicit provider
        >>> adapter = create_adapter(provider="openai", model="gpt-4")

        >>> # With full config
        >>> config = AdapterConfig(provider="anthropic", model="claude-3-opus")
        >>> adapter = create_adapter(config=config)

        >>> # Override config with kwargs
        >>> adapter = create_adapter(provider="ollama", model="mistral:7b")
    """
    # Build config from various sources
    if config is None:
        # Try environment first, then config module
        config = AdapterConfig.from_env(provider)

        if not config.provider:
            config = AdapterConfig.from_config_module(provider)

    # Override with explicit provider
    if provider is not None:
        config.provider = _normalize_provider(provider)

    # Validate provider is set
    if not config.provider:
        raise AdapterFactoryError(
            "LLM provider not specified. Set LLM_PROVIDER, configure config.py, or pass provider explicitly."
        )

    # Get adapter class
    adapter_class = _get_adapter_class(config.provider)

    # Build constructor kwargs
    adapter_kwargs = {
        "timeout": config.timeout,
        "max_retries": config.max_retries,
    }

    # Add provider-specific options
    if config.provider == "openai":
        adapter_kwargs.update(
            {
                "api_key": kwargs.get("api_key", config.api_key),
                "model": kwargs.get("model", config.model),
                "base_url": kwargs.get("base_url", config.base_url),
                "organization": kwargs.get("organization", config.organization),
            }
        )

    elif config.provider == "anthropic":
        adapter_kwargs.update(
            {
                "api_key": kwargs.get("api_key", config.api_key),
                "model": kwargs.get("model", config.model),
                "base_url": kwargs.get("base_url", config.base_url),
            }
        )

    elif config.provider == "google":
        adapter_kwargs.update(
            {
                "api_key": kwargs.get("api_key", config.api_key),
                "model": kwargs.get("model", config.model),
                "safety_settings": kwargs.get("safety_settings", config.safety_settings),
            }
        )

    elif config.provider == "ollama":
        adapter_kwargs.update(
            {
                "model": kwargs.get("model", config.model),
                "base_url": kwargs.get("base_url", config.base_url),
                "temperature": kwargs.get("temperature", config.temperature),
                "top_p": kwargs.get("top_p", config.top_p),
                "top_k": kwargs.get("top_k", config.top_k),
            }
        )

    elif config.provider == "llamacpp":
        adapter_kwargs.update(
            {
                "model_path": kwargs.get("model_path", config.model_path),
                "n_gpu_layers": kwargs.get("n_gpu_layers", config.n_gpu_layers),
                "n_ctx": kwargs.get("n_ctx", config.n_ctx),
                "n_threads": kwargs.get("n_threads", config.n_threads),
                "n_batch": kwargs.get("n_batch", config.n_batch),
                "use_mmap": kwargs.get("use_mmap", config.use_mmap),
                "use_mlock": kwargs.get("use_mlock", config.use_mlock),
                "temperature": kwargs.get("temperature", config.temperature),
                "max_tokens": kwargs.get("max_tokens", config.max_tokens),
                "top_p": kwargs.get("top_p", config.top_p),
                "top_k": kwargs.get("top_k", config.top_k),
            }
        )

    elif config.provider == "custom":
        adapter_kwargs.update(
            {
                "api_key": kwargs.get("api_key", config.api_key),
                "model": kwargs.get("model", config.model),
                "base_url": kwargs.get("base_url", config.base_url),
            }
        )

    # Validate required provider-specific settings and merge config.extra
    _validate_required_settings(config.provider, adapter_kwargs)

    if config.extra:
        for key, value in config.extra.items():
            if key not in adapter_kwargs:
                adapter_kwargs[key] = value

    # Add any extra kwargs
    for key, value in kwargs.items():
        if key not in adapter_kwargs:
            adapter_kwargs[key] = value

    # Create and return adapter
    logger.info(
        "Creating %s adapter with target: %s",
        config.provider,
        _redacted_target(config.provider, adapter_kwargs),
    )

    return adapter_class(**adapter_kwargs)


async def get_adapter(provider: str | None = None, **kwargs) -> BaseLLMAdapter:
    """Async factory for creating LLM adapters.

    This is an async wrapper around create_adapter() for use in async contexts.
    It's functionally equivalent to create_adapter() but follows the async
    pattern used throughout the codebase.

    Args:
        provider: Provider name (openai, anthropic, google, ollama, llamacpp)
        **kwargs: Provider-specific options

    Returns:
        BaseLLMAdapter: Configured adapter instance

    Example:
        >>> adapter = await get_adapter(provider="openai")
        >>> response = await adapter.generate("Hello!")
    """
    return create_adapter(provider=provider, **kwargs)


def get_adapter_sync(provider: str | None = None, **kwargs) -> BaseLLMAdapter:
    """Sync factory alias for create_adapter().

    Convenience alias for create_adapter() that makes the sync nature explicit.

    Args:
        provider: Provider name
        **kwargs: Provider-specific options

    Returns:
        BaseLLMAdapter: Configured adapter instance
    """
    return create_adapter(provider=provider, **kwargs)


def list_providers() -> list[str]:
    """List all supported LLM providers.

    Returns:
        List of provider names
    """
    return list(_SUPPORTED_FACTORY_PROVIDERS)


def get_provider_requirements(provider: str) -> dict[str, Any]:
    """Get requirements for a specific provider.

    Args:
        provider: Provider name

    Returns:
        Dict with required and optional configuration keys
    """
    requirements = {
        "openai": {
            "required": ["api_key"],
            "optional": ["model", "base_url", "organization"],
            "package": "openai",
            "env_vars": ["OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_BASE_URL"],
        },
        "anthropic": {
            "required": ["api_key"],
            "optional": ["model", "base_url"],
            "package": "anthropic",
            "env_vars": ["ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"],
        },
        "google": {
            "required": ["api_key"],
            "optional": ["model", "safety_settings"],
            "package": "google-generativeai",
            "env_vars": ["GOOGLE_API_KEY", "GOOGLE_MODEL"],
        },
        "ollama": {
            "required": [],
            "optional": ["model", "base_url"],
            "package": "httpx",
            "env_vars": ["OLLAMA_BASE_URL", "OLLAMA_MODEL"],
        },
        "llamacpp": {
            "required": ["model_path"],
            "optional": ["n_gpu_layers", "n_ctx", "n_threads"],
            "package": "llama-cpp-python",
            "env_vars": ["GGUF_MODEL_PATH", "LLM_GPU_LAYERS", "LLM_CONTEXT_WINDOW"],
        },
        "custom": {
            "required": ["api_key", "base_url"],
            "optional": ["model"],
            "package": "openai",
            "env_vars": [],
        },
    }

    return requirements.get(
        provider.lower(), {"required": [], "optional": [], "package": None, "env_vars": []}
    )
