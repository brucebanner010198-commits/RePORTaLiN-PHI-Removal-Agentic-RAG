"""Tests for scripts/extraction/dataset_pipeline.py — dataset extraction pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from scripts.extraction.dataset_pipeline import (
    clean_record_for_json,
    discover_dataset_files,
    is_dataframe_empty,
    verify_sensitivity_marker,
    write_sensitivity_marker,
)


class TestCleanRecordForJson:
    def test_converts_nat_to_none(self) -> None:
        record: dict[str, Any] = {"date": pd.NaT, "value": 42}
        result = clean_record_for_json(record)
        assert result["date"] is None
        assert result["value"] == 42

    def test_converts_nan_to_none(self) -> None:
        record: dict[str, Any] = {"score": float("nan"), "name": "test"}
        result = clean_record_for_json(record)
        assert result["score"] is None

    def test_converts_timestamp_to_iso(self) -> None:
        record: dict[str, Any] = {"date": pd.Timestamp("2014-07-28")}
        result = clean_record_for_json(record)
        assert isinstance(result["date"], str)
        assert "2014" in result["date"]

    def test_preserves_normal_values(self) -> None:
        record: dict[str, Any] = {"a": 1, "b": "text", "c": True}
        result = clean_record_for_json(record)
        assert result == {"a": 1, "b": "text", "c": True}

    def test_empty_record(self) -> None:
        assert clean_record_for_json({}) == {}


class TestDiscoverDatasetFiles:
    def test_finds_excel_and_csv(self, tmp_path: Path) -> None:
        (tmp_path / "data.xlsx").write_bytes(b"fake")
        (tmp_path / "info.csv").write_bytes(b"fake")
        (tmp_path / "notes.txt").write_bytes(b"ignored")
        result = discover_dataset_files(tmp_path)
        assert len(result) == 2

    def test_skips_lock_files(self, tmp_path: Path) -> None:
        (tmp_path / "~$locked.xlsx").write_bytes(b"fake")
        (tmp_path / "real.xlsx").write_bytes(b"fake")
        result = discover_dataset_files(tmp_path)
        assert len(result) == 1

    def test_empty_directory_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="No supported"):
            discover_dataset_files(tmp_path)

    def test_missing_directory_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            discover_dataset_files(tmp_path / "nonexistent")

    def test_returns_paths(self, tmp_path: Path) -> None:
        (tmp_path / "data.xlsx").write_bytes(b"fake")
        result = discover_dataset_files(tmp_path)
        assert all(isinstance(p, Path) for p in result)


class TestIsDataframeEmpty:
    def test_empty_dataframe(self) -> None:
        assert is_dataframe_empty(pd.DataFrame())

    def test_non_empty_dataframe(self) -> None:
        assert not is_dataframe_empty(pd.DataFrame({"a": [1]}))

    def test_columns_but_no_rows(self) -> None:
        df = pd.DataFrame(columns=["a", "b"])
        # is_dataframe_empty returns True only when BOTH rows AND columns are 0
        assert not is_dataframe_empty(df)


class TestSensitivityMarker:
    def test_write_and_verify(self, tmp_path: Path) -> None:
        marker = write_sensitivity_marker(tmp_path)
        assert marker.exists()
        assert verify_sensitivity_marker(tmp_path)

    def test_missing_marker_returns_false(self, tmp_path: Path) -> None:
        assert not verify_sensitivity_marker(tmp_path)
