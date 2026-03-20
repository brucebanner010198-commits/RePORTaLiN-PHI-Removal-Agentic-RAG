"""Canonical synchronous wrapper for async LLM adapters in RePORTaLiN.

This module provides the single supported sync bridge for code paths that must
call async LLM adapters from synchronous runtime surfaces. It is primarily used
by retrieval and orchestration paths that expect plain blocking ``generate`` and
``generate_chat`` calls.

Design rules:
- The wrapped adapter remains the source of truth for generation behavior.
- Sync bridging must work both with and without an already-running event loop.
- No nested ``asyncio.run()`` calls in the same thread.
- The fallback mock adapter must stay deterministic for tests.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any, Protocol, TypeVar

from scripts.utils import logging_system as log

logger = log.get_logger(__name__)

__all__ = [
    "AsyncLLMProtocol",
    "SyncAdapterError",
    "SyncLLMAdapter",
    "MockLLMAdapter",
    "create_sync_adapter",
    "get_sync_adapter_blocking",
]

_T = TypeVar("_T")


class SyncAdapterError(RuntimeError):
    """Raised when the sync wrapper cannot safely execute an async LLM call."""


class AsyncLLMProtocol(Protocol):
    """Protocol for async LLM adapters used by the sync wrapper."""

    async def generate(self, prompt: str, **kwargs) -> Any:
        """Generate text from prompt."""
        ...

    async def generate_chat(self, messages: list[Any], **kwargs) -> Any:
        """Generate from chat messages."""
        ...

    async def count_tokens(self, text: str) -> int:
        """Count tokens in text."""
        ...


class SyncLLMAdapter:
    """Synchronous wrapper for async LLM adapters."""

    def __init__(self, adapter: AsyncLLMProtocol | None = None, timeout: float = 120.0) -> None:
        if timeout <= 0:
            raise SyncAdapterError("timeout must be > 0")
        self.adapter = adapter
        self.timeout = timeout
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reportalin-sync-llm")

    def _run_async(self, coro: Coroutine[Any, Any, _T]) -> _T:
        """Run an async coroutine from synchronous code safely."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)

        future = self._executor.submit(asyncio.run, coro)
        try:
            return future.result(timeout=self.timeout)
        except FuturesTimeoutError as exc:
            future.cancel()
            raise SyncAdapterError(
                f"Async LLM call timed out after {self.timeout} seconds"
            ) from exc

    @staticmethod
    def _extract_content(response: Any) -> str:
        """Extract string content from a provider response object."""
        if hasattr(response, "content"):
            content = response.content
            return content if isinstance(content, str) else str(content)
        if isinstance(response, str):
            return response
        return str(response)

    def generate(
        self,
        prompt: str,
        max_tokens: int = 1024,
        temperature: float = 0.7,
        **kwargs,
    ) -> str:
        """Generate text synchronously."""
        if self.adapter is None:
            logger.warning("No async adapter configured; returning empty response")
            return ""

        try:
            response = self._run_async(
                self.adapter.generate(
                    prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    **kwargs,
                )
            )
            return self._extract_content(response)
        except Exception as e:
            logger.error("Synchronous generation failed | error=%s", e)
            raise

    def generate_chat(
        self,
        messages: list[dict[str, str] | Any],
        max_tokens: int = 1024,
        temperature: float = 0.7,
        **kwargs,
    ) -> str:
        """Generate from chat messages synchronously."""
        if self.adapter is None:
            logger.warning("No async adapter configured for chat; returning empty response")
            return ""

        try:
            from .base_adapter import LLMMessage

            llm_messages: list[Any] = []
            for msg in messages:
                if isinstance(msg, dict):
                    llm_messages.append(
                        LLMMessage(
                            role=str(msg.get("role", "user")),
                            content=str(msg.get("content", "")),
                        )
                    )
                else:
                    llm_messages.append(msg)

            response = self._run_async(
                self.adapter.generate_chat(
                    llm_messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    **kwargs,
                )
            )
            return self._extract_content(response)
        except Exception as e:
            logger.error("Synchronous chat generation failed | error=%s", e)
            raise

    def count_tokens(self, text: str) -> int:
        """Count tokens in text via the wrapped adapter when available."""
        if self.adapter is None:
            return max(1, len(text) // 4)

        try:
            result = self._run_async(self.adapter.count_tokens(text))
            return int(result)
        except Exception as e:
            logger.warning("Synchronous token counting failed; using estimate | error=%s", e)
            return max(1, len(text) // 4)

    def close(self) -> None:
        """Shut down the internal executor."""
        self._executor.shutdown(wait=False, cancel_futures=True)

    def __del__(self) -> None:
        if hasattr(self, "_executor"):
            self.close()


class MockLLMAdapter:
    """Deterministic mock adapter for tests and fallback flows."""

    def __init__(
        self,
        responses: dict[str, str] | None = None,
        default_response: str = "This is a mock response for testing.",
    ) -> None:
        self.responses = responses or {}
        self.default_response = default_response
        self.call_history: list[dict[str, Any]] = []

    def generate(
        self,
        prompt: str,
        max_tokens: int = 1024,
        temperature: float = 0.7,
        **kwargs,
    ) -> str:
        self.call_history.append(
            {
                "prompt": prompt,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "kwargs": kwargs,
            }
        )
        for key, response in self.responses.items():
            if key.lower() in prompt.lower():
                return response
        return self.default_response

    def generate_chat(self, messages: list[dict[str, str]], **kwargs) -> str:
        prompt = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                prompt = msg.get("content", "")
                break
        return self.generate(prompt, **kwargs)

    def count_tokens(self, text: str) -> int:
        return max(1, len(text) // 4)

    def get_call_history(self) -> list[dict[str, Any]]:
        return self.call_history

    def clear_history(self) -> None:
        self.call_history = []


async def create_sync_adapter(provider: str | None = None, **kwargs) -> SyncLLMAdapter:
    """Create a sync adapter for the specified provider."""
    from . import get_adapter

    try:
        async_adapter = await get_adapter(provider=provider, **kwargs)
        return SyncLLMAdapter(async_adapter)
    except Exception as e:
        logger.warning("Failed to create adapter for provider=%s | error=%s", provider, e)
        logger.info("Falling back to empty sync adapter")
        return SyncLLMAdapter(None)


def get_sync_adapter_blocking(provider: str | None = None, **kwargs) -> SyncLLMAdapter:
    """Create a sync adapter from synchronous code."""
    try:
        return asyncio.run(create_sync_adapter(provider, **kwargs))
    except Exception as e:
        logger.warning(
            "Failed to create sync adapter blocking | provider=%s | error=%s", provider, e
        )
        return SyncLLMAdapter(None)
