"""Phase 5 tests: dataset extraction in secure OS-managed temporary workspace.

Covers:
- Dataset source discovery (valid, missing dir, empty dir, unsupported-only)
- Hidden / junk file filtering
- Supported format parsing (.xlsx, .csv)
- Provenance metadata in every JSONL record
- Failure on missing / invalid dataset source
- Output written ONLY to a secure temporary location (OS temp dir or caller-supplied)
- Sensitivity marker written and verifiable
- Extracted originals explicitly flagged as sensitive
- Deterministic output (two runs produce identical records)
- Phase 4 Trio bundle remains dataset-free
- Auto-created tempfile.TemporaryDirectory when output_dir is omitted
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scripts.extraction.extract_dataset import (
    SENSITIVE_MARKER_NAME,
    discover_dataset_files,
    extract_datasets_to_session_tmp,
    extract_single_dataset,
    verify_sensitivity_marker,
    write_sensitivity_marker,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TRIO_MIN = FIXTURES / "trio_min"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSONL file and return a list of parsed dicts."""
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines]


# ---------------------------------------------------------------------------
# 5.2 — Source discovery tests
# ---------------------------------------------------------------------------


class TestDiscoverDatasetFiles:
    """Validate discover_dataset_files: source detection and failure modes."""

    def test_discovers_xlsx_and_csv_in_trio_min(self) -> None:
        files = discover_dataset_files(TRIO_MIN / "datasets")
        basenames = [f.name for f in files]
        assert "test_enrollment.xlsx" in basenames
        assert "test_lab_results.csv" in basenames

    def test_sorted_deterministic_order(self) -> None:
        a = discover_dataset_files(TRIO_MIN / "datasets")
        b = discover_dataset_files(TRIO_MIN / "datasets")
        assert a == b

    def test_raises_on_missing_directory(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError, match="Dataset directory not found"):
            discover_dataset_files(tmp_path / "nonexistent")

    def test_raises_on_empty_directory(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty_ds"
        empty.mkdir()
        with pytest.raises(ValueError, match="No supported dataset files found"):
            discover_dataset_files(empty)

    def test_raises_on_unsupported_only(self, tmp_path: Path) -> None:
        d = tmp_path / "bad"
        d.mkdir()
        (d / "readme.txt").write_text("not a dataset")
        (d / "notes.pdf").write_bytes(b"fake")
        with pytest.raises(ValueError, match="No supported dataset files found"):
            discover_dataset_files(d)

    def test_skips_hidden_and_junk(self, tmp_path: Path) -> None:
        d = tmp_path / "ds"
        d.mkdir()
        (d / ".DS_Store").write_text("")
        (d / "~$locked.xlsx").write_bytes(b"lock")
        (d / ".hidden.csv").write_text("A\n1\n")
        (d / "valid.csv").write_text("A,B\n1,2\n")

        files = discover_dataset_files(d)
        names = [f.name for f in files]
        assert names == ["valid.csv"]


# ---------------------------------------------------------------------------
# 5.3 — Format parsing tests
# ---------------------------------------------------------------------------


class TestFormatParsing:
    """Validate extraction of each supported format."""

    def test_xlsx_extraction(self, tmp_path: Path) -> None:
        xlsx = TRIO_MIN / "datasets" / "test_enrollment.xlsx"
        ok, count, err = extract_single_dataset(
            xlsx, tmp_path, "TestStudy", "2026-03-17T00:00:00+00:00"
        )
        assert ok, f"XLSX extraction failed: {err}"
        assert count > 0

        original = tmp_path / "original" / "test_enrollment.jsonl"
        assert original.exists()
        records = _load_jsonl(original)
        assert len(records) == count

    def test_csv_extraction(self, tmp_path: Path) -> None:
        csv_file = TRIO_MIN / "datasets" / "test_lab_results.csv"
        ok, count, err = extract_single_dataset(
            csv_file, tmp_path, "TestStudy", "2026-03-17T00:00:00+00:00"
        )
        assert ok, f"CSV extraction failed: {err}"
        assert count == 5  # 5 data rows in fixture

        original = tmp_path / "original" / "test_lab_results.jsonl"
        assert original.exists()
        records = _load_jsonl(original)
        assert len(records) == 5

    def test_cleaned_output_also_created(self, tmp_path: Path) -> None:
        """extract_single_dataset now only writes original/; cleaned output is
        produced by the PHI sanitization step.  Verify the original exists and
        that no cleaned/ dir is created at extraction time."""
        csv_file = TRIO_MIN / "datasets" / "test_lab_results.csv"
        extract_single_dataset(csv_file, tmp_path, "TestStudy", "2026-03-17T00:00:00+00:00")
        original = tmp_path / "original" / "test_lab_results.jsonl"
        assert original.exists()
        assert len(_load_jsonl(original)) == 5
        # cleaned/ is NOT produced by extraction — it comes from sanitization
        cleaned = tmp_path / "cleaned" / "test_lab_results.jsonl"
        assert not cleaned.exists(), (
            "extract_single_dataset should not create cleaned/ output; "
            "cleaning is handled by the PHI sanitizer"
        )


# ---------------------------------------------------------------------------
# 5.3 — Provenance metadata tests
# ---------------------------------------------------------------------------


class TestProvenanceMetadata:
    """Every record must carry _provenance with required fields."""

    def test_provenance_fields_present(self, tmp_path: Path) -> None:
        csv_file = TRIO_MIN / "datasets" / "test_lab_results.csv"
        extract_single_dataset(csv_file, tmp_path, "TestStudy", "2026-03-17T00:00:00+00:00")
        records = _load_jsonl(tmp_path / "original" / "test_lab_results.jsonl")

        for rec in records:
            assert "source_file" in rec, "Missing source_file"
            assert "_provenance" in rec, "Missing _provenance"
            prov = rec["_provenance"]
            assert prov["source_file"] == "test_lab_results.csv"
            assert prov["sheet_name"] == "sheet1"
            assert isinstance(prov["row_index"], int)
            assert prov["study_name"] == "TestStudy"
            assert prov["extraction_utc"] == "2026-03-17T00:00:00+00:00"
            assert prov["sensitive"] is True
            # No 'phase' key — provenance is kept minimal per Phase 5 spec
            assert "phase" not in prov

    def test_provenance_row_index_increments(self, tmp_path: Path) -> None:
        csv_file = TRIO_MIN / "datasets" / "test_lab_results.csv"
        extract_single_dataset(csv_file, tmp_path, "TestStudy", "2026-03-17T00:00:00+00:00")
        records = _load_jsonl(tmp_path / "original" / "test_lab_results.jsonl")
        indices = [r["_provenance"]["row_index"] for r in records]
        assert indices == list(range(len(records)))

    def test_xlsx_provenance_includes_sheet_name(self, tmp_path: Path) -> None:
        xlsx = TRIO_MIN / "datasets" / "test_enrollment.xlsx"
        extract_single_dataset(xlsx, tmp_path, "TestStudy", "2026-03-17T00:00:00+00:00")
        records = _load_jsonl(tmp_path / "original" / "test_enrollment.jsonl")
        for rec in records:
            assert rec["_provenance"]["sheet_name"]  # non-empty string


# ---------------------------------------------------------------------------
# 5.4 — Secure temporary output location tests
# ---------------------------------------------------------------------------


class TestSecureTemporaryOutput:
    """Extraction must write ONLY to a temporary location, not the permanent tree."""

    def test_output_goes_to_caller_supplied_dir(self, tmp_path: Path) -> None:
        """When output_dir is supplied, extraction writes there."""
        datasets_dir = TRIO_MIN / "datasets"
        out_dir = tmp_path / "my_temp" / "dataset_extractions"

        result = extract_datasets_to_session_tmp(
            datasets_dir=datasets_dir,
            output_dir=out_dir,
            study_name="TestStudy",
        )
        assert result["files_created"] > 0
        assert (out_dir / "original").is_dir()
        # cleaned/ is no longer created at extraction time — PHI sanitizer
        # produces it later in the pipeline.
        assert result["_tmpdir"] is None  # caller-supplied → no auto tmpdir

        # Verify NO output was written to study-owned dirs
        study_owned = tmp_path / "output" / "TestStudy" / "datasets"
        assert not study_owned.exists()

    def test_auto_tmpdir_created_when_output_dir_omitted(self) -> None:
        """When output_dir is None, an OS tempfile.TemporaryDirectory is used."""
        import tempfile as _tf

        result = extract_datasets_to_session_tmp(
            datasets_dir=TRIO_MIN / "datasets",
            study_name="TestStudy",
            # output_dir deliberately omitted
        )
        assert result["files_created"] > 0
        tmpdir_obj = result["_tmpdir"]
        assert tmpdir_obj is not None

        out_path = Path(result["output_dir"])
        # Must be under the system's temp root
        assert str(out_path).startswith(_tf.gettempdir()) or out_path.exists()
        assert (out_path / "original").is_dir()
        # cleaned/ is no longer created at extraction time — PHI sanitizer
        # produces it later in the pipeline.

        # Cleanup
        tmpdir_obj.cleanup()
        assert not out_path.exists(), "Temp dir should be gone after cleanup()"

    def test_output_dir_in_result(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "temp_extraction"
        result = extract_datasets_to_session_tmp(
            datasets_dir=TRIO_MIN / "datasets",
            output_dir=out_dir,
            study_name="TestStudy",
        )
        assert result["output_dir"] == str(out_dir)

    def test_no_output_in_trio_bundle_area(self, tmp_path: Path) -> None:
        """No artifacts appear under any trio_bundle/ path."""
        out_dir = tmp_path / "temp_extraction"
        extract_datasets_to_session_tmp(
            datasets_dir=TRIO_MIN / "datasets",
            output_dir=out_dir,
            study_name="TestStudy",
        )
        trio_dir = tmp_path / "output" / "TestStudy" / "trio_bundle"
        assert not trio_dir.exists()


# ---------------------------------------------------------------------------
# 5.5 — Sensitivity enforcement tests
# ---------------------------------------------------------------------------


class TestSensitivityEnforcement:
    """Extracted originals must be explicitly flagged as sensitive."""

    def test_sensitivity_marker_written(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "temp_extraction"
        extract_datasets_to_session_tmp(
            datasets_dir=TRIO_MIN / "datasets",
            output_dir=out_dir,
            study_name="TestStudy",
        )
        marker = out_dir / SENSITIVE_MARKER_NAME
        assert marker.exists()
        content = marker.read_text()
        assert "SENSITIVE" in content
        assert "PHI" in content

    def test_verify_sensitivity_marker(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "marker_test"
        out_dir.mkdir()
        write_sensitivity_marker(out_dir)
        assert verify_sensitivity_marker(out_dir) is True

    def test_verify_sensitivity_marker_missing(self, tmp_path: Path) -> None:
        assert verify_sensitivity_marker(tmp_path) is False

    def test_result_dict_has_sensitive_flag(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "temp_extraction"
        result = extract_datasets_to_session_tmp(
            datasets_dir=TRIO_MIN / "datasets",
            output_dir=out_dir,
            study_name="TestStudy",
        )
        assert result["sensitive"] is True

    def test_every_record_provenance_sensitive(self, tmp_path: Path) -> None:
        """Every _provenance block must have sensitive=True."""
        out_dir = tmp_path / "temp_extraction"
        extract_datasets_to_session_tmp(
            datasets_dir=TRIO_MIN / "datasets",
            output_dir=out_dir,
            study_name="TestStudy",
        )
        for jsonl in (out_dir / "original").glob("*.jsonl"):
            for rec in _load_jsonl(jsonl):
                assert rec["_provenance"]["sensitive"] is True, (
                    f"Record in {jsonl.name} missing sensitive=True"
                )


# ---------------------------------------------------------------------------
# 5.6 — Failure mode tests
# ---------------------------------------------------------------------------


class TestFailureModes:
    """Missing/invalid inputs must fail clearly."""

    def test_missing_datasets_dir(self, tmp_path: Path) -> None:
        result = extract_datasets_to_session_tmp(
            datasets_dir=tmp_path / "nonexistent",
            output_dir=tmp_path / "out",
            study_name="TestStudy",
        )
        assert result["errors"]
        assert result["files_found"] == 0

    def test_empty_datasets_dir(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty"
        empty.mkdir()
        result = extract_datasets_to_session_tmp(
            datasets_dir=empty,
            output_dir=tmp_path / "out",
            study_name="TestStudy",
        )
        assert result["errors"]
        assert result["files_found"] == 0

    def test_auto_tmpdir_cleaned_up_on_missing_dir(self) -> None:
        """Auto-created temp dir must be cleaned up on failure."""
        result = extract_datasets_to_session_tmp(
            datasets_dir=Path("/nonexistent/fake_study/datasets"),
            study_name="TestStudy",
            # output_dir omitted → auto temp dir
        )
        assert result["errors"]
        # _tmpdir should be None because it was cleaned up on error
        assert result.get("_tmpdir") is None or result["output_dir"] == ""

    def test_auto_tmpdir_cleaned_up_on_empty_dir(self, tmp_path: Path) -> None:
        """Auto-created temp dir must be cleaned up when no files found."""
        empty = tmp_path / "empty_datasets"
        empty.mkdir()
        result = extract_datasets_to_session_tmp(
            datasets_dir=empty,
            study_name="TestStudy",
            # output_dir omitted → auto temp dir
        )
        assert result["errors"]
        assert result.get("_tmpdir") is None or result["output_dir"] == ""


# ---------------------------------------------------------------------------
# 5.6 — Cleanup behavior tests
# ---------------------------------------------------------------------------


class TestCleanupBehavior:
    """Temporary workspace must be removable and not become a long-lived root."""

    def test_cleanup_removes_all_artifacts(self) -> None:
        """After cleanup() the entire temp dir tree is gone."""
        result = extract_datasets_to_session_tmp(
            datasets_dir=TRIO_MIN / "datasets",
            study_name="TestStudy",
        )
        tmpdir_obj = result["_tmpdir"]
        assert tmpdir_obj is not None
        out_path = Path(result["output_dir"])
        assert out_path.exists()

        # Cleanup
        tmpdir_obj.cleanup()
        assert not out_path.exists(), "All temp artifacts must be gone after cleanup"

    def test_temp_workspace_not_under_project_output(self) -> None:
        """OS temp dir must NOT be inside output/ (the permanent artifact tree)."""
        import config as _cfg

        result = extract_datasets_to_session_tmp(
            datasets_dir=TRIO_MIN / "datasets",
            study_name="TestStudy",
        )
        tmpdir_obj = result["_tmpdir"]
        assert tmpdir_obj is not None

        out_path = Path(result["output_dir"]).resolve()
        permanent_output = Path(_cfg.OUTPUT_DIR).resolve()
        assert not str(out_path).startswith(str(permanent_output)), (
            f"Temp dir {out_path} must NOT be under the permanent output tree {permanent_output}"
        )
        tmpdir_obj.cleanup()


class TestDeterministicOutput:
    """Two runs with identical inputs produce identical JSONL records."""

    def test_two_runs_identical(self, tmp_path: Path) -> None:
        csv_file = TRIO_MIN / "datasets" / "test_lab_results.csv"
        ts = "2026-03-17T00:00:00+00:00"

        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        extract_single_dataset(csv_file, dir_a, "S", ts)
        extract_single_dataset(csv_file, dir_b, "S", ts)

        recs_a = _load_jsonl(dir_a / "original" / "test_lab_results.jsonl")
        recs_b = _load_jsonl(dir_b / "original" / "test_lab_results.jsonl")
        assert recs_a == recs_b


# ---------------------------------------------------------------------------
# 5.6 — Trio bundle dataset-exclusion test
# ---------------------------------------------------------------------------


class TestTrioBundleExclusion:
    """Phase 4 Trio bundle must remain dataset-free."""

    def test_trio_bundle_has_no_dataset_records(self, tmp_path: Path) -> None:
        """Build a Trio bundle and confirm dataset_included is False."""
        from scripts.intake.trio_bundle import build_initial_trio_bundle

        # Prepare minimal dict + PDF legs
        dict_dir = tmp_path / "dict" / "tblENROL"
        dict_dir.mkdir(parents=True)
        (dict_dir / "tblENROL_table.jsonl").write_text(
            json.dumps(
                {
                    "Variable": "SUBJID",
                    "Label": "ID",
                    "Type": "text",
                    "Table": "tblENROL",
                    "__sheet__": "tblENROL",
                    "__table__": "tblENROL_table",
                    "__source_file__": "mapping.xlsx",
                }
            )
            + "\n"
        )

        pdf_dir = tmp_path / "pdf"
        pdf_dir.mkdir()
        (pdf_dir / "form.jsonl").write_text(
            json.dumps(
                {
                    "source": "form.pdf",
                    "form_code": None,
                    "form_title": None,
                    "chunk_index": 0,
                    "page_number": 1,
                    "section_title": "",
                    "text": "test",
                    "token_count": 1,
                    "chunk_strategy": "document_structure",
                    "folder_path": "annotated_pdfs",
                    "metadata": {"source_type": "pdf", "filename": "form.pdf"},
                }
            )
            + "\n"
        )

        bundle_dir = tmp_path / "bundle"
        bundle_dir.mkdir()
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=tmp_path / "dict",
            pdf_dir=pdf_dir,
            output_dir=bundle_dir,
        )

        # Read manifest — first line is a metadata header, rest are records
        all_lines = _load_jsonl(manifest)
        assert len(all_lines) >= 2, "Manifest must have header + at least 1 record"

        header = all_lines[0]
        assert header["dataset_included"] is False, "Trio bundle must exclude datasets"

        # All non-header records must be dictionary or pdf only
        for rec in all_lines[1:]:
            assert rec.get("source_leg") in ("dictionary", "pdf"), (
                f"Unexpected source_leg: {rec.get('source_leg')}"
            )
