"""Synchronous LLM adapter wrapper for RAG integration.

This module provides a synchronous wrapper around the async BaseLLMAdapter
interface, enabling use with the RAG workflow nodes which expect synchronous
`generate()` calls.

Architecture:
    The SyncLLMAdapter wraps any BaseLLMAdapter and provides:

    1. Synchronous `generate()` method for RAG nodes
    2. Automatic event loop handling
    3. Thread-safe execution
    4. Graceful fallback for missing async adapters

Key Features:
    - Sync wrapper for async adapters
    - Compatible with all RAG nodes
    - Thread-safe asyncio handling
    - Fallback for testing without LLM

Usage:
    >>> from scripts.llm import get_adapter
    >>> from scripts.llm.sync_adapter import SyncLLMAdapter
    >>>
    >>> # Wrap async adapter
    >>> async_adapter = await get_adapter(provider="ollama")
    >>> sync_adapter = SyncLLMAdapter(async_adapter)
    >>>
    >>> # Use synchronously in RAG
    >>> response = sync_adapter.generate("What is TB?")
    >>> print(response)

See Also:
    - scripts/llm/base_adapter.py: Async adapter interface
    - scripts/rag/generation_node.py: Uses sync adapter
"""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Protocol, Union

logger = logging.getLogger(__name__)

__all__ = ['SyncLLMAdapter', 'MockLLMAdapter', 'create_sync_adapter']


class AsyncLLMProtocol(Protocol):
    """Protocol for async LLM adapter."""

    async def generate(self, prompt: str, **kwargs) -> Any:
        """Generate text from prompt."""
        ...

    async def generate_chat(self, messages: List[Any], **kwargs) -> Any:
        """Generate from chat messages."""
        ...


class SyncLLMAdapter:
    """Synchronous wrapper for async LLM adapters.

    This class wraps an async BaseLLMAdapter and provides synchronous
    methods for use in RAG nodes and other sync contexts.

    Attributes:
        adapter: Underlying async adapter
        timeout: Generation timeout in seconds

    Example:
        >>> sync = SyncLLMAdapter(async_adapter)
        >>> response = sync.generate("Hello")
    """

    def __init__(
        self,
        adapter: Optional[AsyncLLMProtocol] = None,
        timeout: float = 120.0
    ):
        """Initialize sync adapter wrapper.

        Args:
            adapter: Async LLM adapter to wrap
            timeout: Generation timeout in seconds
        """
        self.adapter = adapter
        self.timeout = timeout
        self._executor = ThreadPoolExecutor(max_workers=1)

    def _run_async(self, coro):
        """Run async coroutine synchronously.

        Args:
            coro: Coroutine to run

        Returns:
            Coroutine result
        """
        try:
            # Try to get existing event loop
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # Loop is running, use thread pool
                import concurrent.futures
                future = self._executor.submit(asyncio.run, coro)
                return future.result(timeout=self.timeout)
            else:
                # Loop not running, run directly
                return loop.run_until_complete(coro)
        except RuntimeError:
            # No event loop, create new one
            return asyncio.run(coro)

    def generate(
        self,
        prompt: str,
        max_tokens: int = 1024,
        temperature: float = 0.7,
        **kwargs
    ) -> str:
        """Generate text synchronously.

        Args:
            prompt: Input prompt
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional generation parameters

        Returns:
            Generated text string
        """
        if self.adapter is None:
            logger.warning("No adapter configured, returning empty response")
            return ""

        try:
            response = self._run_async(
                self.adapter.generate(
                    prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    **kwargs
                )
            )

            # Extract content from response object
            if hasattr(response, 'content'):
                return response.content
            elif isinstance(response, str):
                return response
            else:
                return str(response)

        except Exception as e:
            logger.error(f"Generation failed: {e}")
            raise

    def generate_chat(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 1024,
        temperature: float = 0.7,
        **kwargs
    ) -> str:
        """Generate from chat messages synchronously.

        Args:
            messages: List of message dicts with 'role' and 'content'
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional generation parameters

        Returns:
            Generated text string
        """
        if self.adapter is None:
            return ""

        try:
            # Convert dicts to LLMMessage if needed
            from .base_adapter import LLMMessage

            llm_messages = []
            for msg in messages:
                if isinstance(msg, dict):
                    llm_messages.append(LLMMessage(
                        role=msg.get('role', 'user'),
                        content=msg.get('content', '')
                    ))
                else:
                    llm_messages.append(msg)

            response = self._run_async(
                self.adapter.generate_chat(
                    llm_messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    **kwargs
                )
            )

            if hasattr(response, 'content'):
                return response.content
            return str(response)

        except Exception as e:
            logger.error(f"Chat generation failed: {e}")
            raise

    def count_tokens(self, text: str) -> int:
        """Count tokens in text.

        Args:
            text: Text to count tokens for

        Returns:
            Token count
        """
        if self.adapter is None:
            # Rough estimate: ~4 chars per token
            return len(text) // 4

        try:
            return self._run_async(self.adapter.count_tokens(text))
        except Exception:
            return len(text) // 4

    def __del__(self):
        """Cleanup executor on deletion."""
        if hasattr(self, '_executor'):
            self._executor.shutdown(wait=False)


class MockLLMAdapter:
    """Mock LLM adapter for testing.

    Provides deterministic responses for testing RAG workflows
    without requiring actual LLM API access.

    Attributes:
        responses: Dict mapping prompts to responses
        default_response: Default response when no match

    Example:
        >>> mock = MockLLMAdapter(default_response="Mock answer")
        >>> response = mock.generate("Any question")
        >>> print(response)
        "Mock answer"
    """

    def __init__(
        self,
        responses: Optional[Dict[str, str]] = None,
        default_response: str = "This is a mock response for testing."
    ):
        """Initialize mock adapter.

        Args:
            responses: Dict mapping prompt substrings to responses
            default_response: Default response when no match found
        """
        self.responses = responses or {}
        self.default_response = default_response
        self.call_history: List[Dict[str, Any]] = []

    def generate(
        self,
        prompt: str,
        max_tokens: int = 1024,
        temperature: float = 0.7,
        **kwargs
    ) -> str:
        """Generate mock response.

        Args:
            prompt: Input prompt
            **kwargs: Ignored

        Returns:
            Mock response string
        """
        # Record call
        self.call_history.append({
            "prompt": prompt,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "kwargs": kwargs
        })

        # Find matching response
        for key, response in self.responses.items():
            if key.lower() in prompt.lower():
                return response

        return self.default_response

    def generate_chat(
        self,
        messages: List[Dict[str, str]],
        **kwargs
    ) -> str:
        """Generate mock chat response.

        Args:
            messages: Chat messages
            **kwargs: Ignored

        Returns:
            Mock response string
        """
        # Use last user message as prompt
        prompt = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                prompt = msg.get("content", "")
                break

        return self.generate(prompt, **kwargs)

    def count_tokens(self, text: str) -> int:
        """Estimate token count.

        Args:
            text: Text to count

        Returns:
            Estimated token count
        """
        return len(text) // 4

    def get_call_history(self) -> List[Dict[str, Any]]:
        """Get history of calls made to this adapter.

        Returns:
            List of call records
        """
        return self.call_history

    def clear_history(self) -> None:
        """Clear call history."""
        self.call_history = []


async def create_sync_adapter(
    provider: Optional[str] = None,
    **kwargs
) -> SyncLLMAdapter:
    """Create a sync adapter for the specified provider.

    Args:
        provider: LLM provider name (ollama, openai, etc.)
        **kwargs: Provider-specific configuration

    Returns:
        SyncLLMAdapter wrapping the provider adapter
    """
    from . import get_adapter

    try:
        async_adapter = await get_adapter(provider=provider, **kwargs)
        return SyncLLMAdapter(async_adapter)
    except Exception as e:
        logger.warning(f"Failed to create adapter for {provider}: {e}")
        logger.info("Using mock adapter as fallback")
        return SyncLLMAdapter(None)


def get_sync_adapter_blocking(
    provider: Optional[str] = None,
    **kwargs
) -> SyncLLMAdapter:
    """Get sync adapter using blocking call.

    Convenience function for getting adapter without async context.

    Args:
        provider: LLM provider name
        **kwargs: Provider configuration

    Returns:
        SyncLLMAdapter
    """
    try:
        return asyncio.run(create_sync_adapter(provider, **kwargs))
    except Exception as e:
        logger.warning(f"Failed to create sync adapter: {e}")
        return SyncLLMAdapter(None)
