"""LLM-client tests for the active RePORTaLiN provider loader.

These tests verify:
- YAML and environment-driven provider/config resolution
- API-key masking behavior
- callable construction for supported providers
- OpenAI-compatible builder behavior for openai/vllm/ollama/custom
- builder registry completeness for the live runtime contract

Why this shape is correct:
- All tests use mocks only; no real network calls or API keys are required.
- ``unittest.mock.patch`` must target the namespace where the object is looked up.
- The tests should match the live provider model, including the current
  OpenAI-compatible treatment of ``ollama``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from scripts.llm.llm_client import (
    _BUILDERS,
    _BUNDLED_GGUF,
    _mask_key,
    get_llm_callable,
    load_llm_config,
)


@pytest.fixture()
def tmp_config(tmp_path: Path) -> Path:
    """Write a minimal config.yaml and return its path."""
    cfg = {
        "llm": {
            "provider": "openai",
            "openai": {"model": "gpt-4o", "max_tokens": 512, "temperature": 0.3},
            "anthropic": {"model": "claude-3-5-sonnet-20241022", "max_tokens": 1024},
            "google": {"model": "gemini-1.5-pro", "max_tokens": 1024},
            "vllm": {
                "base_url": "http://gpu-node:8000/v1",
                "model": "meta-llama/Llama-3-8B-Instruct",
                "max_tokens": 2048,
            },
            "ollama": {"base_url": "http://localhost:11434/v1", "model": "llama3:8b"},
            "custom": {"base_url": "http://my-server:9000/v1", "model": "my-model"},
            "llamacpp": {
                "model_path": "models/qwen2-0_5b-instruct-q4_k_m.gguf",
                "n_ctx": 4096,
                "max_tokens": 512,
                "temperature": 0.2,
            },
        }
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


class TestLoadConfig:
    def test_reads_provider_from_yaml(self, tmp_config: Path) -> None:
        cfg = load_llm_config(tmp_config)
        assert cfg["provider"] == "openai"

    def test_env_overrides_yaml_provider(self, tmp_config: Path) -> None:
        with patch.dict(os.environ, {"LLM_PROVIDER": "anthropic"}):
            cfg = load_llm_config(tmp_config)
        assert cfg["provider"] == "anthropic"

    def test_env_overrides_model(self, tmp_config: Path) -> None:
        with patch.dict(os.environ, {"OPENAI_MODEL": "gpt-3.5-turbo"}):
            cfg = load_llm_config(tmp_config)
        assert cfg["model"] == "gpt-3.5-turbo"

    def test_env_overrides_base_url(self, tmp_config: Path) -> None:
        with patch.dict(os.environ, {"OPENAI_BASE_URL": "http://proxy:8080/v1"}):
            cfg = load_llm_config(tmp_config)
        assert cfg["base_url"] == "http://proxy:8080/v1"

    def test_api_key_from_env(self, tmp_config: Path) -> None:
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-secret"}):
            cfg = load_llm_config(tmp_config)
        assert cfg["api_key"] == "sk-test-secret"

    def test_missing_config_file_uses_defaults(self, tmp_path: Path) -> None:
        cfg = load_llm_config(tmp_path / "nonexistent.yaml")
        expected = "llamacpp" if _BUNDLED_GGUF.is_file() else "openai"
        assert cfg["provider"] == expected

    def test_vllm_provider_merges_sub_section(self, tmp_config: Path) -> None:
        with patch.dict(os.environ, {"LLM_PROVIDER": "vllm"}):
            cfg = load_llm_config(tmp_config)
        assert cfg["provider"] == "vllm"
        assert cfg["model"] == "meta-llama/Llama-3-8B-Instruct"
        assert cfg["base_url"] == "http://gpu-node:8000/v1"

    def test_ollama_provider_merges_sub_section(self, tmp_config: Path) -> None:
        with patch.dict(os.environ, {"LLM_PROVIDER": "ollama"}):
            cfg = load_llm_config(tmp_config)
        assert cfg["provider"] == "ollama"
        assert cfg["model"] == "llama3:8b"
        assert cfg["base_url"] == "http://localhost:11434/v1"

    def test_llamacpp_reads_model_path(self, tmp_config: Path) -> None:
        with patch.dict(os.environ, {"LLM_PROVIDER": "llamacpp"}):
            cfg = load_llm_config(tmp_config)
        assert cfg["provider"] == "llamacpp"
        assert cfg["model_path"] == "models/qwen2-0_5b-instruct-q4_k_m.gguf"


class TestMaskKey:
    def test_masks_long_key(self) -> None:
        assert _mask_key("sk-1234567890abcdef") == "sk-1...****"

    def test_masks_short_key(self) -> None:
        assert _mask_key("abc") == "****"

    def test_masks_empty(self) -> None:
        assert _mask_key("") == "****"


class TestGetLLMCallable:
    def test_openai_returns_callable(self, tmp_config: Path) -> None:
        with patch("scripts.llm.llm_client.OpenAI") as mock_cls:
            mock_cls.return_value = MagicMock()
            with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}):
                fn = get_llm_callable(config_path=tmp_config)
        assert callable(fn)

    def test_vllm_returns_callable(self, tmp_config: Path) -> None:
        with patch("scripts.llm.llm_client.OpenAI") as mock_cls:
            mock_cls.return_value = MagicMock()
            fn = get_llm_callable(config_path=tmp_config, provider_override="vllm")
        assert callable(fn)

    def test_ollama_returns_callable(self, tmp_config: Path) -> None:
        with patch("scripts.llm.llm_client.OpenAI") as mock_cls:
            mock_cls.return_value = MagicMock()
            fn = get_llm_callable(config_path=tmp_config, provider_override="ollama")
        assert callable(fn)

    def test_custom_returns_callable(self, tmp_config: Path) -> None:
        with patch("scripts.llm.llm_client.OpenAI") as mock_cls:
            mock_cls.return_value = MagicMock()
            with patch.dict(os.environ, {"CUSTOM_LLM_API_KEY": "custom-key"}):
                fn = get_llm_callable(config_path=tmp_config, provider_override="custom")
        assert callable(fn)

    def test_unknown_provider_raises(self, tmp_config: Path) -> None:
        with pytest.raises(ValueError, match="Unknown LLM provider"):
            get_llm_callable(config_path=tmp_config, provider_override="bogus")

    def test_provider_override_takes_precedence(self, tmp_config: Path) -> None:
        with (
            patch("scripts.llm.llm_client.OpenAI"),
            patch.dict(os.environ, {"LLM_PROVIDER": "anthropic", "OPENAI_API_KEY": "sk-test"}),
        ):
            fn = get_llm_callable(config_path=tmp_config, provider_override="openai")
        assert callable(fn)


class TestOpenAICompatibleCallable:
    def test_calls_chat_completions(self, tmp_config: Path) -> None:
        mock_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.choices = [MagicMock()]
        mock_resp.choices[0].message.content = "test answer"
        mock_client.chat.completions.create.return_value = mock_resp

        with (
            patch("scripts.llm.llm_client.OpenAI", return_value=mock_client),
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
        ):
            fn = get_llm_callable(config_path=tmp_config)

        result = fn("You are a bot.", "What is TB?")
        assert result == "test answer"
        mock_client.chat.completions.create.assert_called_once()
        call_kw = mock_client.chat.completions.create.call_args
        messages = call_kw.kwargs.get("messages") or call_kw[1].get("messages")
        assert messages[0]["role"] == "system"
        assert messages[1]["role"] == "user"

    def test_vllm_uses_custom_base_url(self, tmp_config: Path) -> None:
        captured_kw: dict[str, object] = {}

        def capture_init(**kw: object) -> MagicMock:
            captured_kw.update(kw)
            return MagicMock()

        with patch("scripts.llm.llm_client.OpenAI", side_effect=capture_init):
            get_llm_callable(config_path=tmp_config, provider_override="vllm")

        assert captured_kw.get("base_url") == "http://gpu-node:8000/v1"

    def test_ollama_uses_custom_base_url(self, tmp_config: Path) -> None:
        captured_kw: dict[str, object] = {}

        def capture_init(**kw: object) -> MagicMock:
            captured_kw.update(kw)
            return MagicMock()

        with patch("scripts.llm.llm_client.OpenAI", side_effect=capture_init):
            get_llm_callable(config_path=tmp_config, provider_override="ollama")

        assert captured_kw.get("base_url") == "http://localhost:11434/v1"


class TestAnthropicCallable:
    def test_missing_key_raises(self, tmp_config: Path) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ANTHROPIC_API_KEY", None)
            with pytest.raises(ValueError, match="ANTHROPIC_API_KEY required"):
                get_llm_callable(config_path=tmp_config, provider_override="anthropic")

    def test_with_key_returns_callable(self, tmp_config: Path) -> None:
        mock_anthropic = MagicMock()
        mock_anthropic.Anthropic.return_value = MagicMock()
        with (
            patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}),
            patch.dict(sys.modules, {"anthropic": mock_anthropic}),
        ):
            fn = get_llm_callable(config_path=tmp_config, provider_override="anthropic")
        assert callable(fn)


class TestGoogleCallable:
    def test_missing_key_raises(self, tmp_config: Path) -> None:
        os.environ.pop("GOOGLE_API_KEY", None)
        with pytest.raises(ValueError, match="GOOGLE_API_KEY required"):
            get_llm_callable(config_path=tmp_config, provider_override="google")


class TestBuilderRegistry:
    def test_all_documented_providers_have_builders(self) -> None:
        expected = {"openai", "vllm", "ollama", "custom", "anthropic", "google", "llamacpp"}
        assert expected == set(_BUILDERS.keys())

    def test_openai_compatible_share_same_builder(self) -> None:
        assert _BUILDERS["openai"] is _BUILDERS["vllm"]
        assert _BUILDERS["openai"] is _BUILDERS["ollama"]
        assert _BUILDERS["openai"] is _BUILDERS["custom"]

    def test_anthropic_has_own_builder(self) -> None:
        assert _BUILDERS["anthropic"] is not _BUILDERS["openai"]

    def test_google_has_own_builder(self) -> None:
        assert _BUILDERS["google"] is not _BUILDERS["openai"]

    def test_llamacpp_has_own_builder(self) -> None:
        assert _BUILDERS["llamacpp"] is not _BUILDERS["openai"]
