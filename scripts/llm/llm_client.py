"""Unified LLM client — single callable interface for all providers.

Phase 9 (main.instructions.md §1A/§1B):
  Local mode  → cloud API (OpenAI, Anthropic, Google, any OpenAI-compatible)
  Future      → vLLM OpenAI-compatible endpoint (Phase 14, HPC)

Design:
  get_llm_callable() reads config once, returns a plain function:
    (system_prompt: str, user_prompt: str) -> str

  OpenAI-compatible providers (openai, vllm, ollama, custom) use the `openai`
  SDK directly — just different base_url values.
  Non-compatible providers (anthropic, google) delegate to existing adapters.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import yaml
from openai import OpenAI

from scripts.utils import logging_system as log

logger = log.get_logger(__name__)

__all__ = ["get_llm_callable", "load_llm_config"]

# Providers that speak the OpenAI chat completions protocol
_OPENAI_COMPATIBLE = frozenset({"openai", "vllm", "ollama", "custom"})

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "config.yaml"


# ------------------------------------------------------------------
# Config loader
# ------------------------------------------------------------------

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
    cfg["provider"] = provider

    # Merge provider sub-section — sub-section values fill missing top-level keys
    sub = dict(cfg.get(provider, {}) or {})  # type: ignore[arg-type]
    for key in ("model", "base_url", "max_tokens", "temperature", "api_key"):
        if key in sub:
            cfg.setdefault(key, sub[key])

    # Env-var overrides (highest priority)
    key_env = _ENV_KEY_MAP.get(provider, "")
    if key_env:
        val = os.environ.get(key_env)
        if val:
            cfg["api_key"] = val

    base_env = os.environ.get(f"{provider.upper()}_BASE_URL") or os.environ.get("LLM_BASE_URL")
    if base_env:
        cfg["base_url"] = base_env

    model_env = os.environ.get(f"{provider.upper()}_MODEL") or os.environ.get("LLM_MODEL")
    if model_env:
        cfg["model"] = model_env


_BUNDLED_GGUF = Path(__file__).resolve().parents[2] / "models" / "qwen2-0_5b-instruct-q4_k_m.gguf"


def _resolve_default_provider(cfg: dict[str, object]) -> str:
    """Pick the best default provider when none is explicitly configured.

    Resolution order:
      1. If any cloud API key env var is set, use that provider.
      2. If the bundled GGUF model exists on disk, use ``llamacpp``.
      3. Fall back to ``openai`` (will fail fast with a clear error).
    """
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
    env_provider = os.environ.get("LLM_PROVIDER", "").strip().lower()
    yaml_provider = str(cfg.get("provider", "")).strip().lower()

    if env_provider:
        provider = env_provider
    elif yaml_provider:
        provider = yaml_provider
    else:
        provider = _resolve_default_provider(cfg)

    _apply_provider_overrides(cfg, provider)
    return cfg


def _mask_key(key: str) -> str:
    """Mask API key for safe logging: show first 4 chars only."""
    if not key or len(key) <= 4:
        return "****"
    return key[:4] + "..." + "*" * 4


# ------------------------------------------------------------------
# Provider-specific callable builders
# ------------------------------------------------------------------


def _build_openai_compatible(cfg: dict[str, object]) -> Callable[[str, str], str]:
    """Build callable for any OpenAI-compatible endpoint."""
    api_key = str(cfg.get("api_key", "not-needed"))
    base_url = cfg.get("base_url")
    model = str(cfg.get("model", "gpt-4o"))
    max_tokens = int(cfg.get("max_tokens", 4096))  # type: ignore[arg-type]
    temperature = float(cfg.get("temperature", 0.7))  # type: ignore[arg-type]
    timeout = int(cfg.get("timeout", 120))  # type: ignore[arg-type]

    client_kw: dict[str, object] = {"api_key": api_key, "timeout": timeout, "max_retries": 2}
    if base_url:
        client_kw["base_url"] = str(base_url)

    client = OpenAI(**client_kw)  # type: ignore[arg-type]
    logger.info(
        "LLM client: provider=%s model=%s base_url=%s key=%s",
        cfg.get("provider"),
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
        raise ValueError("ANTHROPIC_API_KEY required for anthropic provider")

    model = str(cfg.get("model", "claude-sonnet-4-6"))
    max_tokens = int(cfg.get("max_tokens", 4096))  # type: ignore[arg-type]
    temperature = float(cfg.get("temperature", 0.7))  # type: ignore[arg-type]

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
        return resp.content[0].text  # type: ignore[union-attr]

    return generate


def _build_google(cfg: dict[str, object]) -> Callable[[str, str], str]:
    """Build callable for Google Gemini."""
    try:
        import google.generativeai as genai
    except ImportError as exc:
        raise ImportError("google-generativeai package required") from exc

    api_key = str(cfg.get("api_key", ""))
    if not api_key:
        raise ValueError("GOOGLE_API_KEY required for google provider")

    model_name = str(cfg.get("model", "gemini-1.5-pro"))
    max_tokens = int(cfg.get("max_tokens", 4096))  # type: ignore[arg-type]
    temperature = float(cfg.get("temperature", 0.7))  # type: ignore[arg-type]

    genai.configure(api_key=api_key)
    logger.info("LLM client: provider=google model=%s key=%s", model_name, _mask_key(api_key))

    def generate(system_prompt: str, user_prompt: str) -> str:
        # Gemini: system instruction via model config, user via content
        m = genai.GenerativeModel(model_name=model_name, system_instruction=system_prompt)
        resp = m.generate_content(
            user_prompt,
            generation_config=genai.types.GenerationConfig(
                max_output_tokens=max_tokens,
                temperature=temperature,
            ),
        )
        return resp.text  # type: ignore[union-attr]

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
        # Default to the bundled model
        model_path = str(_BUNDLED_GGUF)

    n_ctx = int(cfg.get("n_ctx", 4096))  # type: ignore[arg-type]
    n_gpu_layers = int(cfg.get("n_gpu_layers", 0))  # type: ignore[arg-type]
    max_tokens = int(cfg.get("max_tokens", 1024))  # type: ignore[arg-type]
    temperature = float(cfg.get("temperature", 0.7))  # type: ignore[arg-type]
    verbose = bool(cfg.get("verbose", False))

    logger.info(
        "LLM client: provider=llamacpp model=%s n_ctx=%d n_gpu_layers=%d",
        model_path,
        n_ctx,
        n_gpu_layers,
    )
    llm = Llama(model_path=model_path, n_ctx=n_ctx, n_gpu_layers=n_gpu_layers, verbose=verbose)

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


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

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
    if provider_override:
        # Clear previously-merged top-level keys so new provider's values win
        for key in ("model", "base_url", "max_tokens", "temperature", "api_key"):
            cfg.pop(key, None)
        _apply_provider_overrides(cfg, provider_override.lower())

    provider = str(cfg.get("provider", "openai"))

    builder = _BUILDERS.get(provider)
    if builder is None:
        raise ValueError(
            f"Unknown LLM provider: {provider!r}. Supported: {', '.join(sorted(_BUILDERS))}"
        )

    return builder(cfg)
