"""Tests for config.py — configuration and path management."""

from __future__ import annotations

from pathlib import Path

import pytest

import config
from config import (
    _get_env_bool,
    _get_env_int,
    detect_study_name,
    ensure_directories,
)


class TestDetectStudyName:
    def test_finds_study_with_datasets(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        study = tmp_path / "MyStudy" / "datasets"
        study.mkdir(parents=True)
        monkeypatch.setattr(config, "RAW_DATA_DIR", tmp_path)
        result = detect_study_name()
        assert result == "MyStudy"

    def test_no_valid_study_returns_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "EmptyDir").mkdir()
        monkeypatch.setattr(config, "RAW_DATA_DIR", tmp_path)
        result = detect_study_name()
        assert result == config.DEFAULT_DATASET_NAME

    def test_missing_raw_dir_returns_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config, "RAW_DATA_DIR", tmp_path / "nonexistent")
        result = detect_study_name()
        assert result == config.DEFAULT_DATASET_NAME


class TestGetEnvInt:
    def test_valid_int(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TEST_INT_VAR", "42")
        assert _get_env_int("TEST_INT_VAR", 0) == 42

    def test_missing_returns_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("TEST_INT_VAR_MISSING", raising=False)
        assert _get_env_int("TEST_INT_VAR_MISSING", 99) == 99

    def test_invalid_int_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TEST_INT_BAD", "abc")
        with pytest.raises(ValueError):
            _get_env_int("TEST_INT_BAD", 0)


class TestGetEnvBool:
    @pytest.mark.parametrize("val", ["true", "1", "yes", "on", "True", "YES"])
    def test_truthy_values(self, monkeypatch: pytest.MonkeyPatch, val: str) -> None:
        monkeypatch.setenv("TEST_BOOL", val)
        assert _get_env_bool("TEST_BOOL", False) is True

    @pytest.mark.parametrize("val", ["false", "0", "no", "off"])
    def test_falsy_values(self, monkeypatch: pytest.MonkeyPatch, val: str) -> None:
        monkeypatch.setenv("TEST_BOOL", val)
        assert _get_env_bool("TEST_BOOL", True) is False


class TestEnsureDirectories:
    def test_creates_required_directories(self, monkeypatch_config: Path) -> None:
        ensure_directories()
        # All expected dirs should exist after call
        assert config.TRIO_DATASETS_DIR.is_dir()
        assert config.STUDY_AUDIT_DIR.is_dir()


class TestConstants:
    def test_base_dir_exists(self) -> None:
        assert config.BASE_DIR.is_dir()

    def test_study_name_is_string(self) -> None:
        assert isinstance(config.STUDY_NAME, str)
        assert len(config.STUDY_NAME) > 0
