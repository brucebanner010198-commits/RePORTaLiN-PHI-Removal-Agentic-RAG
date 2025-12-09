"""llama-cpp-python adapter for local GGUF model inference.

This module implements the BaseLLMAdapter interface for llama-cpp-python,
enabling local inference of GGUF models on CPU or GPU without internet
connectivity. Designed for air-gapped HPC environments.

Architecture:
    The LlamaCppAdapter wraps llama-cpp-python to provide:

    1. GGUF model loading with lazy initialization
    2. CPU and GPU (CUDA/Metal) support
    3. Streaming token generation
    4. Native tokenizer-based token counting
    5. Memory-efficient context management

Key Features:
    - Local inference without API calls
    - GGUF format support (4-bit, 8-bit quantization)
    - GPU acceleration with CPU fallback
    - Streaming generation support
    - Compatible with Llama 2, Llama 3, Mistral, etc.
    - Memory management for HPC constraints

Configuration:
    - model_path: Path to GGUF model file
    - n_ctx: Context window size (default: 4096)
    - n_gpu_layers: GPU layers (-1 for all, 0 for CPU only)
    - n_threads: CPU threads (default: auto)
    - verbose: Enable llama.cpp verbose output

Usage:
    >>> from scripts.llm.llamacpp_adapter import LlamaCppAdapter
    >>>
    >>> adapter = LlamaCppAdapter(
    ...     model_path="models/Meta-Llama-3-8B-Instruct.Q4_K_M.gguf",
    ...     n_gpu_layers=-1  # Use all layers on GPU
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
    - config.py: GGUF model path configuration
    - models/: Directory for GGUF model files
"""

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

from .base_adapter import (
    BaseLLMAdapter,
    LLMMessage,
    LLMProvider,
    LLMResponse
)

logger = logging.getLogger(__name__)

__all__ = ['LlamaCppAdapter', 'LlamaCppConfig']


@dataclass
class LlamaCppConfig:
    """Configuration for llama-cpp-python.

    Attributes:
        model_path: Path to GGUF model file
        n_ctx: Context window size
        n_gpu_layers: GPU layers to offload (-1 for all, 0 for CPU)
        n_threads: CPU threads (None for auto)
        n_batch: Batch size for prompt processing
        verbose: Enable verbose output
        use_mmap: Use memory mapping for model
        use_mlock: Lock model in RAM
        seed: Random seed (-1 for random)
    """
    model_path: str = ""
    n_ctx: int = 4096
    n_gpu_layers: int = 0  # CPU by default, -1 for all GPU
    n_threads: Optional[int] = None
    n_batch: int = 512
    verbose: bool = False
    use_mmap: bool = True
    use_mlock: bool = False
    seed: int = -1

    # Generation defaults
    max_tokens: int = 1024
    temperature: float = 0.7
    top_p: float = 0.95
    top_k: int = 40
    repeat_penalty: float = 1.1


class LlamaCppAdapter(BaseLLMAdapter):
    """llama-cpp-python adapter for local GGUF model inference.

    This adapter provides local LLM inference using llama-cpp-python,
    supporting both CPU and GPU acceleration. It implements lazy loading
    to defer model loading until first use.

    Attributes:
        config: LlamaCppConfig with model settings
        model_path: Path to GGUF model file

    Example:
        >>> adapter = LlamaCppAdapter(
        ...     model_path="models/llama-3-8b.gguf",
        ...     n_gpu_layers=-1
        ... )
        >>> response = await adapter.generate("Hello!")
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        api_key: Optional[str] = None,  # Not used, for interface compatibility
        model: Optional[str] = None,
        base_url: Optional[str] = None,  # Not used
        timeout: int = 300,
        max_retries: int = 1,
        config: Optional[LlamaCppConfig] = None,
        **kwargs
    ):
        """Initialize llama-cpp adapter.

        Args:
            model_path: Path to GGUF model file
            api_key: Ignored (for interface compatibility)
            model: Alternative to model_path
            base_url: Ignored (for interface compatibility)
            timeout: Generation timeout
            max_retries: Retry attempts
            config: LlamaCppConfig override
            **kwargs: Additional config options
        """
        # Build config BEFORE calling super().__init__ since _validate_config needs it
        if config:
            self.config = config
        else:
            self.config = LlamaCppConfig(
                model_path=model_path or model or "",
                **{k: v for k, v in kwargs.items() if hasattr(LlamaCppConfig, k)}
            )

        # Override model path if provided directly
        if model_path:
            self.config.model_path = model_path
        elif model:
            self.config.model_path = model

        # Lazy-loaded model
        self._llm = None
        self._model_loaded = False

        # Initialize base class (this calls _validate_config)
        super().__init__(
            api_key=api_key,
            model=model or model_path or "",
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries
        )

    @property
    def provider(self) -> LLMProvider:
        """Return provider identifier."""
        return LLMProvider.LLAMACPP  # Local GGUF model inference

    def _validate_config(self) -> None:
        """Validate adapter configuration.

        Raises:
            ValueError: If model path not configured or file doesn't exist
        """
        if not self.config.model_path:
            raise ValueError(
                "Model path not specified. Set model_path in config or constructor."
            )

        model_path = Path(self.config.model_path)
        if not model_path.exists():
            raise ValueError(f"Model file not found: {model_path}")

        if not model_path.suffix.lower() == '.gguf':
            logger.warning(f"Model file may not be GGUF format: {model_path}")

    def _load_model(self) -> None:
        """Load GGUF model (lazy initialization).

        Loads the model into memory on first use. Subsequent calls
        are no-ops if model already loaded.
        """
        if self._model_loaded:
            return

        try:
            from llama_cpp import Llama
        except ImportError:
            raise ImportError(
                "llama-cpp-python is required. Install with: "
                "pip install llama-cpp-python"
            )

        logger.info(f"Loading GGUF model: {self.config.model_path}")
        logger.info(f"GPU layers: {self.config.n_gpu_layers}, Context: {self.config.n_ctx}")

        self._llm = Llama(
            model_path=self.config.model_path,
            n_ctx=self.config.n_ctx,
            n_gpu_layers=self.config.n_gpu_layers,
            n_threads=self.config.n_threads,
            n_batch=self.config.n_batch,
            verbose=self.config.verbose,
            use_mmap=self.config.use_mmap,
            use_mlock=self.config.use_mlock,
            seed=self.config.seed
        )

        self._model_loaded = True
        logger.info("Model loaded successfully")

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
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            system_prompt: System prompt to prepend
            stop_sequences: Stop generation sequences
            **kwargs: Additional generation parameters

        Returns:
            LLMResponse with generated content
        """
        # Ensure model is loaded
        self._load_model()

        # Build full prompt with system
        full_prompt = prompt
        if system_prompt:
            full_prompt = f"{system_prompt}\n\n{prompt}"

        # Set defaults
        max_tokens = max_tokens or self.config.max_tokens
        temperature = temperature if temperature is not None else self.config.temperature

        try:
            output = self._llm(
                full_prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=kwargs.get('top_p', self.config.top_p),
                top_k=kwargs.get('top_k', self.config.top_k),
                repeat_penalty=kwargs.get('repeat_penalty', self.config.repeat_penalty),
                stop=stop_sequences,
                echo=False
            )

            # Extract response
            content = output['choices'][0]['text'].strip()
            usage = output.get('usage', {})

            return LLMResponse(
                content=content,
                model=Path(self.config.model_path).name,
                provider="llama-cpp",
                usage={
                    'prompt_tokens': usage.get('prompt_tokens', 0),
                    'completion_tokens': usage.get('completion_tokens', 0),
                    'total_tokens': usage.get('total_tokens', 0)
                },
                finish_reason=output['choices'][0].get('finish_reason', 'stop'),
                metadata={
                    'model_path': self.config.model_path
                }
            )

        except Exception as e:
            logger.error(f"Generation failed: {e}")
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

        Formats messages into a prompt and generates response.
        Uses Llama chat format if available, otherwise simple concatenation.

        Args:
            messages: List of LLMMessage objects
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            stop_sequences: Stop sequences
            **kwargs: Additional parameters

        Returns:
            LLMResponse with generated content
        """
        self._load_model()

        max_tokens = max_tokens or self.config.max_tokens
        temperature = temperature if temperature is not None else self.config.temperature

        try:
            # Try using chat completion if available
            if hasattr(self._llm, 'create_chat_completion'):
                # Format messages for llama-cpp chat
                chat_messages = [
                    {"role": msg.role, "content": msg.content}
                    for msg in messages
                ]

                output = self._llm.create_chat_completion(
                    messages=chat_messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    top_p=kwargs.get('top_p', self.config.top_p),
                    stop=stop_sequences
                )

                content = output['choices'][0]['message']['content'].strip()
                usage = output.get('usage', {})

            else:
                # Fallback: format as prompt
                prompt = self._format_chat_as_prompt(messages)
                return await self.generate(
                    prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    stop_sequences=stop_sequences,
                    **kwargs
                )

            return LLMResponse(
                content=content,
                model=Path(self.config.model_path).name,
                provider="llama-cpp",
                usage={
                    'prompt_tokens': usage.get('prompt_tokens', 0),
                    'completion_tokens': usage.get('completion_tokens', 0),
                    'total_tokens': usage.get('total_tokens', 0)
                },
                finish_reason=output['choices'][0].get('finish_reason', 'stop')
            )

        except Exception as e:
            logger.error(f"Chat generation failed: {e}")
            raise

    def _format_chat_as_prompt(self, messages: List[LLMMessage]) -> str:
        """Format chat messages as a single prompt.

        Uses Llama-style formatting with role markers.

        Args:
            messages: List of chat messages

        Returns:
            Formatted prompt string
        """
        parts = []
        for msg in messages:
            if msg.role == "system":
                parts.append(f"<<SYS>>\n{msg.content}\n<</SYS>>")
            elif msg.role == "user":
                parts.append(f"[INST] {msg.content} [/INST]")
            elif msg.role == "assistant":
                parts.append(msg.content)

        return "\n".join(parts)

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

        Yields tokens as they are generated for real-time output.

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
        self._load_model()

        full_prompt = prompt
        if system_prompt:
            full_prompt = f"{system_prompt}\n\n{prompt}"

        max_tokens = max_tokens or self.config.max_tokens
        temperature = temperature if temperature is not None else self.config.temperature

        try:
            for output in self._llm(
                full_prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=kwargs.get('top_p', self.config.top_p),
                stop=stop_sequences,
                stream=True
            ):
                token = output['choices'][0]['text']
                yield token

        except Exception as e:
            logger.error(f"Stream generation failed: {e}")
            raise

    async def count_tokens(self, text: str) -> int:
        """Count tokens in text using native tokenizer.

        Args:
            text: Text to tokenize

        Returns:
            Token count
        """
        self._load_model()

        try:
            tokens = self._llm.tokenize(text.encode('utf-8'))
            return len(tokens)
        except Exception as e:
            logger.warning(f"Token counting failed: {e}")
            # Fallback estimate
            return len(text) // 4

    async def validate_connection(self) -> bool:
        """Validate model can be loaded and used.

        Returns:
            True if model loads and generates successfully
        """
        try:
            self._load_model()

            # Quick test generation
            output = self._llm(
                "Hello",
                max_tokens=5,
                temperature=0.1
            )

            return bool(output.get('choices'))

        except Exception as e:
            logger.error(f"Validation failed: {e}")
            return False

    def unload_model(self) -> None:
        """Unload model from memory.

        Frees GPU/CPU memory by releasing the model.
        """
        if self._llm is not None:
            del self._llm
            self._llm = None
            self._model_loaded = False
            logger.info("Model unloaded")

    def get_model_info(self) -> Dict[str, Any]:
        """Get information about loaded model.

        Returns:
            Model information dictionary
        """
        return {
            "path": self.config.model_path,
            "loaded": self._model_loaded,
            "n_ctx": self.config.n_ctx,
            "n_gpu_layers": self.config.n_gpu_layers,
            "provider": "llama-cpp-python"
        }


def create_llamacpp_adapter(
    model_path: Optional[str] = None,
    use_gpu: bool = True,
    n_ctx: int = 4096,
    **kwargs
) -> LlamaCppAdapter:
    """Create a LlamaCppAdapter with common settings.

    Args:
        model_path: Path to GGUF model (uses config default if None)
        use_gpu: Enable GPU acceleration
        n_ctx: Context window size
        **kwargs: Additional config options

    Returns:
        Configured LlamaCppAdapter
    """
    # Import config for default model path
    try:
        import config as app_config
        if model_path is None:
            model_path = getattr(app_config, 'GGUF_MODEL_PATH', None)
    except ImportError:
        pass

    if model_path is None:
        # Check common locations
        common_paths = [
            "models/Meta-Llama-3-8B-Instruct.Q4_K_M.gguf",
            "models/llama-3-8b.gguf",
            "models/mistral-7b.gguf"
        ]
        for path in common_paths:
            if os.path.exists(path):
                model_path = path
                break

    n_gpu_layers = -1 if use_gpu else 0

    return LlamaCppAdapter(
        model_path=model_path,
        n_gpu_layers=n_gpu_layers,
        n_ctx=n_ctx,
        **kwargs
    )
