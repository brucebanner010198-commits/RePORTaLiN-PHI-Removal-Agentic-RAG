"""Canonical llama-cpp-python adapter for RePORTaLiN.

This module implements the ``BaseLLMAdapter`` interface for local GGUF model
inference via ``llama-cpp-python``. It is the active local-provider adapter for
single-study, privacy-first, local-first runtime operation.

Supported capabilities:
- lazy GGUF model loading via ``llama_cpp.Llama``
- local text generation via ``Llama.__call__``
- local chat generation via ``create_chat_completion`` when available
- token streaming via ``stream=True``
- token counting via the native tokenizer
- explicit unload support for releasing local model memory

Design rules:
- Model path must be explicit and validated.
- Adapter configuration must fail fast on invalid numeric settings.
- Logs must not expose full absolute model paths when avoidable.
- Response usage extraction must be deterministic and tolerate missing fields.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.utils import logging_system as log

from .base_adapter import BaseLLMAdapter, LLMMessage, LLMProvider, LLMResponse

logger = log.get_logger(__name__)

__all__ = ["LlamaCppAdapter", "LlamaCppAdapterError", "LlamaCppConfig", "create_llamacpp_adapter"]


class LlamaCppAdapterError(ValueError):
    """Raised when llama-cpp adapter configuration or local generation is invalid."""


@dataclass(slots=True)
class LlamaCppConfig:
    """Configuration for llama-cpp-python."""

    model_path: str = ""
    n_ctx: int = 16384
    n_gpu_layers: int = 0
    n_threads: int | None = None
    n_batch: int = 512
    verbose: bool = False
    use_mmap: bool = True
    use_mlock: bool = False
    seed: int = -1

    max_tokens: int = 1024
    temperature: float = 0.7
    top_p: float = 0.95
    top_k: int = 40
    repeat_penalty: float = 1.1


class LlamaCppAdapter(BaseLLMAdapter):
    """llama-cpp-python adapter for local GGUF model inference."""

    def __init__(
        self,
        model_path: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
        max_retries: int = 1,
        config: LlamaCppConfig | None = None,
        **kwargs,
    ) -> None:
        if config:
            self.config = config
        else:
            self.config = LlamaCppConfig(
                model_path=model_path or model or "",
                **{k: v for k, v in kwargs.items() if hasattr(LlamaCppConfig, k)},
            )

        if model_path:
            self.config.model_path = model_path
        elif model:
            self.config.model_path = model

        self._llm = None
        self._model_loaded = False

        super().__init__(
            api_key=api_key,
            model=model or model_path or "",
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
        )

    @property
    def provider(self) -> LLMProvider:
        return LLMProvider.LLAMACPP

    def _validate_config(self) -> None:
        if not self.config.model_path:
            raise LlamaCppAdapterError(
                "Model path not specified. Set model_path in config or constructor."
            )

        model_path = Path(self.config.model_path)
        if not model_path.exists():
            raise LlamaCppAdapterError(f"Model file not found: {model_path}")
        if not model_path.is_file():
            raise LlamaCppAdapterError(f"Model path is not a file: {model_path}")
        if model_path.suffix.lower() != ".gguf":
            logger.warning("Model file may not be GGUF format: %s", model_path.name)

        if self.config.n_ctx <= 0:
            raise LlamaCppAdapterError("n_ctx must be > 0")
        if self.config.n_batch <= 0:
            raise LlamaCppAdapterError("n_batch must be > 0")
        if self.config.n_threads is not None and self.config.n_threads <= 0:
            raise LlamaCppAdapterError("n_threads must be > 0 when provided")
        if self.config.max_tokens <= 0:
            raise LlamaCppAdapterError("max_tokens must be > 0")
        if not (0.0 <= self.config.temperature <= 2.0):
            raise LlamaCppAdapterError("temperature must be between 0.0 and 2.0")
        if not (0.0 < self.config.top_p <= 1.0):
            raise LlamaCppAdapterError("top_p must be > 0.0 and <= 1.0")
        if self.config.top_k < 0:
            raise LlamaCppAdapterError("top_k must be >= 0")
        if self.config.repeat_penalty <= 0:
            raise LlamaCppAdapterError("repeat_penalty must be > 0")

    def _model_display_name(self) -> str:
        return Path(self.config.model_path).name if self.config.model_path else "<unset-model>"

    def _build_usage(self, usage: Any) -> dict[str, int]:
        if not isinstance(usage, dict):
            return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        completion_tokens = int(usage.get("completion_tokens", 0) or 0)
        total_tokens = int(usage.get("total_tokens", prompt_tokens + completion_tokens) or 0)
        return {
            "prompt_tokens": max(0, prompt_tokens),
            "completion_tokens": max(0, completion_tokens),
            "total_tokens": max(0, total_tokens),
        }

    def _validate_generation_args(
        self,
        *,
        max_tokens: int | None,
        temperature: float | None,
    ) -> tuple[int, float]:
        resolved_max_tokens = self.config.max_tokens if max_tokens is None else max_tokens
        resolved_temperature = self.config.temperature if temperature is None else temperature
        if resolved_max_tokens <= 0:
            raise LlamaCppAdapterError("max_tokens must be > 0")
        if not (0.0 <= resolved_temperature <= 2.0):
            raise LlamaCppAdapterError("temperature must be between 0.0 and 2.0")
        return resolved_max_tokens, resolved_temperature

    def _load_model(self) -> None:
        if self._model_loaded:
            return

        try:
            from llama_cpp import Llama
        except ImportError as exc:
            raise ImportError("llama-cpp-python is required. Run: uv sync") from exc

        logger.info(
            "Loading GGUF model | model=%s | gpu_layers=%s | ctx=%s",
            self._model_display_name(),
            self.config.n_gpu_layers,
            self.config.n_ctx,
        )

        self._llm = Llama(
            model_path=self.config.model_path,
            n_ctx=self.config.n_ctx,
            n_gpu_layers=self.config.n_gpu_layers,
            n_threads=self.config.n_threads,
            n_batch=self.config.n_batch,
            verbose=self.config.verbose,
            use_mmap=self.config.use_mmap,
            use_mlock=self.config.use_mlock,
            seed=self.config.seed,
        )

        self._model_loaded = True
        logger.info("Model loaded successfully | model=%s", self._model_display_name())

    async def generate(
        self,
        prompt: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
        stop_sequences: list[str] | None = None,
        **kwargs,
    ) -> LLMResponse:
        self._load_model()
        resolved_max_tokens, resolved_temperature = self._validate_generation_args(
            max_tokens=max_tokens,
            temperature=temperature,
        )

        full_prompt = prompt
        if system_prompt:
            full_prompt = f"{system_prompt}\n\n{prompt}"

        try:
            output = self._llm(
                full_prompt,
                max_tokens=resolved_max_tokens,
                temperature=resolved_temperature,
                top_p=kwargs.get("top_p", self.config.top_p),
                top_k=kwargs.get("top_k", self.config.top_k),
                repeat_penalty=kwargs.get("repeat_penalty", self.config.repeat_penalty),
                stop=stop_sequences,
                echo=False,
            )

            choices = output.get("choices", []) if isinstance(output, dict) else []
            if not choices:
                raise LlamaCppAdapterError("llama-cpp generation returned no choices")

            first_choice = choices[0]
            content = str(first_choice.get("text", "")).strip()
            usage = self._build_usage(output.get("usage", {}))

            return LLMResponse(
                content=content,
                model=self._model_display_name(),
                provider="llamacpp",
                usage=usage,
                finish_reason=str(first_choice.get("finish_reason", "stop") or "stop"),
                metadata={"model_name": self._model_display_name()},
            )
        except Exception as e:
            logger.error(
                "llama-cpp generation failed | model=%s | error=%s", self._model_display_name(), e
            )
            raise

    async def generate_chat(
        self,
        messages: list[LLMMessage],
        max_tokens: int | None = None,
        temperature: float | None = None,
        stop_sequences: list[str] | None = None,
        **kwargs,
    ) -> LLMResponse:
        self._load_model()
        resolved_max_tokens, resolved_temperature = self._validate_generation_args(
            max_tokens=max_tokens,
            temperature=temperature,
        )

        try:
            if hasattr(self._llm, "create_chat_completion"):
                chat_messages = [{"role": msg.role, "content": msg.content} for msg in messages]
                output = self._llm.create_chat_completion(
                    messages=chat_messages,
                    max_tokens=resolved_max_tokens,
                    temperature=resolved_temperature,
                    top_p=kwargs.get("top_p", self.config.top_p),
                    top_k=kwargs.get("top_k", self.config.top_k),
                    repeat_penalty=kwargs.get("repeat_penalty", self.config.repeat_penalty),
                    stop=stop_sequences,
                )

                choices = output.get("choices", []) if isinstance(output, dict) else []
                if not choices:
                    raise LlamaCppAdapterError("llama-cpp chat generation returned no choices")

                first_choice = choices[0]
                message = first_choice.get("message", {}) if isinstance(first_choice, dict) else {}
                content = str(message.get("content", "")).strip()
                usage = self._build_usage(output.get("usage", {}))

                return LLMResponse(
                    content=content,
                    model=self._model_display_name(),
                    provider="llamacpp",
                    usage=usage,
                    finish_reason=str(first_choice.get("finish_reason", "stop") or "stop"),
                    metadata={"model_name": self._model_display_name()},
                )

            prompt = self._format_chat_as_prompt(messages)
            return await self.generate(
                prompt,
                max_tokens=resolved_max_tokens,
                temperature=resolved_temperature,
                stop_sequences=stop_sequences,
                **kwargs,
            )
        except Exception as e:
            logger.error(
                "llama-cpp chat generation failed | model=%s | error=%s",
                self._model_display_name(),
                e,
            )
            raise

    def _format_chat_as_prompt(self, messages: list[LLMMessage]) -> str:
        parts: list[str] = []
        for msg in messages:
            if msg.role == "system":
                parts.append(f"<<SYS>>\n{msg.content}\n<</SYS>>")
            elif msg.role == "user":
                parts.append(f"[INST] {msg.content} [/INST]")
            elif msg.role == "assistant":
                parts.append(msg.content)
        return "\n".join(parts)

    async def stream_generate(
        self,
        prompt: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
        stop_sequences: list[str] | None = None,
        **kwargs,
    ) -> AsyncIterator[str]:
        self._load_model()
        resolved_max_tokens, resolved_temperature = self._validate_generation_args(
            max_tokens=max_tokens,
            temperature=temperature,
        )

        full_prompt = prompt
        if system_prompt:
            full_prompt = f"{system_prompt}\n\n{prompt}"

        try:
            for output in self._llm(
                full_prompt,
                max_tokens=resolved_max_tokens,
                temperature=resolved_temperature,
                top_p=kwargs.get("top_p", self.config.top_p),
                top_k=kwargs.get("top_k", self.config.top_k),
                repeat_penalty=kwargs.get("repeat_penalty", self.config.repeat_penalty),
                stop=stop_sequences,
                stream=True,
            ):
                choices = output.get("choices", []) if isinstance(output, dict) else []
                if not choices:
                    continue
                token = str(choices[0].get("text", ""))
                if token:
                    yield token
        except Exception as e:
            logger.error(
                "llama-cpp stream generation failed | model=%s | error=%s",
                self._model_display_name(),
                e,
            )
            raise

    async def count_tokens(self, text: str) -> int:
        self._load_model()
        try:
            tokens = self._llm.tokenize(text.encode("utf-8"))
            return len(tokens)
        except Exception as e:
            logger.warning(
                "llama-cpp token counting failed | model=%s | error=%s",
                self._model_display_name(),
                e,
            )
            return max(1, len(text) // 4)

    async def validate_connection(self) -> bool:
        try:
            self._load_model()
            output = self._llm("Hello", max_tokens=5, temperature=0.1)
            return bool(isinstance(output, dict) and output.get("choices"))
        except Exception as e:
            logger.error(
                "llama-cpp validation failed | model=%s | error=%s", self._model_display_name(), e
            )
            return False

    def unload_model(self) -> None:
        if self._llm is not None:
            del self._llm
            self._llm = None
            self._model_loaded = False
            logger.info("Model unloaded | model=%s", self._model_display_name())

    def get_model_info(self) -> dict[str, Any]:
        return {
            "path": self.config.model_path,
            "loaded": self._model_loaded,
            "n_ctx": self.config.n_ctx,
            "n_gpu_layers": self.config.n_gpu_layers,
            "provider": "llama-cpp-python",
        }


def create_llamacpp_adapter(
    model_path: str | None = None, use_gpu: bool = True, n_ctx: int = 4096, **kwargs
) -> LlamaCppAdapter:
    """Create a LlamaCppAdapter with common settings."""
    try:
        import config as app_config

        if model_path is None:
            model_path = getattr(app_config, "GGUF_MODEL_PATH", None)
    except ImportError:
        pass

    if model_path is None:
        common_paths = [
            "models/Meta-Llama-3-8B-Instruct.Q4_K_M.gguf",
            "models/llama-3-8b.gguf",
            "models/mistral-7b.gguf",
            "models/qwen2-0_5b-instruct-q4_k_m.gguf",
        ]
        for path in common_paths:
            if os.path.exists(path):
                model_path = path
                break

    n_gpu_layers = -1 if use_gpu else 0

    return LlamaCppAdapter(
        model_path=model_path,
        n_gpu_layers=n_gpu_layers,
        n_ctx=n_ctx,
        **kwargs,
    )
