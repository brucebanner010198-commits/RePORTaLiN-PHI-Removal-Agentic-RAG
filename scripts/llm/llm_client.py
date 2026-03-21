"""Canonical synchronous LLM callable builder for RePORTaLiN.

This module exposes the single supported sync callable interface used by the
active single-study, privacy-first, local-first runtime:

    (system_prompt: str, user_prompt: str) -> str

Configuration resolution order:
  1. explicit override passed to ``get_llm_callable()``
  2. environment variables
  3. provider subsection in ``config/config.yaml``
  4. top-level ``llm`` defaults in ``config/config.yaml``
  5. bundled local GGUF fallback when no cloud key is configured

Supported providers:
- ``openai``
- ``anthropic``
- ``google``
- ``ollama``
- ``llamacpp``
- ``custom``
- ``vllm``

Design rules:
- Provider selection must be explicit and validated.
- Secrets must never be logged.
- Provider SDK initialization must fail fast on malformed configuration.
- Google uses the current ``google-genai`` SDK, not the legacy library.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import yaml
from openai import OpenAI

from scripts.utils import logging_system as log

logger = log.get_logger(__name__)

SUPPORTED_PROVIDERS = frozenset(
    {
        "openai",
        "anthropic",
        "google",
        "ollama",
        "llamacpp",
        "custom",
        "vllm",
    }
)


class LLMClientConfigError(ValueError):
    """Raised when LLM provider selection or config values are invalid."""


def _normalize_provider(provider: str | None) -> str | None:
    """Normalize and validate provider identifiers."""
    if provider is None:
        return None
    normalized = provider.strip().lower()
    if not normalized:
        return None
    if normalized not in SUPPORTED_PROVIDERS:
        raise LLMClientConfigError(
            f"Unknown LLM provider: {normalized!r}. Supported: {', '.join(sorted(SUPPORTED_PROVIDERS))}"
        )
    return normalized


def _get_int(value: object, *, field_name: str, default: int) -> int:
    """Convert a config value to int with a fail-fast error."""
    if value in (None, ""):
        return default
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise LLMClientConfigError(f"{field_name} must be an integer") from exc


def _get_float(value: object, *, field_name: str, default: float) -> float:
    """Convert a config value to float with a fail-fast error."""
    if value in (None, ""):
        return default
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise LLMClientConfigError(f"{field_name} must be a float") from exc


__all__ = ["get_llm_callable", "load_llm_config"]

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "config.yaml"

_ENV_KEY_MAP: dict[str, str] = {
    "openai": "OPENAI_API_KEY",
    "vllm": "VLLM_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "google": "GOOGLE_API_KEY",
    "ollama": "",
    "llamacpp": "",
    "custom": "CUSTOM_LLM_API_KEY",
}


def _apply_provider_overrides(cfg: dict[str, object], provider: str) -> None:
    """Merge provider sub-section + env vars into *cfg* for *provider* (in-place)."""
    normalized_provider = _normalize_provider(provider)
    if not normalized_provider:
        raise LLMClientConfigError("Provider must be specified")
    cfg["provider"] = normalized_provider

    # Merge provider sub-section — sub-section values fill missing top-level keys
    sub = dict(cfg.get(normalized_provider, {}) or {})  # type: ignore[arg-type]

    # Normalize YAML alias: context_window → n_ctx
    if "context_window" in sub and "n_ctx" not in sub:
        sub["n_ctx"] = sub.pop("context_window")

    for key in (
        "model",
        "model_path",
        "base_url",
        "max_tokens",
        "temperature",
        "api_key",
        "timeout",
        "n_ctx",
        "n_gpu_layers",
        "n_threads",
        "verbose",
    ):
        if key in sub:
            cfg.setdefault(key, sub[key])

    # Env-var overrides (highest priority)
    key_env = _ENV_KEY_MAP.get(normalized_provider, "")
    if key_env:
        val = os.environ.get(key_env)
        if val:
            cfg["api_key"] = val

    base_env = os.environ.get(f"{normalized_provider.upper()}_BASE_URL") or os.environ.get(
        "LLM_BASE_URL"
    )
    if base_env:
        cfg["base_url"] = base_env

    model_env = os.environ.get(f"{normalized_provider.upper()}_MODEL") or os.environ.get(
        "LLM_MODEL"
    )
    if model_env:
        cfg["model"] = model_env

    if normalized_provider == "llamacpp":
        model_path_env = os.environ.get("GGUF_MODEL_PATH") or os.environ.get("LLAMACPP_MODEL_PATH")
        if model_path_env:
            cfg["model_path"] = model_path_env
        n_ctx_env = os.environ.get("LLM_CONTEXT_WINDOW") or os.environ.get("LLAMACPP_N_CTX")
        if n_ctx_env:
            cfg["n_ctx"] = n_ctx_env
        gpu_layers_env = os.environ.get("LLM_GPU_LAYERS") or os.environ.get("LLAMACPP_N_GPU_LAYERS")
        if gpu_layers_env:
            cfg["n_gpu_layers"] = gpu_layers_env


_BUNDLED_GGUF = Path(__file__).resolve().parents[2] / "models" / "Phi-3.5-mini-instruct-Q4_K_M.gguf"


def _resolve_default_provider(cfg: dict[str, object]) -> str:
    """Pick the best default provider when none is explicitly configured."""
    for provider, env_key in _ENV_KEY_MAP.items():
        if env_key and os.environ.get(env_key):
            logger.info("Auto-detected provider=%s from env var %s", provider, env_key)
            return provider
    if _BUNDLED_GGUF.is_file():
        logger.info("No API key set — using bundled GGUF model at %s", _BUNDLED_GGUF)
        return "llamacpp"
    return "openai"


def load_llm_config(config_path: Path | None = None) -> dict[str, object]:
    """Load the llm section from config.yaml, overlaid by env vars.

    Priority: env var > yaml value > hard default.

    When ``provider`` is empty or unset and no ``LLM_PROVIDER`` env var
    exists, the function auto-detects the best available provider:
    cloud API key env vars are checked first, then the bundled GGUF model.
    """
    path = config_path or _CONFIG_PATH
    cfg: dict[str, object] = {}
    if path.exists():
        with open(path) as f:
            full = yaml.safe_load(f) or {}
        cfg = dict(full.get("llm", {}))

    # Provider selection: env > yaml > auto-detect
    env_provider = _normalize_provider(os.environ.get("LLM_PROVIDER", ""))
    yaml_provider = _normalize_provider(str(cfg.get("provider") or ""))

    if env_provider:
        provider = env_provider
    elif yaml_provider:
        provider = yaml_provider
    else:
        provider = _normalize_provider(_resolve_default_provider(cfg))
        if not provider:
            raise LLMClientConfigError("Unable to resolve a default LLM provider")

    _apply_provider_overrides(cfg, provider)
    return cfg


def _mask_key(key: str) -> str:
    """Mask API key for safe logging: show first 4 chars only."""
    if not key or len(key) <= 4:
        return "****"
    return key[:4] + "..." + "*" * 4


def _build_openai_compatible(cfg: dict[str, object]) -> Callable[[str, str], str]:
    """Build callable for any OpenAI-compatible endpoint."""
    provider = str(cfg.get("provider", "openai"))
    api_key = str(cfg.get("api_key", "not-needed"))
    base_url = cfg.get("base_url")
    model = str(cfg.get("model", "gpt-4o"))
    max_tokens = _get_int(cfg.get("max_tokens"), field_name="max_tokens", default=4096)
    temperature = _get_float(cfg.get("temperature"), field_name="temperature", default=0.7)
    timeout = _get_int(cfg.get("timeout"), field_name="timeout", default=120)

    if not model:
        raise LLMClientConfigError(f"Model must be set for provider={provider}")
    if provider == "openai" and not api_key:
        raise LLMClientConfigError("OPENAI_API_KEY required for openai provider")
    if provider == "custom" and not api_key:
        raise LLMClientConfigError("CUSTOM_LLM_API_KEY required for custom provider")
    if provider == "vllm" and not api_key:
        raise LLMClientConfigError("VLLM_API_KEY required for vllm provider")

    client_kw: dict[str, object] = {"api_key": api_key, "timeout": timeout, "max_retries": 2}
    if base_url:
        client_kw["base_url"] = str(base_url)

    if provider in {"custom", "vllm", "ollama"} and not base_url:
        logger.warning(
            "LLM client: provider=%s using default OpenAI base URL because base_url is unset",
            provider,
        )

    client = OpenAI(**client_kw)  # type: ignore[arg-type]
    logger.info(
        "LLM client: provider=%s model=%s base_url=%s key=%s",
        provider,
        model,
        base_url or "(default)",
        _mask_key(api_key),
    )

    def generate(system_prompt: str, user_prompt: str) -> str:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        return resp.choices[0].message.content or ""

    return generate


def _build_anthropic(cfg: dict[str, object]) -> Callable[[str, str], str]:
    """Build callable for Anthropic Claude."""
    try:
        import anthropic as _anthropic
    except ImportError as exc:
        raise ImportError("anthropic package required: pip install anthropic") from exc

    api_key = str(cfg.get("api_key", ""))
    if not api_key:
        raise LLMClientConfigError("ANTHROPIC_API_KEY required for anthropic provider")

    model = str(cfg.get("model", "claude-sonnet-4-20250514"))
    max_tokens = _get_int(cfg.get("max_tokens"), field_name="max_tokens", default=4096)
    temperature = _get_float(cfg.get("temperature"), field_name="temperature", default=0.7)

    client = _anthropic.Anthropic(api_key=api_key)
    logger.info("LLM client: provider=anthropic model=%s key=%s", model, _mask_key(api_key))

    def generate(system_prompt: str, user_prompt: str) -> str:
        resp = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        parts: list[str] = []
        for block in getattr(resp, "content", []) or []:
            text = getattr(block, "text", None)
            if isinstance(text, str) and text:
                parts.append(text)
        return "".join(parts)

    return generate


def _build_google(cfg: dict[str, object]) -> Callable[[str, str], str]:
    """Build callable for Google Gemini."""
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise ImportError("google-genai package required: pip install google-genai") from exc

    api_key = str(cfg.get("api_key", ""))
    if not api_key:
        raise LLMClientConfigError("GOOGLE_API_KEY required for google provider")

    model_name = str(cfg.get("model", "gemini-2.5-flash"))
    max_tokens = _get_int(cfg.get("max_tokens"), field_name="max_tokens", default=4096)
    temperature = _get_float(cfg.get("temperature"), field_name="temperature", default=0.7)

    client = genai.Client(api_key=api_key)
    logger.info("LLM client: provider=google model=%s key=%s", model_name, _mask_key(api_key))

    def generate(system_prompt: str, user_prompt: str) -> str:
        resp = client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                max_output_tokens=max_tokens,
                temperature=temperature,
            ),
        )
        text = getattr(resp, "text", None)
        if isinstance(text, str) and text:
            return text
        parts: list[str] = []
        for candidate in getattr(resp, "candidates", []) or []:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", []) or []:
                part_text = getattr(part, "text", None)
                if isinstance(part_text, str) and part_text:
                    parts.append(part_text)
        return "".join(parts)

    return generate


def _build_llamacpp(cfg: dict[str, object]) -> Callable[[str, str], str]:
    """Build callable for local llama-cpp-python GGUF inference."""
    try:
        from llama_cpp import Llama
    except ImportError as exc:
        raise ImportError(
            "llama-cpp-python package required: pip install llama-cpp-python"
        ) from exc

    model_path = str(cfg.get("model_path", cfg.get("model", "")))
    if not model_path:
        model_path = str(_BUNDLED_GGUF)

    resolved_model_path = Path(model_path)
    # Resolve relative paths against the project root
    if not resolved_model_path.is_absolute():
        resolved_model_path = Path(__file__).resolve().parents[2] / resolved_model_path
    if not resolved_model_path.is_file():
        raise LLMClientConfigError(f"llamacpp model file not found: {resolved_model_path}")

    n_ctx = _get_int(cfg.get("n_ctx"), field_name="n_ctx", default=16384)
    n_gpu_layers = _get_int(cfg.get("n_gpu_layers"), field_name="n_gpu_layers", default=-1)
    n_threads = _get_int(cfg.get("n_threads"), field_name="n_threads", default=4)
    max_tokens = _get_int(cfg.get("max_tokens"), field_name="max_tokens", default=1024)
    temperature = _get_float(cfg.get("temperature"), field_name="temperature", default=0.7)
    verbose = bool(cfg.get("verbose", False))

    logger.info(
        "LLM client: provider=llamacpp model=%s n_ctx=%d n_gpu_layers=%d n_threads=%d",
        resolved_model_path.name,
        n_ctx,
        n_gpu_layers,
        n_threads,
    )
    llm = Llama(
        model_path=str(resolved_model_path),
        n_ctx=n_ctx,
        n_gpu_layers=n_gpu_layers,
        n_threads=n_threads,
        verbose=verbose,
    )

    def generate(system_prompt: str, user_prompt: str) -> str:
        resp = llm.create_chat_completion(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        return resp["choices"][0]["message"]["content"] or ""  # type: ignore[index,return-value]

    return generate


_BUILDERS: dict[str, Callable[[dict[str, object]], Callable[[str, str], str]]] = {
    "openai": _build_openai_compatible,
    "vllm": _build_openai_compatible,
    "ollama": _build_openai_compatible,
    "custom": _build_openai_compatible,
    "anthropic": _build_anthropic,
    "google": _build_google,
    "llamacpp": _build_llamacpp,
}


def get_llm_callable(
    config_path: Path | None = None,
    provider_override: str | None = None,
) -> Callable[[str, str], str]:
    """Return a callable (system_prompt, user_prompt) -> str for the configured LLM.

    Args:
        config_path: Override path to config.yaml.
        provider_override: Override provider (ignores config/env).

    Returns:
        A function that takes (system_prompt, user_prompt) and returns the LLM response text.

    Raises:
        ValueError: Unknown provider or missing credentials.
        ImportError: Missing provider SDK package.
    """
    cfg = load_llm_config(config_path)
    if provider_override is not None:
        normalized_override = _normalize_provider(provider_override)
        if not normalized_override:
            raise LLMClientConfigError("provider_override must not be empty")
        for key in ("model", "base_url", "max_tokens", "temperature", "api_key", "model_path"):
            cfg.pop(key, None)
        _apply_provider_overrides(cfg, normalized_override)

    provider = _normalize_provider(str(cfg.get("provider", "openai")))
    if not provider:
        raise LLMClientConfigError("Resolved provider is empty")

    builder = _BUILDERS.get(provider)
    if builder is None:
        raise LLMClientConfigError(
            f"Unknown LLM provider: {provider!r}. Supported: {', '.join(sorted(_BUILDERS))}"
        )

    return builder(cfg)
