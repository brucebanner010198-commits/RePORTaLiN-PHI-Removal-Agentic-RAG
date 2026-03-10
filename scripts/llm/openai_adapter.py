"""OpenAI adapter for GPT model inference.

This module implements the BaseLLMAdapter interface for OpenAI's API,
enabling cloud-based inference with GPT-3.5, GPT-4, and GPT-4-turbo models.

Architecture:
    The OpenAIAdapter wraps the OpenAI Python client to provide:

    1. Chat completion via OpenAI API
    2. Streaming generation support
    3. Token counting with tiktoken
    4. Retry logic with exponential backoff

Key Features:
    - Full OpenAI API support
    - Async streaming generation
    - Accurate token counting via tiktoken
    - Compatible with Azure OpenAI (via base_url)
    - Rate limit handling with retries

Configuration:
    - api_key: OpenAI API key (required)
    - model: Model name (e.g., "gpt-4", "gpt-3.5-turbo")
    - base_url: Custom endpoint (for Azure or proxies)
    - organization: OpenAI organization ID (optional)

Environment Variables:
    - OPENAI_API_KEY: API key
    - OPENAI_MODEL: Default model name
    - OPENAI_BASE_URL: Custom API base URL
    - OPENAI_ORGANIZATION: Organization ID

Usage:
    >>> from scripts.llm.openai_adapter import OpenAIAdapter
    >>>
    >>> adapter = OpenAIAdapter(
    ...     api_key="sk-...",
    ...     model="gpt-4"
    ... )
    >>>
    >>> # Generate text
    >>> response = await adapter.generate("What is tuberculosis?")
    >>> print(response.content)
    >>>
    >>> # Stream generation
    >>> async for chunk in adapter.stream_generate("Explain TB-LAM"):
    ...     print(chunk, end='', flush=True)

See Also:
    - scripts/llm/base_adapter.py: Base adapter interface
    - config.py: LLM provider configuration
"""

import os
from collections.abc import AsyncIterator

from scripts.utils import logging_system as log

from .base_adapter import BaseLLMAdapter, LLMMessage, LLMProvider, LLMResponse

logger = log.get_logger(__name__)

__all__ = ["OpenAIAdapter"]


class OpenAIAdapter(BaseLLMAdapter):
    """OpenAI adapter for GPT model inference.

    This adapter provides cloud LLM inference using OpenAI's API,
    supporting GPT-3.5, GPT-4, and GPT-4-turbo models.

    Attributes:
        api_key: OpenAI API key
        model: Model name (e.g., "gpt-4")
        organization: OpenAI organization ID (optional)

    Example:
        >>> adapter = OpenAIAdapter(
        ...     api_key="sk-...",
        ...     model="gpt-4"
        ... )
        >>> response = await adapter.generate("Hello!")
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: int = 60,
        max_retries: int = 3,
        organization: str | None = None,
        **kwargs,
    ):
        """Initialize OpenAI adapter.

        Args:
            api_key: OpenAI API key (default: from env OPENAI_API_KEY)
            model: Model name (default: from env OPENAI_MODEL or "gpt-4")
            base_url: Custom API endpoint (for Azure, proxies)
            timeout: Request timeout in seconds
            max_retries: Retry attempts on failure
            organization: OpenAI organization ID
            **kwargs: Additional options
        """
        # Get from environment if not provided
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self._model = model or os.environ.get("OPENAI_MODEL", "gpt-4")
        self._base_url = base_url or os.environ.get("OPENAI_BASE_URL")
        self._organization = organization or os.environ.get("OPENAI_ORGANIZATION")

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
        return LLMProvider.OPENAI

    def _validate_config(self) -> None:
        """Validate adapter configuration.

        Raises:
            ValueError: If API key not provided
        """
        if not self._api_key:
            raise ValueError(
                "OpenAI API key not provided. Set OPENAI_API_KEY environment "
                "variable or pass api_key to constructor."
            )

    def _get_client(self):
        """Get or create OpenAI client (lazy initialization)."""
        if self._client is None:
            try:
                from openai import OpenAI
            except ImportError:
                raise ImportError("openai package is required. Run: uv sync") from None

            client_kwargs = {
                "api_key": self._api_key,
                "timeout": self.timeout,
                "max_retries": self.max_retries,
            }

            if self._base_url:
                client_kwargs["base_url"] = self._base_url
            if self._organization:
                client_kwargs["organization"] = self._organization

            self._client = OpenAI(**client_kwargs)

        return self._client

    async def _get_async_client(self):
        """Get or create async OpenAI client (lazy initialization)."""
        if self._async_client is None:
            try:
                from openai import AsyncOpenAI
            except ImportError:
                raise ImportError("openai package is required. Run: uv sync") from None

            client_kwargs = {
                "api_key": self._api_key,
                "timeout": self.timeout,
                "max_retries": self.max_retries,
            }

            if self._base_url:
                client_kwargs["base_url"] = self._base_url
            if self._organization:
                client_kwargs["organization"] = self._organization

            self._async_client = AsyncOpenAI(**client_kwargs)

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
            system_prompt: System prompt to prepend
            stop_sequences: Stop generation sequences
            **kwargs: Additional generation parameters

        Returns:
            LLMResponse with generated content
        """
        client = await self._get_async_client()

        # Build messages
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        # Set defaults
        max_tokens = max_tokens or 1024
        temperature = temperature if temperature is not None else 0.7

        try:
            response = await client.chat.completions.create(
                model=self._model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                stop=stop_sequences,
                **{
                    k: v
                    for k, v in kwargs.items()
                    if k
                    in [
                        "top_p",
                        "frequency_penalty",
                        "presence_penalty",
                        "logit_bias",
                        "user",
                        "seed",
                    ]
                },
            )

            # Extract response
            content = response.choices[0].message.content or ""
            usage = response.usage

            return LLMResponse(
                content=content,
                model=response.model,
                provider="openai",
                usage={
                    "prompt_tokens": usage.prompt_tokens if usage else 0,
                    "completion_tokens": usage.completion_tokens if usage else 0,
                    "total_tokens": usage.total_tokens if usage else 0,
                },
                finish_reason=response.choices[0].finish_reason or "stop",
                metadata={"id": response.id, "created": response.created},
            )

        except Exception as e:
            logger.error(f"OpenAI generation failed: {e}")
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
        client = await self._get_async_client()

        # Convert to OpenAI format
        api_messages = [{"role": msg.role, "content": msg.content} for msg in messages]

        max_tokens = max_tokens or 1024
        temperature = temperature if temperature is not None else 0.7

        try:
            response = await client.chat.completions.create(
                model=self._model,
                messages=api_messages,
                max_tokens=max_tokens,
                temperature=temperature,
                stop=stop_sequences,
                **{
                    k: v
                    for k, v in kwargs.items()
                    if k
                    in [
                        "top_p",
                        "frequency_penalty",
                        "presence_penalty",
                        "logit_bias",
                        "user",
                        "seed",
                    ]
                },
            )

            content = response.choices[0].message.content or ""
            usage = response.usage

            return LLMResponse(
                content=content,
                model=response.model,
                provider="openai",
                usage={
                    "prompt_tokens": usage.prompt_tokens if usage else 0,
                    "completion_tokens": usage.completion_tokens if usage else 0,
                    "total_tokens": usage.total_tokens if usage else 0,
                },
                finish_reason=response.choices[0].finish_reason or "stop",
            )

        except Exception as e:
            logger.error(f"OpenAI chat generation failed: {e}")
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

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        max_tokens = max_tokens or 1024
        temperature = temperature if temperature is not None else 0.7

        try:
            stream = await client.chat.completions.create(
                model=self._model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                stop=stop_sequences,
                stream=True,
            )

            async for chunk in stream:
                if chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content

        except Exception as e:
            logger.error(f"OpenAI stream generation failed: {e}")
            raise

    async def count_tokens(self, text: str) -> int:
        """Count tokens using tiktoken.

        Args:
            text: Text to tokenize

        Returns:
            Token count
        """
        try:
            import tiktoken

            # Get encoding for model
            try:
                encoding = tiktoken.encoding_for_model(self._model)
            except KeyError:
                # Fallback to cl100k_base for newer models
                encoding = tiktoken.get_encoding("cl100k_base")

            return len(encoding.encode(text))

        except ImportError:
            logger.warning("tiktoken not installed, using estimate")
            # Rough estimate: ~4 chars per token
            return len(text) // 4

    async def validate_connection(self) -> bool:
        """Validate API connection.

        Returns:
            True if connection successful
        """
        try:
            client = await self._get_async_client()

            # Quick test with minimal tokens
            response = await client.chat.completions.create(
                model=self._model, messages=[{"role": "user", "content": "Hi"}], max_tokens=5
            )

            return bool(response.choices)

        except Exception as e:
            logger.error(f"OpenAI connection validation failed: {e}")
            return False
