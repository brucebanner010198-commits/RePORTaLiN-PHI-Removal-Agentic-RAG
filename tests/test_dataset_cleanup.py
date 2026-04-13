"""Tests for scripts/extraction/dataset_cleanup.py — trio bundle dataset cleaning."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.extraction.dataset_cleanup import (
    CleanupReport,
    clean_trio_datasets,
)


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")


class TestRemoveJunk:
    def test_removes_paste_errors(self, monkeypatch_config: Path) -> None:
        import config

        ds = config.TRIO_DATASETS_DIR
        _write_jsonl(ds / "Paste Errors.jsonl", [{"a": 1}])
        _write_jsonl(ds / "real_data.jsonl", [{"b": 2}])

        report = clean_trio_datasets(ds)
        assert "Paste Errors.jsonl" in report.junk_removed
        assert not (ds / "Paste Errors.jsonl").exists()
        assert (ds / "real_data.jsonl").exists()

    def test_removes_test1ek(self, monkeypatch_config: Path) -> None:
        import config

        ds = config.TRIO_DATASETS_DIR
        _write_jsonl(ds / "TEST1EK.jsonl", [{"a": 1}])

        report = clean_trio_datasets(ds)
        assert "TEST1EK.jsonl" in report.junk_removed

    def test_no_junk_present(self, monkeypatch_config: Path) -> None:
        import config

        ds = config.TRIO_DATASETS_DIR
        _write_jsonl(ds / "good_data.jsonl", [{"a": 1}])

        report = clean_trio_datasets(ds)
        assert report.junk_removed == []


class TestMergeDuplicates:
    def test_merge_identical_schemas_same_rows(self, monkeypatch_config: Path) -> None:
        import config

        ds = config.TRIO_DATASETS_DIR
        records = [{"SUBJID": f"S{i}", "AGE": 25 + i} for i in range(5)]
        _write_jsonl(ds / "14_CaseControl.jsonl", records)
        _write_jsonl(ds / "14_Case_Control.jsonl", records)

        report = clean_trio_datasets(ds)
        assert len(report.duplicates_merged) == 1
        # One file removed, one remains
        remaining = list(ds.glob("14_*.jsonl"))
        assert len(remaining) == 1

    def test_keeps_larger_file(self, monkeypatch_config: Path) -> None:
        import config

        ds = config.TRIO_DATASETS_DIR
        small = [{"SUBJID": f"S{i}", "AGE": 25 + i} for i in range(3)]
        large = [{"SUBJID": f"S{i}", "AGE": 25 + i} for i in range(10)]
        _write_jsonl(ds / "2A_ICBaseline.jsonl", large)
        _write_jsonl(ds / "2A_ICBaseline_1.jsonl", small)

        report = clean_trio_datasets(ds)
        assert len(report.duplicates_merged) == 1
        assert (ds / "2A_ICBaseline.jsonl").exists()
        assert not (ds / "2A_ICBaseline_1.jsonl").exists()

    def test_different_schemas_kept(self, monkeypatch_config: Path) -> None:
        import config

        ds = config.TRIO_DATASETS_DIR
        _write_jsonl(ds / "21_DSTISO.jsonl", [{"COL_A": 1}])
        _write_jsonl(ds / "21_DSTIsolate.jsonl", [{"COL_B": 2}])

        report = clean_trio_datasets(ds)
        assert len(report.duplicates_merged) == 0
        assert len(report.duplicates_skipped) == 1

    def test_missing_pair_file_skipped(self, monkeypatch_config: Path) -> None:
        import config

        ds = config.TRIO_DATASETS_DIR
        _write_jsonl(ds / "14_CaseControl.jsonl", [{"A": 1}])
        # 14_Case_Control.jsonl does NOT exist

        report = clean_trio_datasets(ds)
        assert report.duplicates_merged == []
        assert report.duplicates_skipped == []


class TestCleanupReport:
    def test_total_actions(self) -> None:
        r = CleanupReport(
            junk_removed=["a.jsonl", "b.jsonl"],
            duplicates_merged=[{"kept": "x", "removed": "y"}],
        )
        assert r.total_actions == 3

    def test_empty_report(self) -> None:
        r = CleanupReport()
        assert r.total_actions == 0


class TestEdgeCases:
    def test_empty_directory(self, monkeypatch_config: Path) -> None:
        import config

        ds = config.TRIO_DATASETS_DIR
        # No files at all
        report = clean_trio_datasets(ds)
        assert report.total_actions == 0

    def test_nonexistent_directory(self, tmp_path: Path, monkeypatch_config: Path) -> None:
        # Point to nonexistent dir
        missing = tmp_path / "nope"
        report = clean_trio_datasets(missing)
        assert report.total_actions == 0
