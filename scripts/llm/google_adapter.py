"""Google AI adapter for Gemini model inference.

This module implements the BaseLLMAdapter interface for Google's Generative AI API,
enabling cloud-based inference with Gemini Pro and Gemini Ultra models.

Architecture:
    The GoogleAdapter wraps the Google Generative AI Python client to provide:

    1. Content generation via Google AI API
    2. Streaming generation support
    3. Token counting with Google's tokenizer
    4. Multi-modal support (text, images)

Key Features:
    - Full Google AI API support
    - Async streaming generation
    - Native token counting
    - Long context window (up to 1M tokens with Gemini 1.5)
    - Safety settings configuration

Configuration:
    - api_key: Google AI API key (required)
    - model: Model name (e.g., "gemini-pro", "gemini-1.5-pro")
    - safety_settings: Safety threshold settings

Environment Variables:
    - GOOGLE_API_KEY: API key
    - GOOGLE_MODEL: Default model name

Usage:
    >>> from scripts.llm.google_adapter import GoogleAdapter
    >>>
    >>> adapter = GoogleAdapter(
    ...     api_key="AIza...",
    ...     model="gemini-1.5-pro"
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

__all__ = ['GoogleAdapter']


class GoogleAdapter(BaseLLMAdapter):
    """Google AI adapter for Gemini model inference.

    This adapter provides cloud LLM inference using Google's Generative AI API,
    supporting Gemini Pro and Gemini 1.5 Pro models.

    Attributes:
        api_key: Google AI API key
        model: Model name (e.g., "gemini-1.5-pro")

    Example:
        >>> adapter = GoogleAdapter(
        ...     api_key="AIza...",
        ...     model="gemini-1.5-pro"
        ... )
        >>> response = await adapter.generate("Hello!")
    """

    # Default model
    DEFAULT_MODEL = "gemini-1.5-pro"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 60,
        max_retries: int = 3,
        safety_settings: Optional[Dict] = None,
        **kwargs
    ):
        """Initialize Google AI adapter.

        Args:
            api_key: Google AI API key (default: from env GOOGLE_API_KEY)
            model: Model name (default: gemini-1.5-pro)
            base_url: Not used (Google doesn't support custom endpoints)
            timeout: Request timeout in seconds
            max_retries: Retry attempts on failure
            safety_settings: Safety threshold configuration
            **kwargs: Additional options
        """
        # Get from environment if not provided
        self._api_key = api_key or os.environ.get("GOOGLE_API_KEY")
        self._model_name = model or os.environ.get("GOOGLE_MODEL", self.DEFAULT_MODEL)
        self._safety_settings = safety_settings

        # Lazy-loaded client
        self._model = None
        self._configured = False

        # Initialize base class
        super().__init__(
            api_key=self._api_key,
            model=self._model_name,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries
        )

    @property
    def provider(self) -> LLMProvider:
        """Return provider identifier."""
        return LLMProvider.GOOGLE

    def _validate_config(self) -> None:
        """Validate adapter configuration.

        Raises:
            ValueError: If API key not provided
        """
        if not self._api_key:
            raise ValueError(
                "Google AI API key not provided. Set GOOGLE_API_KEY "
                "environment variable or pass api_key to constructor."
            )

    def _get_model(self):
        """Get or create Generative Model (lazy initialization)."""
        if self._model is None:
            try:
                import google.generativeai as genai
            except ImportError:
                raise ImportError(
                    "google-generativeai package is required. "
                    "Install with: pip install google-generativeai"
                )

            # Configure API key
            if not self._configured:
                genai.configure(api_key=self._api_key)
                self._configured = True

            # Create model
            model_kwargs = {}
            if self._safety_settings:
                model_kwargs["safety_settings"] = self._safety_settings

            self._model = genai.GenerativeModel(
                model_name=self._model_name,
                **model_kwargs
            )

        return self._model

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
        model = self._get_model()

        # Build full prompt with system
        full_prompt = prompt
        if system_prompt:
            full_prompt = f"{system_prompt}\n\n{prompt}"

        # Set defaults
        max_tokens = max_tokens or 1024
        temperature = temperature if temperature is not None else 0.7

        # Configure generation
        generation_config = {
            "max_output_tokens": max_tokens,
            "temperature": temperature,
        }

        if stop_sequences:
            generation_config["stop_sequences"] = stop_sequences

        if kwargs.get('top_p'):
            generation_config["top_p"] = kwargs['top_p']
        if kwargs.get('top_k'):
            generation_config["top_k"] = kwargs['top_k']

        try:
            response = await model.generate_content_async(
                full_prompt,
                generation_config=generation_config
            )

            # Extract response
            content = response.text if response.text else ""

            # Get usage metadata if available
            usage = {
                'prompt_tokens': 0,
                'completion_tokens': 0,
                'total_tokens': 0
            }

            if hasattr(response, 'usage_metadata'):
                usage = {
                    'prompt_tokens': getattr(response.usage_metadata, 'prompt_token_count', 0),
                    'completion_tokens': getattr(response.usage_metadata, 'candidates_token_count', 0),
                    'total_tokens': getattr(response.usage_metadata, 'total_token_count', 0)
                }

            # Determine finish reason
            finish_reason = "stop"
            if response.candidates:
                candidate = response.candidates[0]
                if hasattr(candidate, 'finish_reason'):
                    finish_reason = str(candidate.finish_reason.name).lower()

            return LLMResponse(
                content=content,
                model=self._model_name,
                provider="google",
                usage=usage,
                finish_reason=finish_reason
            )

        except Exception as e:
            logger.error(f"Google AI generation failed: {e}")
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
        model = self._get_model()

        # Extract system prompt and convert messages
        system_prompt = None
        chat_history = []

        for msg in messages:
            if msg.role == "system":
                system_prompt = msg.content
            elif msg.role == "user":
                chat_history.append({"role": "user", "parts": [msg.content]})
            elif msg.role == "assistant":
                chat_history.append({"role": "model", "parts": [msg.content]})

        max_tokens = max_tokens or 1024
        temperature = temperature if temperature is not None else 0.7

        generation_config = {
            "max_output_tokens": max_tokens,
            "temperature": temperature,
        }

        if stop_sequences:
            generation_config["stop_sequences"] = stop_sequences

        try:
            # Create chat with history
            chat = model.start_chat(history=chat_history[:-1] if len(chat_history) > 1 else [])

            # Get last user message
            last_message = chat_history[-1]["parts"][0] if chat_history else ""

            # Add system prompt if present
            if system_prompt:
                last_message = f"{system_prompt}\n\n{last_message}"

            response = await chat.send_message_async(
                last_message,
                generation_config=generation_config
            )

            content = response.text if response.text else ""

            usage = {
                'prompt_tokens': 0,
                'completion_tokens': 0,
                'total_tokens': 0
            }

            if hasattr(response, 'usage_metadata'):
                usage = {
                    'prompt_tokens': getattr(response.usage_metadata, 'prompt_token_count', 0),
                    'completion_tokens': getattr(response.usage_metadata, 'candidates_token_count', 0),
                    'total_tokens': getattr(response.usage_metadata, 'total_token_count', 0)
                }

            return LLMResponse(
                content=content,
                model=self._model_name,
                provider="google",
                usage=usage,
                finish_reason="stop"
            )

        except Exception as e:
            logger.error(f"Google AI chat generation failed: {e}")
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
        model = self._get_model()

        full_prompt = prompt
        if system_prompt:
            full_prompt = f"{system_prompt}\n\n{prompt}"

        max_tokens = max_tokens or 1024
        temperature = temperature if temperature is not None else 0.7

        generation_config = {
            "max_output_tokens": max_tokens,
            "temperature": temperature,
        }

        if stop_sequences:
            generation_config["stop_sequences"] = stop_sequences

        try:
            response = await model.generate_content_async(
                full_prompt,
                generation_config=generation_config,
                stream=True
            )

            async for chunk in response:
                if chunk.text:
                    yield chunk.text

        except Exception as e:
            logger.error(f"Google AI stream generation failed: {e}")
            raise

    async def count_tokens(self, text: str) -> int:
        """Count tokens using Google's tokenizer.

        Args:
            text: Text to tokenize

        Returns:
            Token count
        """
        try:
            model = self._get_model()
            result = await model.count_tokens_async(text)
            return result.total_tokens
        except Exception as e:
            logger.warning(f"Token counting failed: {e}")
            # Fallback estimate
            return len(text) // 4

    async def validate_connection(self) -> bool:
        """Validate API connection.

        Returns:
            True if connection successful
        """
        try:
            model = self._get_model()

            # Quick test with minimal tokens
            response = await model.generate_content_async(
                "Hi",
                generation_config={"max_output_tokens": 5}
            )

            return bool(response.text)

        except Exception as e:
            logger.error(f"Google AI connection validation failed: {e}")
            return False
