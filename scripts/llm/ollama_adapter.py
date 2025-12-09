"""Ollama adapter for local model inference.

This module implements the BaseLLMAdapter interface for Ollama,
enabling local inference with various open-source models.

Architecture:
    The OllamaAdapter wraps the Ollama REST API to provide:

    1. Local model inference via HTTP
    2. Streaming generation support
    3. Model management (pull, list)
    4. Compatible with all Ollama models

Key Features:
    - Local inference without API keys
    - Wide model support (Llama, Mistral, Gemma, etc.)
    - Async streaming generation
    - Model management utilities
    - Zero-config with default Ollama server

Configuration:
    - base_url: Ollama server URL (default: http://localhost:11434)
    - model: Model name (e.g., "llama3:8b", "mistral:7b")
    - timeout: Request timeout for long generations

Environment Variables:
    - OLLAMA_BASE_URL: Server URL
    - OLLAMA_MODEL: Default model name

Usage:
    >>> from scripts.llm.ollama_adapter import OllamaAdapter
    >>>
    >>> adapter = OllamaAdapter(
    ...     model="llama3:8b"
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

__all__ = ['OllamaAdapter']


class OllamaAdapter(BaseLLMAdapter):
    """Ollama adapter for local model inference.

    This adapter provides local LLM inference using Ollama's REST API,
    supporting various open-source models like Llama, Mistral, and Gemma.

    Attributes:
        base_url: Ollama server URL
        model: Model name (e.g., "llama3:8b")

    Example:
        >>> adapter = OllamaAdapter(
        ...     model="llama3:8b"
        ... )
        >>> response = await adapter.generate("Hello!")
    """

    DEFAULT_BASE_URL = "http://localhost:11434"
    DEFAULT_MODEL = "llama3:8b"

    def __init__(
        self,
        api_key: Optional[str] = None,  # Not used, for interface compatibility
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 120,
        max_retries: int = 3,
        **kwargs
    ):
        """Initialize Ollama adapter.

        Args:
            api_key: Ignored (Ollama doesn't require auth)
            model: Model name (default: from env OLLAMA_MODEL or llama3:8b)
            base_url: Ollama server URL (default: http://localhost:11434)
            timeout: Request timeout in seconds
            max_retries: Retry attempts on failure
            **kwargs: Additional options
        """
        # Get from environment if not provided
        self._base_url = base_url or os.environ.get("OLLAMA_BASE_URL", self.DEFAULT_BASE_URL)
        self._model = model or os.environ.get("OLLAMA_MODEL", self.DEFAULT_MODEL)

        # HTTP client
        self._client = None

        # Store generation defaults
        self._default_options = {
            'temperature': kwargs.get('temperature', 0.7),
            'top_p': kwargs.get('top_p', 0.95),
            'top_k': kwargs.get('top_k', 40),
            'repeat_penalty': kwargs.get('repeat_penalty', 1.1),
        }

        # Initialize base class
        super().__init__(
            api_key=None,
            model=self._model,
            base_url=self._base_url,
            timeout=timeout,
            max_retries=max_retries
        )

    @property
    def provider(self) -> LLMProvider:
        """Return provider identifier."""
        return LLMProvider.OLLAMA

    def _validate_config(self) -> None:
        """Validate adapter configuration.

        Raises:
            ValueError: If model not specified
        """
        if not self._model:
            raise ValueError(
                "Ollama model not specified. Set OLLAMA_MODEL environment "
                "variable or pass model to constructor."
            )

    async def _get_client(self):
        """Get or create HTTP client (lazy initialization)."""
        if self._client is None:
            try:
                import httpx
            except ImportError:
                raise ImportError(
                    "httpx package is required. Install with: pip install httpx"
                )

            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=float(self.timeout)
            )

        return self._client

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
            system_prompt: System prompt to prepend
            stop_sequences: Stop generation sequences
            **kwargs: Additional generation parameters

        Returns:
            LLMResponse with generated content
        """
        client = await self._get_client()

        # Build options
        options = {
            "temperature": temperature if temperature is not None else self._default_options['temperature'],
            "top_p": kwargs.get('top_p', self._default_options['top_p']),
            "top_k": kwargs.get('top_k', self._default_options['top_k']),
            "repeat_penalty": kwargs.get('repeat_penalty', self._default_options['repeat_penalty']),
        }

        if max_tokens:
            options["num_predict"] = max_tokens

        if stop_sequences:
            options["stop"] = stop_sequences

        # Build request
        request_data = {
            "model": self._model,
            "prompt": prompt,
            "stream": False,
            "options": options
        }

        if system_prompt:
            request_data["system"] = system_prompt

        try:
            response = await client.post("/api/generate", json=request_data)
            response.raise_for_status()

            data = response.json()

            # Extract response
            content = data.get("response", "")

            # Calculate token usage
            prompt_tokens = data.get("prompt_eval_count", 0)
            completion_tokens = data.get("eval_count", 0)

            return LLMResponse(
                content=content,
                model=data.get("model", self._model),
                provider="ollama",
                usage={
                    'prompt_tokens': prompt_tokens,
                    'completion_tokens': completion_tokens,
                    'total_tokens': prompt_tokens + completion_tokens
                },
                finish_reason=data.get("done_reason", "stop"),
                metadata={
                    'total_duration': data.get("total_duration"),
                    'load_duration': data.get("load_duration"),
                    'eval_duration': data.get("eval_duration")
                }
            )

        except Exception as e:
            logger.error(f"Ollama generation failed: {e}")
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
        client = await self._get_client()

        # Convert to Ollama format
        ollama_messages = [
            {"role": msg.role, "content": msg.content}
            for msg in messages
        ]

        # Build options
        options = {
            "temperature": temperature if temperature is not None else self._default_options['temperature'],
            "top_p": kwargs.get('top_p', self._default_options['top_p']),
            "top_k": kwargs.get('top_k', self._default_options['top_k']),
        }

        if max_tokens:
            options["num_predict"] = max_tokens

        if stop_sequences:
            options["stop"] = stop_sequences

        request_data = {
            "model": self._model,
            "messages": ollama_messages,
            "stream": False,
            "options": options
        }

        try:
            response = await client.post("/api/chat", json=request_data)
            response.raise_for_status()

            data = response.json()

            # Extract response
            content = data.get("message", {}).get("content", "")

            prompt_tokens = data.get("prompt_eval_count", 0)
            completion_tokens = data.get("eval_count", 0)

            return LLMResponse(
                content=content,
                model=data.get("model", self._model),
                provider="ollama",
                usage={
                    'prompt_tokens': prompt_tokens,
                    'completion_tokens': completion_tokens,
                    'total_tokens': prompt_tokens + completion_tokens
                },
                finish_reason=data.get("done_reason", "stop")
            )

        except Exception as e:
            logger.error(f"Ollama chat generation failed: {e}")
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
        client = await self._get_client()

        options = {
            "temperature": temperature if temperature is not None else self._default_options['temperature'],
        }

        if max_tokens:
            options["num_predict"] = max_tokens

        if stop_sequences:
            options["stop"] = stop_sequences

        request_data = {
            "model": self._model,
            "prompt": prompt,
            "stream": True,
            "options": options
        }

        if system_prompt:
            request_data["system"] = system_prompt

        try:
            import json

            async with client.stream("POST", "/api/generate", json=request_data) as response:
                response.raise_for_status()

                async for line in response.aiter_lines():
                    if line:
                        try:
                            data = json.loads(line)
                            if "response" in data:
                                yield data["response"]
                            if data.get("done"):
                                break
                        except json.JSONDecodeError:
                            continue

        except Exception as e:
            logger.error(f"Ollama stream generation failed: {e}")
            raise

    async def count_tokens(self, text: str) -> int:
        """Count tokens (approximate).

        Ollama doesn't provide a standalone tokenizer API,
        so we estimate based on typical tokenization.

        Args:
            text: Text to tokenize

        Returns:
            Estimated token count
        """
        # Rough estimate: ~4 characters per token
        return len(text) // 4

    async def validate_connection(self) -> bool:
        """Validate connection to Ollama server.

        Returns:
            True if server is accessible and model available
        """
        try:
            client = await self._get_client()

            # Check server is up
            response = await client.get("/api/tags")
            response.raise_for_status()

            # Check model is available
            data = response.json()
            models = [m.get("name", "") for m in data.get("models", [])]

            # Check if our model (or a variant) is available
            model_base = self._model.split(":")[0]
            available = any(model_base in m for m in models)

            if not available:
                logger.warning(f"Model {self._model} not found. Available: {models}")
                return False

            return True

        except Exception as e:
            logger.error(f"Ollama connection validation failed: {e}")
            return False

    async def list_models(self) -> List[str]:
        """List available models on Ollama server.

        Returns:
            List of available model names
        """
        try:
            client = await self._get_client()
            response = await client.get("/api/tags")
            response.raise_for_status()

            data = response.json()
            return [m.get("name", "") for m in data.get("models", [])]

        except Exception as e:
            logger.error(f"Failed to list Ollama models: {e}")
            return []

    async def pull_model(self, model_name: str) -> bool:
        """Pull a model from Ollama registry.

        Args:
            model_name: Model to pull (e.g., "llama3:8b")

        Returns:
            True if pull successful
        """
        try:
            client = await self._get_client()

            response = await client.post(
                "/api/pull",
                json={"name": model_name},
                timeout=None  # Pulling can take a long time
            )
            response.raise_for_status()

            return True

        except Exception as e:
            logger.error(f"Failed to pull model {model_name}: {e}")
            return False
