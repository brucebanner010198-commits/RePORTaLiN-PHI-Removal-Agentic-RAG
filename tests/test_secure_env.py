"""Tests for scripts/security/secure_env.py — zone guard enforcement."""

from __future__ import annotations

from pathlib import Path

import pytest

import config
from scripts.security.secure_env import (
    ZoneViolationError,
    assert_clean_zone,
    assert_not_keyvault,
    assert_not_raw,
    assert_output_not_in_data,
    assert_output_zone,
    secure_cleanup_directory,
    secure_overwrite,
    validate_paths,
)

# ── assert_not_raw ──────────────────────────────────────────────────────────


class TestAssertNotRaw:
    def test_raw_data_dir_raises(self) -> None:
        raw = config.RAW_DATA_DIR / "some_file.csv"
        with pytest.raises(ZoneViolationError):
            assert_not_raw(raw)

    def test_output_dir_passes(self) -> None:
        assert_not_raw(config.OUTPUT_DIR / "safe.jsonl")

    def test_relative_path_outside_raw_passes(self, tmp_path: Path) -> None:
        assert_not_raw(tmp_path / "file.txt")

    def test_string_path_accepted(self) -> None:
        assert_not_raw(str(config.OUTPUT_DIR / "ok.jsonl"))


# ── assert_output_zone ─────────────────────────────────────────────────────


class TestAssertOutputZone:
    def test_output_dir_passes(self) -> None:
        assert_output_zone(config.OUTPUT_DIR / "study" / "file.jsonl")

    def test_raw_dir_raises(self) -> None:
        with pytest.raises(ZoneViolationError):
            assert_output_zone(config.RAW_DATA_DIR / "file.csv")

    def test_tmp_path_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ZoneViolationError):
            assert_output_zone(tmp_path / "file.txt")

    def test_string_path_accepted(self) -> None:
        assert_output_zone(str(config.OUTPUT_DIR / "file.jsonl"))


# ── assert_clean_zone ──────────────────────────────────────────────────────


class TestAssertCleanZone:
    def test_trio_bundle_passes(self) -> None:
        assert_clean_zone(config.TRIO_BUNDLE_DIR / "datasets" / "file.jsonl")

    def test_raw_dir_raises(self) -> None:
        with pytest.raises(ZoneViolationError):
            assert_clean_zone(config.RAW_DATA_DIR / "file.csv")


# ── assert_not_keyvault ────────────────────────────────────────────────────


class TestAssertNotKeyvault:
    def test_keyvault_dir_raises(self) -> None:
        with pytest.raises(ZoneViolationError):
            assert_not_keyvault(config.STUDY_KEYVAULT_DIR / "mapping.enc")

    def test_output_dir_passes(self) -> None:
        assert_not_keyvault(config.OUTPUT_DIR / "safe.jsonl")


# ── assert_output_not_in_data ──────────────────────────────────────────────


class TestAssertOutputNotInData:
    def test_data_dir_raises(self) -> None:
        with pytest.raises(ZoneViolationError):
            assert_output_not_in_data(config.DATA_DIR / "output_here.jsonl")

    def test_output_dir_passes(self) -> None:
        assert_output_not_in_data(config.OUTPUT_DIR / "file.jsonl")


# ── validate_paths ─────────────────────────────────────────────────────────


class TestValidatePaths:
    def test_deny_raw_blocks_raw_path(self) -> None:
        with pytest.raises(ZoneViolationError):
            validate_paths([config.RAW_DATA_DIR / "x.csv"], deny_raw=True)

    def test_deny_raw_false_still_enforces_output_zone(self) -> None:
        # validate_paths always calls assert_output_zone, so raw/ paths fail
        # regardless of deny_raw setting
        with pytest.raises(ZoneViolationError):
            validate_paths([config.RAW_DATA_DIR / "x.csv"], deny_raw=False)

    def test_deny_keyvault_blocks(self) -> None:
        with pytest.raises(ZoneViolationError):
            validate_paths([config.STUDY_KEYVAULT_DIR / "x.enc"], deny_keyvault=True)

    def test_multiple_paths_checked(self) -> None:
        with pytest.raises(ZoneViolationError):
            validate_paths(
                [config.OUTPUT_DIR / "ok.jsonl", config.RAW_DATA_DIR / "bad.csv"],
                deny_raw=True,
            )


# ── secure_overwrite ───────────────────────────────────────────────────────


class TestSecureOverwrite:
    def test_overwrites_existing_file(self, tmp_path: Path) -> None:
        f = tmp_path / "secret.txt"
        f.write_text("sensitive data")
        secure_overwrite(f, passes=1)
        # After overwrite, file still exists but contents are zeroed
        assert f.exists()
        assert f.stat().st_size == 0

    def test_missing_file_raises(self, tmp_path: Path) -> None:
        f = tmp_path / "nonexistent.txt"
        with pytest.raises(FileNotFoundError):
            secure_overwrite(f, passes=1)


# ── secure_cleanup_directory ───────────────────────────────────────────────


class TestSecureCleanupDirectory:
    def test_cleans_temp_files(self, tmp_path: Path) -> None:
        d = tmp_path / "cleanup_target"
        d.mkdir()
        (d / "a.txt").write_text("data")
        (d / "b.txt").write_text("data")
        count = secure_cleanup_directory(d)
        assert count >= 2

    def test_missing_directory_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            secure_cleanup_directory(tmp_path / "nonexistent")
