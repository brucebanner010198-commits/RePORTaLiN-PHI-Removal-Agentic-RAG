#!/usr/bin/env python3
"""Test script for LlamaCpp adapter with the Llama 3 8B model."""

import asyncio
import sys
sys.path.insert(0, '/Users/sj1136/Documents/VSCode_files/gitRepo/Work/RePORTaLiN')

from scripts.llm.llamacpp_adapter import LlamaCppAdapter
import config

async def test_generation():
    """Test model loading and generation."""
    print("Creating adapter...")
    adapter = LlamaCppAdapter(
        model_path=config.GGUF_MODEL_PATH,
        n_gpu_layers=0,  # CPU only
        n_ctx=512,
        verbose=False
    )

    print(f"Model path: {adapter.config.model_path}")
    print("Loading model and generating response...")

    response = await adapter.generate(
        'What is tuberculosis? Answer in one sentence.',
        max_tokens=50,
        temperature=0.1
    )

    print("\n" + "="*50)
    print("RESPONSE:", response.content)
    print("="*50)
    print(f"Tokens used: {response.usage}")

    # Test token counting
    token_count = await adapter.count_tokens("Hello, how are you?")
    print(f"Token count test: {token_count} tokens")

    print("\n✅ LlamaCpp adapter test PASSED!")
    return True

if __name__ == "__main__":
    asyncio.run(test_generation())
