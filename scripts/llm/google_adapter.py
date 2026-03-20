"""Canonical Google adapter for RePORTaLiN.

This module implements the ``BaseLLMAdapter`` interface for Google's current
Gen AI Python SDK. It is the active cloud-provider adapter for Gemini models in
the single-study, privacy-first, local-first runtime.

Supported capabilities:
- async text generation via ``client.aio.models.generate_content``
- async chat generation via ``client.aio.chats.create(...).send_message``
- async streaming via ``client.aio.models.generate_content_stream``
- token counting via ``client.aio.models.count_tokens``
- fail-fast configuration validation and lazy SDK initialization

Design rules:
- API keys must never be logged.
- System prompts must use structured generation config where supported.
- Response text extraction and usage extraction must be deterministic.
- SDK/API failures must be logged clearly without leaking secrets.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

from scripts.utils import logging_system as log

from .base_adapter import BaseLLMAdapter, LLMMessage, LLMProvider, LLMResponse

logger = log.get_logger(__name__)

__all__ = ["GoogleAdapter", "GoogleAdapterError"]


class GoogleAdapterError(ValueError):
    """Raised when Google adapter configuration or message structure is invalid."""


class GoogleAdapter(BaseLLMAdapter):
    """Google Gemini adapter for cloud inference."""

    DEFAULT_MODEL = "gemini-1.5-pro"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: int = 60,
        max_retries: int = 3,
        safety_settings: list[dict[str, Any]] | None = None,
        **kwargs,
    ) -> None:
        self._api_key = api_key or os.environ.get("GOOGLE_API_KEY")
        self._model_name = model or os.environ.get("GOOGLE_MODEL", self.DEFAULT_MODEL)
        self._safety_settings = safety_settings
        self._client = None
        self._types = None

        super().__init__(
            api_key=self._api_key,
            model=self._model_name,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
        )

    @property
    def provider(self) -> LLMProvider:
        return LLMProvider.GOOGLE

    def _validate_config(self) -> None:
        if not self._api_key:
            raise GoogleAdapterError(
                "Google AI API key not provided. Set GOOGLE_API_KEY or pass api_key explicitly."
            )

    def _extract_text(self, response: Any) -> str:
        text = getattr(response, "text", None)
        if isinstance(text, str) and text:
            return text

        parts: list[str] = []
        for candidate in getattr(response, "candidates", []) or []:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", []) or []:
                part_text = getattr(part, "text", None)
                if isinstance(part_text, str) and part_text:
                    parts.append(part_text)
        return "".join(parts)

    def _build_usage(self, response: Any) -> dict[str, int]:
        usage = getattr(response, "usage_metadata", None)
        if usage is None:
            return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        return {
            "prompt_tokens": int(getattr(usage, "prompt_token_count", 0) or 0),
            "completion_tokens": int(getattr(usage, "candidates_token_count", 0) or 0),
            "total_tokens": int(getattr(usage, "total_token_count", 0) or 0),
        }

    def _build_generation_config(
        self,
        *,
        max_tokens: int,
        temperature: float,
        system_prompt: str | None = None,
        stop_sequences: list[str] | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
    ) -> Any:
        types = self._get_types_module()
        config_kwargs: dict[str, Any] = {
            "max_output_tokens": max_tokens,
            "temperature": temperature,
        }
        if system_prompt:
            config_kwargs["system_instruction"] = system_prompt
        if stop_sequences:
            config_kwargs["stop_sequences"] = stop_sequences
        if top_p is not None:
            config_kwargs["top_p"] = top_p
        if top_k is not None:
            config_kwargs["top_k"] = top_k
        if self._safety_settings:
            config_kwargs["safety_settings"] = self._safety_settings
        return types.GenerateContentConfig(**config_kwargs)

    def _validate_messages(self, messages: list[LLMMessage]) -> tuple[str | None, list[Any]]:
        types = self._get_types_module()
        system_parts: list[str] = []
        contents: list[Any] = []

        for msg in messages:
            if msg.role == "system":
                system_parts.append(msg.content)
                continue
            if msg.role == "user":
                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=msg.content)],
                    )
                )
                continue
            if msg.role == "assistant":
                contents.append(
                    types.Content(
                        role="model",
                        parts=[types.Part.from_text(text=msg.content)],
                    )
                )
                continue
            raise GoogleAdapterError(
                f"Unsupported Google chat role: {msg.role}. Only 'system', 'user', and 'assistant' are supported."
            )

        system_prompt = "\n\n".join(part for part in system_parts if part)
        return (system_prompt or None), contents

    def _get_types_module(self):
        if self._types is None:
            try:
                from google.genai import types
            except ImportError as exc:
                raise ImportError("google-genai package is required. Run: uv sync") from exc
            self._types = types
        return self._types

    def _get_client(self):
        if self._client is None:
            try:
                from google import genai
            except ImportError as exc:
                raise ImportError("google-genai package is required. Run: uv sync") from exc

            client_kwargs: dict[str, Any] = {"api_key": self._api_key}
            self._client = genai.Client(**client_kwargs)
        return self._client

    async def generate(
        self,
        prompt: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
        stop_sequences: list[str] | None = None,
        **kwargs,
    ) -> LLMResponse:
        client = self._get_client()

        if max_tokens is not None and max_tokens <= 0:
            raise GoogleAdapterError("max_tokens must be > 0")
        if temperature is not None and not (0.0 <= temperature <= 2.0):
            raise GoogleAdapterError("temperature must be between 0.0 and 2.0 for Google")

        max_tokens = max_tokens or 1024
        temperature = 0.7 if temperature is None else temperature
        config_obj = self._build_generation_config(
            max_tokens=max_tokens,
            temperature=temperature,
            system_prompt=system_prompt,
            stop_sequences=stop_sequences,
            top_p=kwargs.get("top_p"),
            top_k=kwargs.get("top_k"),
        )

        try:
            response = await client.aio.models.generate_content(
                model=self._model_name,
                contents=prompt,
                config=config_obj,
            )
            content = self._extract_text(response)
            finish_reason = "stop"
            candidates = getattr(response, "candidates", None) or []
            if candidates:
                candidate = candidates[0]
                reason = getattr(candidate, "finish_reason", None)
                if reason is not None:
                    finish_reason = getattr(reason, "name", str(reason)).lower()

            return LLMResponse(
                content=content,
                model=self._model_name,
                provider="google",
                usage=self._build_usage(response),
                finish_reason=finish_reason,
                metadata={"response_id": getattr(response, "response_id", "")},
            )
        except Exception as e:
            logger.error(
                "Google generation failed | model=%s | error=%s",
                self._model_name,
                e,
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
        client = self._get_client()
        system_prompt, contents = self._validate_messages(messages)

        if not contents:
            raise GoogleAdapterError(
                "Google chat generation requires at least one user or assistant message"
            )
        if max_tokens is not None and max_tokens <= 0:
            raise GoogleAdapterError("max_tokens must be > 0")
        if temperature is not None and not (0.0 <= temperature <= 2.0):
            raise GoogleAdapterError("temperature must be between 0.0 and 2.0 for Google")

        max_tokens = max_tokens or 1024
        temperature = 0.7 if temperature is None else temperature
        config_obj = self._build_generation_config(
            max_tokens=max_tokens,
            temperature=temperature,
            system_prompt=system_prompt,
            stop_sequences=stop_sequences,
            top_p=kwargs.get("top_p"),
            top_k=kwargs.get("top_k"),
        )

        try:
            if contents[-1].role != "user":
                raise GoogleAdapterError(
                    "Google chat generation requires the last non-system message to be from the user"
                )

            history = contents[:-1]
            last_message = contents[-1].parts[0].text
            chat = client.aio.chats.create(
                model=self._model_name,
                history=history,
                config=config_obj,
            )
            response = await chat.send_message(last_message)

            candidates = getattr(response, "candidates", None) or []
            finish_reason = "stop"
            if candidates:
                reason = getattr(candidates[0], "finish_reason", None)
                if reason is not None:
                    finish_reason = getattr(reason, "name", str(reason)).lower()

            return LLMResponse(
                content=self._extract_text(response),
                model=self._model_name,
                provider="google",
                usage=self._build_usage(response),
                finish_reason=finish_reason,
                metadata={"response_id": getattr(response, "response_id", "")},
            )
        except Exception as e:
            logger.error(
                "Google chat generation failed | model=%s | error=%s",
                self._model_name,
                e,
            )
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
        client = self._get_client()

        if max_tokens is not None and max_tokens <= 0:
            raise GoogleAdapterError("max_tokens must be > 0")
        if temperature is not None and not (0.0 <= temperature <= 2.0):
            raise GoogleAdapterError("temperature must be between 0.0 and 2.0 for Google")

        max_tokens = max_tokens or 1024
        temperature = 0.7 if temperature is None else temperature
        config_obj = self._build_generation_config(
            max_tokens=max_tokens,
            temperature=temperature,
            system_prompt=system_prompt,
            stop_sequences=stop_sequences,
            top_p=kwargs.get("top_p"),
            top_k=kwargs.get("top_k"),
        )

        try:
            stream = await client.aio.models.generate_content_stream(
                model=self._model_name,
                contents=prompt,
                config=config_obj,
            )
            async for chunk in stream:
                text = getattr(chunk, "text", None)
                if isinstance(text, str) and text:
                    yield text
        except Exception as e:
            logger.error(
                "Google stream generation failed | model=%s | error=%s",
                self._model_name,
                e,
            )
            raise

    async def count_tokens(self, text: str) -> int:
        client = self._get_client()
        try:
            result = await client.aio.models.count_tokens(
                model=self._model_name,
                contents=text,
            )
            return int(getattr(result, "total_tokens", 0) or 0)
        except Exception as e:
            logger.warning("Google token counting failed for model=%s: %s", self._model_name, e)
            return max(1, len(text) // 4)

    async def validate_connection(self) -> bool:
        try:
            client = self._get_client()
            response = await client.aio.models.generate_content(
                model=self._model_name,
                contents="Hi",
                config=self._build_generation_config(max_tokens=5, temperature=0.0),
            )
            return bool(self._extract_text(response))
        except Exception as e:
            logger.error(
                "Google connection validation failed | model=%s | error=%s", self._model_name, e
            )
            return False
