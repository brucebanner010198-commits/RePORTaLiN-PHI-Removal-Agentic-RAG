"""Canonical Ollama adapter for RePORTaLiN.

This module implements the ``BaseLLMAdapter`` interface for Ollama's local HTTP
API. It is the active local server adapter for the single-study, privacy-first,
local-first runtime.

Supported capabilities:
- async text generation via ``POST /api/generate``
- async chat generation via ``POST /api/chat``
- async NDJSON streaming for generation
- model discovery via ``GET /api/tags``
- model pull via ``POST /api/pull``

Design rules:
- API keys are not used.
- Provider configuration must fail fast on invalid model/base URL settings.
- Usage extraction must be deterministic and tolerate missing fields.
- Streaming must parse newline-delimited JSON chunks returned by Ollama.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any

from scripts.utils import logging_system as log

from .base_adapter import BaseLLMAdapter, LLMMessage, LLMProvider, LLMResponse

logger = log.get_logger(__name__)

__all__ = ["OllamaAdapter", "OllamaAdapterError"]


class OllamaAdapterError(ValueError):
    """Raised when Ollama adapter configuration or local HTTP generation is invalid."""


class OllamaAdapter(BaseLLMAdapter):
    """Ollama adapter for local model inference over the Ollama HTTP API."""

    DEFAULT_BASE_URL = "http://localhost:11434"
    DEFAULT_MODEL = "llama3:8b"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: int = 120,
        max_retries: int = 3,
        **kwargs,
    ) -> None:
        self._base_url = (
            base_url or os.environ.get("OLLAMA_BASE_URL", self.DEFAULT_BASE_URL)
        ).rstrip("/")
        self._model = model or os.environ.get("OLLAMA_MODEL", self.DEFAULT_MODEL)
        self._client = None
        self._default_options = {
            "temperature": kwargs.get("temperature", 0.7),
            "top_p": kwargs.get("top_p", 0.95),
            "top_k": kwargs.get("top_k", 40),
            "repeat_penalty": kwargs.get("repeat_penalty", 1.1),
        }

        super().__init__(
            api_key=None,
            model=self._model,
            base_url=self._base_url,
            timeout=timeout,
            max_retries=max_retries,
        )

    @property
    def provider(self) -> LLMProvider:
        return LLMProvider.OLLAMA

    def _validate_config(self) -> None:
        if not isinstance(self._model, str) or not self._model.strip():
            raise OllamaAdapterError(
                "Ollama model not specified. Set OLLAMA_MODEL or pass model explicitly."
            )
        if not isinstance(self._base_url, str) or not self._base_url.strip():
            raise OllamaAdapterError("Ollama base_url must be a non-empty string")

    async def _get_client(self):
        if self._client is None:
            try:
                import httpx
            except ImportError as exc:
                raise ImportError("httpx package is required. Run: uv sync") from exc

            self._client = httpx.AsyncClient(base_url=self._base_url, timeout=float(self.timeout))
        return self._client

    def _build_options(
        self,
        *,
        max_tokens: int | None,
        temperature: float | None,
        stop_sequences: list[str] | None,
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        resolved_temperature = (
            temperature if temperature is not None else self._default_options["temperature"]
        )
        if max_tokens is not None and max_tokens <= 0:
            raise OllamaAdapterError("max_tokens must be > 0")
        if not isinstance(resolved_temperature, (int, float)) or not (
            0.0 <= float(resolved_temperature) <= 2.0
        ):
            raise OllamaAdapterError("temperature must be between 0.0 and 2.0 for Ollama")

        options: dict[str, Any] = {
            "temperature": float(resolved_temperature),
            "top_p": kwargs.get("top_p", self._default_options["top_p"]),
            "top_k": kwargs.get("top_k", self._default_options["top_k"]),
            "repeat_penalty": kwargs.get("repeat_penalty", self._default_options["repeat_penalty"]),
        }
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        if stop_sequences:
            options["stop"] = stop_sequences
        return options

    def _build_usage(self, data: dict[str, Any]) -> dict[str, int]:
        prompt_tokens = int(data.get("prompt_eval_count", 0) or 0)
        completion_tokens = int(data.get("eval_count", 0) or 0)
        return {
            "prompt_tokens": max(0, prompt_tokens),
            "completion_tokens": max(0, completion_tokens),
            "total_tokens": max(0, prompt_tokens + completion_tokens),
        }

    def _build_metadata(self, data: dict[str, Any]) -> dict[str, Any]:
        return {
            "total_duration": data.get("total_duration"),
            "load_duration": data.get("load_duration"),
            "prompt_eval_duration": data.get("prompt_eval_duration"),
            "eval_duration": data.get("eval_duration"),
            "created_at": data.get("created_at"),
        }

    async def generate(
        self,
        prompt: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
        stop_sequences: list[str] | None = None,
        **kwargs,
    ) -> LLMResponse:
        client = await self._get_client()
        options = self._build_options(
            max_tokens=max_tokens,
            temperature=temperature,
            stop_sequences=stop_sequences,
            kwargs=kwargs,
        )

        request_data: dict[str, Any] = {
            "model": self._model,
            "prompt": prompt,
            "stream": False,
            "options": options,
        }
        if system_prompt:
            request_data["system"] = system_prompt

        try:
            response = await client.post("/api/generate", json=request_data)
            response.raise_for_status()
            data = response.json()

            return LLMResponse(
                content=str(data.get("response", "")),
                model=str(data.get("model", self._model)),
                provider="ollama",
                usage=self._build_usage(data),
                finish_reason=str(data.get("done_reason", "stop") or "stop"),
                metadata=self._build_metadata(data),
            )
        except Exception as e:
            logger.error("Ollama generation failed | model=%s | error=%s", self._model, e)
            raise

    async def generate_chat(
        self,
        messages: list[LLMMessage],
        max_tokens: int | None = None,
        temperature: float | None = None,
        stop_sequences: list[str] | None = None,
        **kwargs,
    ) -> LLMResponse:
        client = await self._get_client()
        options = self._build_options(
            max_tokens=max_tokens,
            temperature=temperature,
            stop_sequences=stop_sequences,
            kwargs=kwargs,
        )
        ollama_messages = [{"role": msg.role, "content": msg.content} for msg in messages]
        request_data: dict[str, Any] = {
            "model": self._model,
            "messages": ollama_messages,
            "stream": False,
            "options": options,
        }

        try:
            response = await client.post("/api/chat", json=request_data)
            response.raise_for_status()
            data = response.json()
            message = data.get("message", {}) if isinstance(data, dict) else {}

            return LLMResponse(
                content=str(message.get("content", "")),
                model=str(data.get("model", self._model)),
                provider="ollama",
                usage=self._build_usage(data),
                finish_reason=str(data.get("done_reason", "stop") or "stop"),
                metadata=self._build_metadata(data),
            )
        except Exception as e:
            logger.error("Ollama chat generation failed | model=%s | error=%s", self._model, e)
            raise

    async def stream_generate(
        self,
        prompt: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
        stop_sequences: list[str] | None = None,
        **kwargs,
    ) -> AsyncIterator[str]:
        client = await self._get_client()
        options = self._build_options(
            max_tokens=max_tokens,
            temperature=temperature,
            stop_sequences=stop_sequences,
            kwargs=kwargs,
        )

        request_data: dict[str, Any] = {
            "model": self._model,
            "prompt": prompt,
            "stream": True,
            "options": options,
        }
        if system_prompt:
            request_data["system"] = system_prompt

        try:
            async with client.stream("POST", "/api/generate", json=request_data) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    chunk = data.get("response", "")
                    if isinstance(chunk, str) and chunk:
                        yield chunk
                    if data.get("done"):
                        break
        except Exception as e:
            logger.error("Ollama stream generation failed | model=%s | error=%s", self._model, e)
            raise

    async def count_tokens(self, text: str) -> int:
        return max(1, len(text) // 4)

    async def validate_connection(self) -> bool:
        try:
            client = await self._get_client()
            response = await client.get("/api/tags")
            response.raise_for_status()
            data = response.json()
            models = [m.get("name", "") for m in data.get("models", []) if isinstance(m, dict)]
            model_base = self._model.split(":")[0]
            available = any(model_base in m for m in models)
            if not available:
                logger.warning(
                    "Ollama model not found | requested=%s | available=%s", self._model, models
                )
                return False
            return True
        except Exception as e:
            logger.error(
                "Ollama connection validation failed | model=%s | error=%s", self._model, e
            )
            return False

    async def list_models(self) -> list[str]:
        try:
            client = await self._get_client()
            response = await client.get("/api/tags")
            response.raise_for_status()
            data = response.json()
            return [m.get("name", "") for m in data.get("models", []) if isinstance(m, dict)]
        except Exception as e:
            logger.error("Failed to list Ollama models | error=%s", e)
            return []

    async def pull_model(self, model_name: str) -> bool:
        if not isinstance(model_name, str) or not model_name.strip():
            raise OllamaAdapterError("model_name must be a non-empty string")

        try:
            client = await self._get_client()
            response = await client.post(
                "/api/pull",
                json={"name": model_name},
                timeout=None,
            )
            response.raise_for_status()
            return True
        except Exception as e:
            logger.error("Failed to pull Ollama model | model=%s | error=%s", model_name, e)
            return False
