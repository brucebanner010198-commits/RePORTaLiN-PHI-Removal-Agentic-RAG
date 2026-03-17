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
    assert_clean_zone,
    assert_not_keyvault,
    assert_not_raw,
    assert_output_not_in_data,
    assert_output_zone,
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


# ── Study-scoped path validation ─────────────────────────────────────────


class TestStudyScopedPaths:
    """Verify study-scoped paths contain the study name."""

    def test_default_study_in_clean(self) -> None:
        assert config.STUDY_NAME in config.STUDY_CLEAN_JSONL_DIR

    def test_default_study_in_index(self) -> None:
        assert config.STUDY_NAME in config.STUDY_INDEX_DIR

    def test_default_study_in_keyvault(self) -> None:
        assert config.STUDY_NAME in config.STUDY_KEYVAULT_DIR

    def test_raw_data_dir_study_scoped(self) -> None:
        assert os.path.join(config.RAW_DATA_DIR, config.STUDY_NAME) == config.STUDY_DATA_DIR


# ── assert_output_not_in_data ────────────────────────────────────────────


class TestAssertOutputNotInData:
    """Prevent processed artifacts from being written under data/."""

    def test_rejects_data_clean(self) -> None:
        fake_path = os.path.join(config.DATA_DIR, "clean", "file.jsonl")
        with pytest.raises(ZoneViolationError, match="data/"):
            assert_output_not_in_data(fake_path)

    def test_rejects_data_index(self) -> None:
        fake_path = os.path.join(config.DATA_DIR, "index", "study", "faiss.bin")
        with pytest.raises(ZoneViolationError, match="data/"):
            assert_output_not_in_data(fake_path)

    def test_rejects_data_root(self) -> None:
        with pytest.raises(ZoneViolationError, match="data/"):
            assert_output_not_in_data(config.DATA_DIR)

    def test_allows_output_dir(self) -> None:
        output_path = os.path.join(config.OUTPUT_DIR, "clean", "jsonl", "file.jsonl")
        assert_output_not_in_data(output_path)  # should not raise

    def test_allows_tmp_dir(self) -> None:
        tmp_path = os.path.join(config.TMP_DIR, "scratch.tmp")
        assert_output_not_in_data(tmp_path)  # should not raise

    def test_validate_paths_with_deny_data_output(self) -> None:
        bad = os.path.join(config.DATA_DIR, "session_tmp", "foo")
        with pytest.raises(ZoneViolationError):
            validate_paths([bad], deny_data_output=True)


# ── assert_output_zone ───────────────────────────────────────────────────


class TestAssertOutputZone:
    """Validate that assert_output_zone accepts output/ paths and rejects others."""

    def test_accepts_clean_path(self, clean_path: str) -> None:
        assert_output_zone(clean_path)  # should not raise

    def test_accepts_dictionary_mapping_dir(self) -> None:
        dict_path = os.path.join(config.DICTIONARY_JSON_OUTPUT_DIR, "tblLAB", "tblLAB_table.jsonl")
        assert_output_zone(dict_path)  # should not raise

    def test_accepts_pdf_extractions_dir(self) -> None:
        pdf_path = os.path.join(config.PDF_EXTRACTIONS_DIR, "form.jsonl")
        assert_output_zone(pdf_path)  # should not raise

    def test_accepts_chunks_dir(self) -> None:
        chunk_path = os.path.join(config.STUDY_CHUNKS_DIR, "chunks.jsonl")
        assert_output_zone(chunk_path)  # should not raise

    def test_rejects_raw_path(self, raw_path: str) -> None:
        with pytest.raises(ZoneViolationError):
            assert_output_zone(raw_path)

    def test_rejects_keyvault_path(self, keyvault_path: str) -> None:
        with pytest.raises(ZoneViolationError, match="keyvault"):
            assert_output_zone(keyvault_path)

    def test_rejects_data_dir(self) -> None:
        data_path = os.path.join(config.DATA_DIR, "something.jsonl")
        with pytest.raises(ZoneViolationError, match="output/"):
            assert_output_zone(data_path)
