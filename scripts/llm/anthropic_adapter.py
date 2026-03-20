"""Canonical Anthropic adapter for RePORTaLiN.

This module implements the ``BaseLLMAdapter`` interface for Anthropic's
Messages API using the official Python SDK. It is the active cloud-provider
adapter for Claude models in the single-study, privacy-first, local-first
runtime.

Supported capabilities:
- async text generation via ``AsyncAnthropic.messages.create``
- async chat generation via Anthropic Messages API
- async streaming via ``client.messages.stream(...).text_stream``
- token counting via ``client.messages.count_tokens`` when available
- fail-fast configuration validation and lazy SDK initialization

Design rules:
- API keys must never be logged.
- System prompts must use the top-level ``system`` parameter, not a ``system`` message role.
- Response text extraction must be deterministic and text-block only.
- SDK/API failures must be logged clearly without leaking secrets.
"""

import os
from collections.abc import AsyncIterator
from typing import Any

from scripts.utils import logging_system as log

from .base_adapter import BaseLLMAdapter, LLMMessage, LLMProvider, LLMResponse

logger = log.get_logger(__name__)

__all__ = ["AnthropicAdapter", "AnthropicAdapterError"]


class AnthropicAdapterError(ValueError):
    """Raised when Anthropic adapter configuration or message structure is invalid."""


class AnthropicAdapter(BaseLLMAdapter):
    """Anthropic adapter for Claude model inference.

    This adapter provides cloud LLM inference using Anthropic's API,
    supporting Claude 2, Claude 3, and Claude 3.5 models.

    Attributes:
        api_key: Anthropic API key
        model: Model name (e.g., "claude-3-opus-20240229")

    Example:
        >>> adapter = AnthropicAdapter(
        ...     api_key="sk-ant-...",
        ...     model="claude-3-sonnet-20240229"
        ... )
        >>> response = await adapter.generate("Hello!")
    """

    # Default models by tier
    DEFAULT_MODELS = {
        "opus": "claude-3-opus-20240229",
        "sonnet": "claude-3-5-sonnet-20241022",
        "haiku": "claude-3-haiku-20240307",
    }

    def _build_usage(self, response: Any) -> dict[str, int]:
        """Extract token-usage fields from an Anthropic response object."""
        usage = getattr(response, "usage", None)
        if usage is None:
            return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        prompt_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        return {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        }

    def _extract_text_blocks(self, response: Any) -> str:
        """Return concatenated text content from Anthropic content blocks only."""
        parts: list[str] = []
        for block in getattr(response, "content", []) or []:
            text = getattr(block, "text", None)
            if isinstance(text, str) and text:
                parts.append(text)
        return "".join(parts)

    def _validate_messages(
        self, messages: list[LLMMessage]
    ) -> tuple[str | None, list[dict[str, str]]]:
        """Split out the system prompt and validate Anthropic-compatible chat roles."""
        system_parts: list[str] = []
        api_messages: list[dict[str, str]] = []
        for msg in messages:
            if msg.role == "system":
                system_parts.append(msg.content)
                continue
            if msg.role not in {"user", "assistant"}:
                raise AnthropicAdapterError(
                    f"Unsupported Anthropic chat role: {msg.role}. Only 'system', 'user', and 'assistant' are supported."
                )
            api_messages.append({"role": msg.role, "content": msg.content})
        system_prompt = "\n\n".join(part for part in system_parts if part)
        return (system_prompt or None), api_messages

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: int = 60,
        max_retries: int = 3,
        **kwargs,
    ):
        """Initialize Anthropic adapter.

        Args:
            api_key: Anthropic API key (default: from env ANTHROPIC_API_KEY)
            model: Model name (default: from env or claude-3-sonnet)
            base_url: Custom API endpoint
            timeout: Request timeout in seconds
            max_retries: Retry attempts on failure
            **kwargs: Additional options
        """
        # Get from environment if not provided
        self._api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        self._model = model or os.environ.get("ANTHROPIC_MODEL", self.DEFAULT_MODELS["sonnet"])
        self._base_url = base_url or os.environ.get("ANTHROPIC_BASE_URL")

        # Lazy-loaded client
        self._client = None
        self._async_client = None

        # Initialize base class
        super().__init__(
            api_key=self._api_key,
            model=self._model,
            base_url=self._base_url,
            timeout=timeout,
            max_retries=max_retries,
        )

    @property
    def provider(self) -> LLMProvider:
        """Return provider identifier."""
        return LLMProvider.ANTHROPIC

    def _validate_config(self) -> None:
        """Validate adapter configuration.

        Raises:
            AnthropicAdapterError: If API key not provided
        """
        if not self._api_key:
            raise AnthropicAdapterError(
                "Anthropic API key not provided. Set ANTHROPIC_API_KEY or pass api_key explicitly."
            )

    async def _get_async_client(self):
        """Get or create async Anthropic client (lazy initialization)."""
        if self._async_client is None:
            try:
                from anthropic import AsyncAnthropic
            except ImportError:
                raise ImportError("anthropic package is required. Run: uv sync") from None

            client_kwargs = {
                "api_key": self._api_key,
                "timeout": float(self.timeout),
                "max_retries": self.max_retries,
            }

            if self._base_url:
                client_kwargs["base_url"] = self._base_url

            self._async_client = AsyncAnthropic(**client_kwargs)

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
        """Generate text from prompt.

        Args:
            prompt: Input prompt text
            max_tokens: Maximum tokens to generate (default: 1024)
            temperature: Sampling temperature (default: 0.7)
            system_prompt: System prompt
            stop_sequences: Stop generation sequences
            **kwargs: Additional generation parameters

        Returns:
            LLMResponse with generated content
        """
        client = await self._get_async_client()

        if max_tokens is not None and max_tokens <= 0:
            raise AnthropicAdapterError("max_tokens must be > 0")
        if temperature is not None and not (0.0 <= temperature <= 1.0):
            raise AnthropicAdapterError("temperature must be between 0.0 and 1.0 for Anthropic")

        # Build messages (Anthropic uses messages format)
        messages = [{"role": "user", "content": prompt}]

        # Set defaults
        max_tokens = max_tokens or 1024
        temperature = temperature if temperature is not None else 0.7

        try:
            create_kwargs = {
                "model": self._model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }

            if system_prompt:
                create_kwargs["system"] = system_prompt

            if stop_sequences:
                create_kwargs["stop_sequences"] = stop_sequences

            # Add optional parameters
            if kwargs.get("top_p"):
                create_kwargs["top_p"] = kwargs["top_p"]
            if kwargs.get("top_k"):
                create_kwargs["top_k"] = kwargs["top_k"]

            response = await client.messages.create(**create_kwargs)

            content = self._extract_text_blocks(response)

            return LLMResponse(
                content=content,
                model=response.model,
                provider="anthropic",
                usage=self._build_usage(response),
                finish_reason=response.stop_reason or "end_turn",
                metadata={
                    "id": getattr(response, "id", ""),
                    "request_id": getattr(response, "_request_id", ""),
                },
            )

        except Exception as e:
            logger.error(
                "Anthropic generation failed | model=%s | request_id=%s | error=%s",
                self._model,
                getattr(e, "request_id", "") or getattr(e, "_request_id", ""),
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
        """Generate response from chat messages.

        Args:
            messages: List of LLMMessage objects
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            stop_sequences: Stop sequences
            **kwargs: Additional parameters

        Returns:
            LLMResponse with generated content
        """
        system_prompt, api_messages = self._validate_messages(messages)

        if not api_messages:
            raise AnthropicAdapterError(
                "Anthropic chat generation requires at least one user or assistant message"
            )

        if max_tokens is not None and max_tokens <= 0:
            raise AnthropicAdapterError("max_tokens must be > 0")
        if temperature is not None and not (0.0 <= temperature <= 1.0):
            raise AnthropicAdapterError("temperature must be between 0.0 and 1.0 for Anthropic")

        client = await self._get_async_client()

        max_tokens = max_tokens or 1024
        temperature = temperature if temperature is not None else 0.7

        try:
            create_kwargs = {
                "model": self._model,
                "messages": api_messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }

            if system_prompt:
                create_kwargs["system"] = system_prompt

            if stop_sequences:
                create_kwargs["stop_sequences"] = stop_sequences

            response = await client.messages.create(**create_kwargs)

            content = self._extract_text_blocks(response)

            return LLMResponse(
                content=content,
                model=response.model,
                provider="anthropic",
                usage=self._build_usage(response),
                finish_reason=response.stop_reason or "end_turn",
                metadata={
                    "id": getattr(response, "id", ""),
                    "request_id": getattr(response, "_request_id", ""),
                },
            )

        except Exception as e:
            logger.error(
                "Anthropic chat generation failed | model=%s | request_id=%s | error=%s",
                self._model,
                getattr(e, "request_id", "") or getattr(e, "_request_id", ""),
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
        """Stream generate tokens.

        Args:
            prompt: Input prompt
            max_tokens: Maximum tokens
            temperature: Sampling temperature
            system_prompt: System prompt
            stop_sequences: Stop sequences
            **kwargs: Additional parameters

        Yields:
            Generated tokens as strings
        """
        client = await self._get_async_client()

        if max_tokens is not None and max_tokens <= 0:
            raise AnthropicAdapterError("max_tokens must be > 0")
        if temperature is not None and not (0.0 <= temperature <= 1.0):
            raise AnthropicAdapterError("temperature must be between 0.0 and 1.0 for Anthropic")

        messages = [{"role": "user", "content": prompt}]
        max_tokens = max_tokens or 1024
        temperature = temperature if temperature is not None else 0.7

        try:
            create_kwargs = {
                "model": self._model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }

            if system_prompt:
                create_kwargs["system"] = system_prompt

            if stop_sequences:
                create_kwargs["stop_sequences"] = stop_sequences

            async with client.messages.stream(**create_kwargs) as stream:
                async for text in stream.text_stream:
                    yield text

        except Exception as e:
            logger.error(
                "Anthropic stream generation failed | model=%s | request_id=%s | error=%s",
                self._model,
                getattr(e, "request_id", "") or getattr(e, "_request_id", ""),
                e,
            )
            raise

    async def count_tokens(self, text: str) -> int:
        """Count input tokens using Anthropic's token-counting API when available."""
        client = await self._get_async_client()
        try:
            result = await client.messages.count_tokens(
                model=self._model,
                messages=[{"role": "user", "content": text}],
            )
            return int(getattr(result, "input_tokens", 0) or 0)
        except Exception as e:
            logger.warning("Anthropic token counting failed for model=%s: %s", self._model, e)
            return max(1, len(text) // 4)

    async def validate_connection(self) -> bool:
        """Validate API connection.

        Returns:
            True if connection successful
        """
        try:
            client = await self._get_async_client()

            # Quick test with minimal tokens
            response = await client.messages.create(
                model=self._model, messages=[{"role": "user", "content": "Hi"}], max_tokens=5
            )

            return bool(self._extract_text_blocks(response))

        except Exception as e:
            logger.error(
                "Anthropic connection validation failed | model=%s | request_id=%s | error=%s",
                self._model,
                getattr(e, "request_id", "") or getattr(e, "_request_id", ""),
                e,
            )
            return False
