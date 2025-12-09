"""Anthropic adapter for Claude model inference.

This module implements the BaseLLMAdapter interface for Anthropic's API,
enabling cloud-based inference with Claude 2, Claude 3, and Claude 3.5 models.

Architecture:
    The AnthropicAdapter wraps the Anthropic Python client to provide:

    1. Message completion via Anthropic API
    2. Streaming generation support
    3. Token counting with Anthropic's tokenizer
    4. Retry logic with exponential backoff

Key Features:
    - Full Anthropic API support
    - Async streaming generation
    - Claude-specific prompt formatting
    - Long context window support (Claude 3)
    - Rate limit handling with retries

Configuration:
    - api_key: Anthropic API key (required)
    - model: Model name (e.g., "claude-3-opus-20240229")
    - base_url: Custom endpoint (optional)
    - max_tokens: Maximum output tokens

Environment Variables:
    - ANTHROPIC_API_KEY: API key
    - ANTHROPIC_MODEL: Default model name
    - ANTHROPIC_BASE_URL: Custom API base URL

Usage:
    >>> from scripts.llm.anthropic_adapter import AnthropicAdapter
    >>>
    >>> adapter = AnthropicAdapter(
    ...     api_key="sk-ant-...",
    ...     model="claude-3-sonnet-20240229"
    ... )
    >>>
    >>> # Generate text
    >>> response = await adapter.generate("What is tuberculosis?")
    >>> print(response.content)

See Also:
    - scripts/llm/base_adapter.py: Base adapter interface
    - config.py: LLM provider configuration
"""

import logging
import os
from typing import Any, AsyncIterator, Dict, List, Optional

from .base_adapter import (
    BaseLLMAdapter,
    LLMMessage,
    LLMProvider,
    LLMResponse
)

logger = logging.getLogger(__name__)

__all__ = ['AnthropicAdapter']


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
        "haiku": "claude-3-haiku-20240307"
    }

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 60,
        max_retries: int = 3,
        **kwargs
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
        self._model = model or os.environ.get(
            "ANTHROPIC_MODEL",
            self.DEFAULT_MODELS["sonnet"]
        )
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
            max_retries=max_retries
        )

    @property
    def provider(self) -> LLMProvider:
        """Return provider identifier."""
        return LLMProvider.ANTHROPIC

    def _validate_config(self) -> None:
        """Validate adapter configuration.

        Raises:
            ValueError: If API key not provided
        """
        if not self._api_key:
            raise ValueError(
                "Anthropic API key not provided. Set ANTHROPIC_API_KEY "
                "environment variable or pass api_key to constructor."
            )

    async def _get_async_client(self):
        """Get or create async Anthropic client (lazy initialization)."""
        if self._async_client is None:
            try:
                from anthropic import AsyncAnthropic
            except ImportError:
                raise ImportError(
                    "anthropic package is required. Install with: pip install anthropic"
                )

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
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        system_prompt: Optional[str] = None,
        stop_sequences: Optional[List[str]] = None,
        **kwargs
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
            if kwargs.get('top_p'):
                create_kwargs["top_p"] = kwargs['top_p']
            if kwargs.get('top_k'):
                create_kwargs["top_k"] = kwargs['top_k']

            response = await client.messages.create(**create_kwargs)

            # Extract response content
            content = ""
            if response.content:
                for block in response.content:
                    if hasattr(block, 'text'):
                        content += block.text

            return LLMResponse(
                content=content,
                model=response.model,
                provider="anthropic",
                usage={
                    'prompt_tokens': response.usage.input_tokens,
                    'completion_tokens': response.usage.output_tokens,
                    'total_tokens': response.usage.input_tokens + response.usage.output_tokens
                },
                finish_reason=response.stop_reason or "end_turn",
                metadata={
                    'id': response.id
                }
            )

        except Exception as e:
            logger.error(f"Anthropic generation failed: {e}")
            raise

    async def generate_chat(
        self,
        messages: List[LLMMessage],
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        stop_sequences: Optional[List[str]] = None,
        **kwargs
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
        client = await self._get_async_client()

        # Separate system message from conversation
        system_prompt = None
        api_messages = []

        for msg in messages:
            if msg.role == "system":
                system_prompt = msg.content
            else:
                api_messages.append({
                    "role": msg.role,
                    "content": msg.content
                })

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

            content = ""
            if response.content:
                for block in response.content:
                    if hasattr(block, 'text'):
                        content += block.text

            return LLMResponse(
                content=content,
                model=response.model,
                provider="anthropic",
                usage={
                    'prompt_tokens': response.usage.input_tokens,
                    'completion_tokens': response.usage.output_tokens,
                    'total_tokens': response.usage.input_tokens + response.usage.output_tokens
                },
                finish_reason=response.stop_reason or "end_turn"
            )

        except Exception as e:
            logger.error(f"Anthropic chat generation failed: {e}")
            raise

    async def stream_generate(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        system_prompt: Optional[str] = None,
        stop_sequences: Optional[List[str]] = None,
        **kwargs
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
            logger.error(f"Anthropic stream generation failed: {e}")
            raise

    async def count_tokens(self, text: str) -> int:
        """Count tokens (approximate for Anthropic).

        Anthropic doesn't provide a public tokenizer, so we estimate.

        Args:
            text: Text to tokenize

        Returns:
            Estimated token count
        """
        # Anthropic uses a similar tokenizer to GPT models
        # Rough estimate: ~4 characters per token
        try:
            # Try using tiktoken as approximation
            import tiktoken
            encoding = tiktoken.get_encoding("cl100k_base")
            return len(encoding.encode(text))
        except ImportError:
            # Fallback estimate
            return len(text) // 4

    async def validate_connection(self) -> bool:
        """Validate API connection.

        Returns:
            True if connection successful
        """
        try:
            client = await self._get_async_client()

            # Quick test with minimal tokens
            response = await client.messages.create(
                model=self._model,
                messages=[{"role": "user", "content": "Hi"}],
                max_tokens=5
            )

            return bool(response.content)

        except Exception as e:
            logger.error(f"Anthropic connection validation failed: {e}")
            return False
