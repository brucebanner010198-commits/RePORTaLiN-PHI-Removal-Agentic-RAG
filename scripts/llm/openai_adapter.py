"""Canonical OpenAI adapter for RePORTaLiN.

This module implements the ``BaseLLMAdapter`` interface for OpenAI's Python SDK.
It is the active cloud-provider adapter for GPT-family models in the
single-study, privacy-first, local-first runtime.

Supported capabilities:
- async text generation via ``AsyncOpenAI.chat.completions.create``
- async chat generation via OpenAI Chat Completions API
- async streaming via ``stream=True`` chat completions
- token counting via ``tiktoken`` when available
- fail-fast configuration validation and lazy SDK initialization

Design rules:
- API keys must never be logged.
- Response usage extraction must be deterministic and tolerate missing fields.
- SDK/API failures must be logged clearly without leaking secrets.
- Base URL and organization settings remain optional for compatible deployments.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

from scripts.utils import logging_system as log

from .base_adapter import BaseLLMAdapter, LLMMessage, LLMProvider, LLMResponse

logger = log.get_logger(__name__)

__all__ = ["OpenAIAdapter", "OpenAIAdapterError"]


class OpenAIAdapterError(ValueError):
    """Raised when OpenAI adapter configuration or request settings are invalid."""


class OpenAIAdapter(BaseLLMAdapter):
    """OpenAI adapter for GPT-family model inference."""

    DEFAULT_MODEL = "gpt-4o"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: int = 60,
        max_retries: int = 3,
        organization: str | None = None,
        **kwargs,
    ) -> None:
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self._model = model or os.environ.get("OPENAI_MODEL", self.DEFAULT_MODEL)
        self._base_url = base_url or os.environ.get("OPENAI_BASE_URL")
        self._organization = organization or os.environ.get("OPENAI_ORGANIZATION")
        self._client = None
        self._async_client = None
        self._default_temperature = kwargs.get("temperature", 0.7)

        super().__init__(
            api_key=self._api_key,
            model=self._model,
            base_url=self._base_url,
            timeout=timeout,
            max_retries=max_retries,
        )

    @property
    def provider(self) -> LLMProvider:
        return LLMProvider.OPENAI

    def _validate_config(self) -> None:
        if not self._api_key:
            raise OpenAIAdapterError(
                "OpenAI API key not provided. Set OPENAI_API_KEY or pass api_key explicitly."
            )
        if not isinstance(self._model, str) or not self._model.strip():
            raise OpenAIAdapterError("OpenAI model must be a non-empty string")

    def _build_client_kwargs(self) -> dict[str, Any]:
        client_kwargs: dict[str, Any] = {
            "api_key": self._api_key,
            "timeout": self.timeout,
            "max_retries": self.max_retries,
        }
        if self._base_url:
            client_kwargs["base_url"] = self._base_url
        if self._organization:
            client_kwargs["organization"] = self._organization
        return client_kwargs

    def _build_usage(self, usage: Any) -> dict[str, int]:
        if usage is None:
            return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        total_tokens = int(getattr(usage, "total_tokens", prompt_tokens + completion_tokens) or 0)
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
        resolved_max_tokens = 1024 if max_tokens is None else max_tokens
        resolved_temperature = self._default_temperature if temperature is None else temperature
        if resolved_max_tokens <= 0:
            raise OpenAIAdapterError("max_tokens must be > 0")
        if not isinstance(resolved_temperature, (int, float)) or not (
            0.0 <= float(resolved_temperature) <= 2.0
        ):
            raise OpenAIAdapterError("temperature must be between 0.0 and 2.0 for OpenAI")
        return resolved_max_tokens, float(resolved_temperature)

    def _build_chat_kwargs(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "top_p",
            "frequency_penalty",
            "presence_penalty",
            "logit_bias",
            "user",
            "seed",
            "response_format",
            "tools",
            "tool_choice",
            "parallel_tool_calls",
        }
        return {k: v for k, v in kwargs.items() if k in allowed}

    def _build_messages(
        self,
        *,
        prompt: str,
        system_prompt: str | None,
    ) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return messages

    def _extract_stream_delta(self, chunk: Any) -> str:
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            return ""
        delta = getattr(choices[0], "delta", None)
        if delta is None:
            return ""
        content = getattr(delta, "content", None)
        return content if isinstance(content, str) else ""

    def _get_client(self):
        if self._client is None:
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise ImportError("openai package is required. Run: uv sync") from exc
            self._client = OpenAI(**self._build_client_kwargs())
        return self._client

    async def _get_async_client(self):
        if self._async_client is None:
            try:
                from openai import AsyncOpenAI
            except ImportError as exc:
                raise ImportError("openai package is required. Run: uv sync") from exc
            self._async_client = AsyncOpenAI(**self._build_client_kwargs())
        return self._async_client

    async def generate(
        self,
        prompt: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
        stop_sequences: list[str] | None = None,
        **kwargs,
    ) -> LLMResponse:
        client = await self._get_async_client()
        resolved_max_tokens, resolved_temperature = self._validate_generation_args(
            max_tokens=max_tokens,
            temperature=temperature,
        )
        messages = self._build_messages(prompt=prompt, system_prompt=system_prompt)

        try:
            response = await client.chat.completions.create(
                model=self._model,
                messages=messages,
                max_tokens=resolved_max_tokens,
                temperature=resolved_temperature,
                stop=stop_sequences,
                **self._build_chat_kwargs(kwargs),
            )

            first_choice = response.choices[0]
            content = first_choice.message.content or ""
            return LLMResponse(
                content=content,
                model=response.model,
                provider="openai",
                usage=self._build_usage(response.usage),
                finish_reason=first_choice.finish_reason or "stop",
                metadata={
                    "id": getattr(response, "id", ""),
                    "created": getattr(response, "created", None),
                },
            )
        except Exception as e:
            logger.error("OpenAI generation failed | model=%s | error=%s", self._model, e)
            raise

    async def generate_chat(
        self,
        messages: list[LLMMessage],
        max_tokens: int | None = None,
        temperature: float | None = None,
        stop_sequences: list[str] | None = None,
        **kwargs,
    ) -> LLMResponse:
        client = await self._get_async_client()
        resolved_max_tokens, resolved_temperature = self._validate_generation_args(
            max_tokens=max_tokens,
            temperature=temperature,
        )
        api_messages = [{"role": msg.role, "content": msg.content} for msg in messages]

        try:
            response = await client.chat.completions.create(
                model=self._model,
                messages=api_messages,
                max_tokens=resolved_max_tokens,
                temperature=resolved_temperature,
                stop=stop_sequences,
                **self._build_chat_kwargs(kwargs),
            )

            first_choice = response.choices[0]
            content = first_choice.message.content or ""
            return LLMResponse(
                content=content,
                model=response.model,
                provider="openai",
                usage=self._build_usage(response.usage),
                finish_reason=first_choice.finish_reason or "stop",
                metadata={
                    "id": getattr(response, "id", ""),
                    "created": getattr(response, "created", None),
                },
            )
        except Exception as e:
            logger.error("OpenAI chat generation failed | model=%s | error=%s", self._model, e)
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
        client = await self._get_async_client()
        resolved_max_tokens, resolved_temperature = self._validate_generation_args(
            max_tokens=max_tokens,
            temperature=temperature,
        )
        messages = self._build_messages(prompt=prompt, system_prompt=system_prompt)

        try:
            stream = await client.chat.completions.create(
                model=self._model,
                messages=messages,
                max_tokens=resolved_max_tokens,
                temperature=resolved_temperature,
                stop=stop_sequences,
                stream=True,
                **self._build_chat_kwargs(kwargs),
            )
            async for chunk in stream:
                delta = self._extract_stream_delta(chunk)
                if delta:
                    yield delta
        except Exception as e:
            logger.error("OpenAI stream generation failed | model=%s | error=%s", self._model, e)
            raise

    async def count_tokens(self, text: str) -> int:
        try:
            import tiktoken

            try:
                encoding = tiktoken.encoding_for_model(self._model)
            except KeyError:
                encoding = tiktoken.get_encoding("o200k_base")
            return len(encoding.encode(text))
        except ImportError:
            logger.warning(
                "tiktoken not installed; using rough token estimate for model=%s", self._model
            )
            return max(1, len(text) // 4)

    async def validate_connection(self) -> bool:
        try:
            client = await self._get_async_client()
            response = await client.chat.completions.create(
                model=self._model,
                messages=[{"role": "user", "content": "Hi"}],
                max_tokens=5,
            )
            return bool(getattr(response, "choices", None))
        except Exception as e:
            logger.error(
                "OpenAI connection validation failed | model=%s | error=%s", self._model, e
            )
            return False
