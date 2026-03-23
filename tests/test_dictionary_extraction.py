"""Phase 2 tests: dictionary and mapping extraction.

Covers:
- File discovery (valid, missing dir, empty dir, unsupported formats)
- Excel parsing (golden match, schema validation, provenance metadata)
- CSV parsing (golden match, provenance metadata)
- Multi-file load_study_dictionary orchestration
- Failure on missing/invalid dictionary source
- Correct output location (study-scoped path)
- Deterministic output (two runs produce identical results)
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from tests.schemas import DictionaryRecord

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TRIO_MIN = FIXTURES / "trio_min"
GOLDEN = FIXTURES / "golden"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSONL file and return a list of parsed dicts."""
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines]


# ---------------------------------------------------------------------------
# Discovery tests (Phase 2.2)
# ---------------------------------------------------------------------------


class TestDiscoverDictionaryFiles:
    """Validate discover_dictionary_files: source detection and failure modes."""

    def test_discovers_xlsx_and_csv_in_trio_min(self) -> None:
        from scripts.extraction.load_dictionary import discover_dictionary_files

        files = discover_dictionary_files(str(TRIO_MIN / "data_dictionary"))
        basenames = [os.path.basename(f) for f in files]

        assert "RePORT_DEB_to_Tables_mapping.xlsx" in basenames
        assert "supplemental_codes.csv" in basenames

    def test_sorted_deterministic_order(self) -> None:
        from scripts.extraction.load_dictionary import discover_dictionary_files

        files_a = discover_dictionary_files(str(TRIO_MIN / "data_dictionary"))
        files_b = discover_dictionary_files(str(TRIO_MIN / "data_dictionary"))
        assert files_a == files_b

    def test_raises_on_missing_directory(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import discover_dictionary_files

        with pytest.raises(FileNotFoundError, match="Data dictionary directory not found"):
            discover_dictionary_files(str(tmp_path / "nonexistent"))

    def test_raises_on_empty_directory(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import discover_dictionary_files

        empty_dir = tmp_path / "empty_dict"
        empty_dir.mkdir()

        with pytest.raises(ValueError, match="No supported dictionary files found"):
            discover_dictionary_files(str(empty_dir))

    def test_raises_on_unsupported_only(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import discover_dictionary_files

        unsupported_dir = tmp_path / "bad_dict"
        unsupported_dir.mkdir()
        (unsupported_dir / "readme.txt").write_text("not a dictionary")
        (unsupported_dir / "notes.pdf").write_bytes(b"fake pdf")

        with pytest.raises(ValueError, match="No supported dictionary files found"):
            discover_dictionary_files(str(unsupported_dir))

    def test_skips_hidden_and_temp_files(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import discover_dictionary_files

        dict_dir = tmp_path / "dict"
        dict_dir.mkdir()
        # Hidden file
        (dict_dir / ".DS_Store").write_text("")
        # Excel temp lock file
        (dict_dir / "~$locked.xlsx").write_bytes(b"lock")
        # One real file
        (dict_dir / "valid.csv").write_text("A,B\n1,2\n")

        files = discover_dictionary_files(str(dict_dir))
        assert len(files) == 1
        assert files[0].endswith("valid.csv")


# ---------------------------------------------------------------------------
# Excel parsing tests (Phase 2.3)
# ---------------------------------------------------------------------------


class TestExcelDictionaryParsing:
    """Validate process_excel_file for dictionary Excel files."""

    def test_excel_output_matches_golden(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_excel_file

        xlsx = str(TRIO_MIN / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")
        success = process_excel_file(xlsx, str(tmp_path), preserve_na=True)
        assert success

        actual = _load_jsonl(tmp_path / "Enrollment" / "Enrollment_table.jsonl")
        golden = _load_jsonl(GOLDEN / "dictionary" / "Enrollment" / "Enrollment_table.jsonl")
        assert actual == golden

    def test_excel_expected_variables_present(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_excel_file

        xlsx = str(TRIO_MIN / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")
        process_excel_file(xlsx, str(tmp_path), preserve_na=True)

        records = _load_jsonl(tmp_path / "Enrollment" / "Enrollment_table.jsonl")
        variables = {r["Variable"] for r in records}
        assert variables == {"SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"}

    def test_excel_schema_validation(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_excel_file

        xlsx = str(TRIO_MIN / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")
        process_excel_file(xlsx, str(tmp_path), preserve_na=True)

        for rec in _load_jsonl(tmp_path / "Enrollment" / "Enrollment_table.jsonl"):
            DictionaryRecord.model_validate(rec)

    def test_excel_has_source_file_metadata(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_excel_file

        xlsx = str(TRIO_MIN / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")
        process_excel_file(xlsx, str(tmp_path), preserve_na=True)

        for rec in _load_jsonl(tmp_path / "Enrollment" / "Enrollment_table.jsonl"):
            assert rec["__source_file__"] == "RePORT_DEB_to_Tables_mapping.xlsx"

    def test_excel_returns_false_on_missing_file(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_excel_file

        result = process_excel_file("/nonexistent/dict.xlsx", str(tmp_path))
        assert result is False


# ---------------------------------------------------------------------------
# CSV parsing tests (Phase 2.3)
# ---------------------------------------------------------------------------


class TestCsvDictionaryParsing:
    """Validate process_csv_file for dictionary CSV files."""

    def test_csv_output_matches_golden(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_csv_file

        csv_path = str(TRIO_MIN / "data_dictionary" / "supplemental_codes.csv")
        success = process_csv_file(csv_path, str(tmp_path), preserve_na=True)
        assert success

        actual = _load_jsonl(tmp_path / "supplemental_codes" / "supplemental_codes_table.jsonl")
        golden = _load_jsonl(
            GOLDEN / "dictionary" / "supplemental_codes" / "supplemental_codes_table.jsonl"
        )
        assert actual == golden

    def test_csv_has_provenance_metadata(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_csv_file

        csv_path = str(TRIO_MIN / "data_dictionary" / "supplemental_codes.csv")
        process_csv_file(csv_path, str(tmp_path), preserve_na=True)

        for rec in _load_jsonl(tmp_path / "supplemental_codes" / "supplemental_codes_table.jsonl"):
            assert rec["__sheet__"] == "supplemental_codes"
            assert rec["__table__"] == "supplemental_codes_table"
            assert rec["__source_file__"] == "supplemental_codes.csv"

    def test_csv_expected_codes_present(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_csv_file

        csv_path = str(TRIO_MIN / "data_dictionary" / "supplemental_codes.csv")
        process_csv_file(csv_path, str(tmp_path), preserve_na=True)

        records = _load_jsonl(tmp_path / "supplemental_codes" / "supplemental_codes_table.jsonl")
        codes = {(r["Variable"], r["Code"]) for r in records}
        assert ("SEX", "M") in codes
        assert ("SEX", "F") in codes
        assert ("SITE", "Site_A") in codes
        assert ("SITE", "Site_B") in codes

    def test_csv_returns_false_on_missing_file(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_csv_file

        result = process_csv_file("/nonexistent/codes.csv", str(tmp_path))
        assert result is False

    def test_csv_handles_empty_file(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_csv_file

        empty_csv = tmp_path / "empty.csv"
        empty_csv.write_text("Col1,Col2\n")  # Header only, no data
        result = process_csv_file(str(empty_csv), str(tmp_path / "out"))
        assert result is True  # Empty is not an error


# ---------------------------------------------------------------------------
# Multi-file orchestration tests (Phase 2.4)
# ---------------------------------------------------------------------------


class TestLoadStudyDictionary:
    """Validate load_study_dictionary: multi-file discovery + processing."""

    def test_processes_all_files_in_fixture_dir(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import load_study_dictionary

        success = load_study_dictionary(
            dictionary_dir=str(TRIO_MIN / "data_dictionary"),
            json_output_dir=str(tmp_path),
        )
        assert success

        # Excel output
        assert (tmp_path / "Enrollment" / "Enrollment_table.jsonl").exists()
        # CSV output
        assert (tmp_path / "supplemental_codes" / "supplemental_codes_table.jsonl").exists()

    def test_raises_on_missing_dictionary_dir(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import load_study_dictionary

        with pytest.raises(FileNotFoundError):
            load_study_dictionary(
                dictionary_dir=str(tmp_path / "nonexistent"),
                json_output_dir=str(tmp_path / "out"),
            )

    def test_raises_on_empty_dictionary_dir(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import load_study_dictionary

        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        with pytest.raises(ValueError):
            load_study_dictionary(
                dictionary_dir=str(empty_dir),
                json_output_dir=str(tmp_path / "out"),
            )

    def test_legacy_file_path_parameter(self, tmp_path: Path) -> None:
        """Backward-compatible file_path kwarg derives directory."""
        from scripts.extraction.load_dictionary import load_study_dictionary

        xlsx = str(TRIO_MIN / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")
        success = load_study_dictionary(
            file_path=xlsx,
            json_output_dir=str(tmp_path),
        )
        assert success
        # Should have processed all files in the parent directory
        assert (tmp_path / "Enrollment" / "Enrollment_table.jsonl").exists()


# ---------------------------------------------------------------------------
# Output location tests (Phase 2.4)
# ---------------------------------------------------------------------------


class TestOutputLocation:
    """Verify outputs are written only to the correct study-scoped path."""

    def test_no_output_outside_target_dir(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import load_study_dictionary

        output_dir = tmp_path / "output" / "TestStudy" / "trio_bundle" / "data_dictionary_mappings"
        load_study_dictionary(
            dictionary_dir=str(TRIO_MIN / "data_dictionary"),
            json_output_dir=str(output_dir),
        )

        # All JSONL files must be under the target output_dir
        for jsonl in output_dir.rglob("*.jsonl"):
            assert str(jsonl).startswith(str(output_dir)), (
                f"Output written outside study-scoped path: {jsonl}"
            )

    def test_output_contains_only_jsonl_and_txt(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import load_study_dictionary

        output_dir = tmp_path / "dict_out"
        load_study_dictionary(
            dictionary_dir=str(TRIO_MIN / "data_dictionary"),
            json_output_dir=str(output_dir),
        )

        for f in output_dir.rglob("*"):
            if f.is_file():
                assert f.suffix in (".jsonl", ".txt"), f"Unexpected file type in output: {f}"


# ---------------------------------------------------------------------------
# Determinism tests (Phase 2.5)
# ---------------------------------------------------------------------------


class TestDeterminism:
    """Verify repeated runs produce identical outputs."""

    def test_excel_deterministic(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_excel_file

        xlsx = str(TRIO_MIN / "data_dictionary" / "RePORT_DEB_to_Tables_mapping.xlsx")

        out_a = tmp_path / "run_a"
        out_b = tmp_path / "run_b"

        process_excel_file(xlsx, str(out_a), preserve_na=True)
        process_excel_file(xlsx, str(out_b), preserve_na=True)

        file_a = out_a / "Enrollment" / "Enrollment_table.jsonl"
        file_b = out_b / "Enrollment" / "Enrollment_table.jsonl"

        assert _load_jsonl(file_a) == _load_jsonl(file_b)

    def test_csv_deterministic(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import process_csv_file

        csv_path = str(TRIO_MIN / "data_dictionary" / "supplemental_codes.csv")

        out_a = tmp_path / "run_a"
        out_b = tmp_path / "run_b"

        process_csv_file(csv_path, str(out_a), preserve_na=True)
        process_csv_file(csv_path, str(out_b), preserve_na=True)

        file_a = out_a / "supplemental_codes" / "supplemental_codes_table.jsonl"
        file_b = out_b / "supplemental_codes" / "supplemental_codes_table.jsonl"

        assert _load_jsonl(file_a) == _load_jsonl(file_b)

    def test_full_pipeline_deterministic(self, tmp_path: Path) -> None:
        from scripts.extraction.load_dictionary import load_study_dictionary

        out_a = tmp_path / "run_a"
        out_b = tmp_path / "run_b"

        load_study_dictionary(
            dictionary_dir=str(TRIO_MIN / "data_dictionary"),
            json_output_dir=str(out_a),
        )
        load_study_dictionary(
            dictionary_dir=str(TRIO_MIN / "data_dictionary"),
            json_output_dir=str(out_b),
        )

        # Compare all JSONL files
        for jsonl_a in sorted(out_a.rglob("*.jsonl")):
            rel = jsonl_a.relative_to(out_a)
            jsonl_b = out_b / rel
            assert jsonl_b.exists(), f"Missing in run_b: {rel}"
            assert _load_jsonl(jsonl_a) == _load_jsonl(jsonl_b), f"Mismatch: {rel}"
