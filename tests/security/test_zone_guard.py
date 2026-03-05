"""Tests for data-zone enforcement guards.

Verifies Phase 2 acceptance criteria:
  - Indexing refuses any data/raw/** path.
  - Query service refuses raw paths.
  - Keyvault is inaccessible during LLM operations.
  - Clean-zone requirement is enforced.
  - Study-name scoping works across all zones.
"""
from __future__ import annotations

import os
import pytest
import config
from scripts.security.zone_guard import (
    ZoneViolationError,
    assert_not_raw,
    assert_clean_zone,
    assert_not_keyvault,
    validate_paths,
)


# ── Fixtures ──────────────────────────────────────────────────────────────

@pytest.fixture
def raw_path() -> str:
    return os.path.join(config.RAW_DATA_DIR, config.STUDY_NAME, "datasets", "foo.xlsx")

@pytest.fixture
def clean_path() -> str:
    return os.path.join(config.STUDY_CLEAN_JSONL_DIR, "dataset.jsonl")

@pytest.fixture
def index_path() -> str:
    return os.path.join(config.STUDY_INDEX_DIR, "global.faiss")

@pytest.fixture
def keyvault_path() -> str:
    return os.path.join(config.STUDY_KEYVAULT_DIR, "mapping.enc")


# ── assert_not_raw ────────────────────────────────────────────────────────

class TestAssertNotRaw:
    def test_rejects_raw_file(self, raw_path: str) -> None:
        with pytest.raises(ZoneViolationError, match="raw data zone"):
            assert_not_raw(raw_path)

    def test_rejects_raw_root(self) -> None:
        with pytest.raises(ZoneViolationError, match="raw data zone"):
            assert_not_raw(config.RAW_DATA_DIR)

    def test_allows_clean_path(self, clean_path: str) -> None:
        assert_not_raw(clean_path)  # should not raise

    def test_allows_index_path(self, index_path: str) -> None:
        assert_not_raw(index_path)  # should not raise


# ── assert_clean_zone ─────────────────────────────────────────────────────

class TestAssertCleanZone:
    def test_accepts_clean_jsonl(self, clean_path: str) -> None:
        assert_clean_zone(clean_path)  # should not raise

    def test_rejects_raw(self, raw_path: str) -> None:
        with pytest.raises(ZoneViolationError, match="clean-zone"):
            assert_clean_zone(raw_path)

    def test_rejects_index(self, index_path: str) -> None:
        with pytest.raises(ZoneViolationError, match="clean-zone"):
            assert_clean_zone(index_path)


# ── assert_not_keyvault ──────────────────────────────────────────────────

class TestAssertNotKeyvault:
    def test_rejects_keyvault(self, keyvault_path: str) -> None:
        with pytest.raises(ZoneViolationError, match="Keyvault"):
            assert_not_keyvault(keyvault_path)

    def test_allows_clean(self, clean_path: str) -> None:
        assert_not_keyvault(clean_path)  # should not raise


# ── validate_paths (batch) ───────────────────────────────────────────────

class TestValidatePaths:
    def test_batch_deny_raw(self, raw_path: str, clean_path: str) -> None:
        with pytest.raises(ZoneViolationError):
            validate_paths([clean_path, raw_path])

    def test_batch_require_clean(self, clean_path: str, index_path: str) -> None:
        with pytest.raises(ZoneViolationError):
            validate_paths([clean_path, index_path], require_clean=True)

    def test_batch_all_clean_passes(self, clean_path: str) -> None:
        validate_paths([clean_path], require_clean=True)


# ── Multi-study scoping ─────────────────────────────────────────────────

class TestMultiStudyScoping:
    """Verify study_zone_path produces correct study-scoped paths."""

    def test_default_study_in_clean(self) -> None:
        assert config.STUDY_NAME in config.STUDY_CLEAN_JSONL_DIR

    def test_default_study_in_index(self) -> None:
        assert config.STUDY_NAME in config.STUDY_INDEX_DIR

    def test_default_study_in_keyvault(self) -> None:
        assert config.STUDY_NAME in config.STUDY_KEYVAULT_DIR

    def test_custom_study_scoping(self) -> None:
        path = config.study_zone_path(config.CLEAN_JSONL_DIR, "Study-B")
        assert path.endswith(os.path.join("jsonl", "Study-B"))

    def test_raw_data_dir_study_scoped(self) -> None:
        assert config.STUDY_DATA_DIR == os.path.join(
            config.RAW_DATA_DIR, config.STUDY_NAME
        )
