"""Tests for Phase 4: Initial Trio bundle skeleton.

Covers:
  - active study resolution
  - missing dictionary output → fail-fast
  - missing PDF output → fail-fast
  - successful initial bundle creation
  - dataset exclusion enforcement
  - deterministic output (idempotent runs)
  - correct output location
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.intake.trio_bundle import (
    TrioBundleError,
    _collect_leg,
    _hash_record,
    build_initial_trio_bundle,
)

# ── Helpers ───────────────────────────────────────────────────────────────


def _write_jsonl(path: Path, records: list[dict]) -> None:
    """Write *records* as one-JSON-per-line to *path*."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, sort_keys=True, ensure_ascii=False) + "\n")


SAMPLE_DICT_RECORD = {
    "Variable": "SUBJID",
    "Label": "Participant ID",
    "Type": "text",
    "Table": "tblENROL",
    "__sheet__": "tblENROL",
    "__table__": "tblENROL_table",
    "__source_file__": "RePORT_DEB_to_Tables_mapping.xlsx",
}

SAMPLE_PDF_RECORD = {
    "source": "1A Index Case Screening v1.0.pdf",
    "form_code": None,
    "form_title": None,
    "chunk_index": 0,
    "page_number": 1,
    "section_title": "",
    "text": "INDEX CASE SCREENING FORM",
    "token_count": 5,
    "chunk_strategy": "document_structure",
    "folder_path": "annotated_pdfs",
    "metadata": {"source_type": "pdf", "filename": "1A Index Case Screening v1.0.pdf"},
}


# ── Fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture()
def study_tree(tmp_path: Path):
    """Build a minimal dictionary + PDF output tree under tmp_path.

    Layout::
        tmp_path/
            dict/tblENROL/tblENROL_table.jsonl  (1 record)
            pdf/1A Index Case Screening v1.0.jsonl  (1 record)
            bundle/   (empty — output target)
    """
    dict_dir = tmp_path / "dict" / "tblENROL"
    pdf_dir = tmp_path / "pdf"
    bundle_dir = tmp_path / "bundle"

    _write_jsonl(dict_dir / "tblENROL_table.jsonl", [SAMPLE_DICT_RECORD])
    _write_jsonl(pdf_dir / "1A Index Case Screening v1.0.jsonl", [SAMPLE_PDF_RECORD])
    bundle_dir.mkdir(parents=True, exist_ok=True)

    return {
        "dict_dir": tmp_path / "dict",
        "pdf_dir": pdf_dir,
        "bundle_dir": bundle_dir,
    }


# ── 1. Active study resolution ───────────────────────────────────────────


class TestStudyResolution:
    """config.detect_study_name() returns the correct study."""

    def test_detect_study_name_returns_string(self):
        import config

        assert isinstance(config.STUDY_NAME, str)
        assert len(config.STUDY_NAME) > 0

    def test_study_output_dirs_use_study_name(self):
        import config

        assert config.STUDY_NAME in config.DICTIONARY_JSON_OUTPUT_DIR
        assert config.STUDY_NAME in config.PDF_EXTRACTIONS_DIR
        assert config.STUDY_NAME in config.TRIO_BUNDLE_DIR


# ── 2. Missing dictionary output → fail-fast ─────────────────────────────


class TestMissingDictionary:
    def test_missing_dictionary_dir_raises(self, tmp_path: Path):
        pdf_dir = tmp_path / "pdf"
        pdf_dir.mkdir()
        _write_jsonl(pdf_dir / "form.jsonl", [SAMPLE_PDF_RECORD])

        with pytest.raises(TrioBundleError, match="Dictionary output directory not found"):
            build_initial_trio_bundle(
                study_name="TestStudy",
                dictionary_dir=tmp_path / "nonexistent",
                pdf_dir=pdf_dir,
                output_dir=tmp_path / "bundle",
            )

    def test_empty_dictionary_dir_raises(self, tmp_path: Path):
        dict_dir = tmp_path / "dict"
        dict_dir.mkdir()
        pdf_dir = tmp_path / "pdf"
        _write_jsonl(pdf_dir / "form.jsonl", [SAMPLE_PDF_RECORD])

        with pytest.raises(TrioBundleError, match="no JSONL records"):
            build_initial_trio_bundle(
                study_name="TestStudy",
                dictionary_dir=dict_dir,
                pdf_dir=pdf_dir,
                output_dir=tmp_path / "bundle",
            )


# ── 3. Missing PDF output → fail-fast ────────────────────────────────────


class TestMissingPDF:
    def test_missing_pdf_dir_raises(self, tmp_path: Path):
        dict_dir = tmp_path / "dict"
        _write_jsonl(dict_dir / "tbl.jsonl", [SAMPLE_DICT_RECORD])

        with pytest.raises(TrioBundleError, match="PDF output directory not found"):
            build_initial_trio_bundle(
                study_name="TestStudy",
                dictionary_dir=dict_dir,
                pdf_dir=tmp_path / "nonexistent",
                output_dir=tmp_path / "bundle",
            )

    def test_empty_pdf_dir_raises(self, tmp_path: Path):
        dict_dir = tmp_path / "dict"
        _write_jsonl(dict_dir / "tbl.jsonl", [SAMPLE_DICT_RECORD])
        pdf_dir = tmp_path / "pdf"
        pdf_dir.mkdir()

        with pytest.raises(TrioBundleError, match="no JSONL records"):
            build_initial_trio_bundle(
                study_name="TestStudy",
                dictionary_dir=dict_dir,
                pdf_dir=pdf_dir,
                output_dir=tmp_path / "bundle",
            )


# ── 4. Successful initial bundle creation ─────────────────────────────────


class TestBundleCreation:
    def test_manifest_file_created(self, study_tree):
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        assert manifest.exists()
        assert manifest.name == "manifest.jsonl"

    def test_manifest_header_line(self, study_tree):
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        lines = manifest.read_text(encoding="utf-8").strip().splitlines()
        header = json.loads(lines[0])

        assert header["study_name"] == "TestStudy"
        assert header["dictionary_record_count"] == 1
        assert header["pdf_record_count"] == 1
        assert header["dataset_included"] is False
        assert header["total_records"] == 2

    def test_manifest_record_lines(self, study_tree):
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        lines = manifest.read_text(encoding="utf-8").strip().splitlines()
        # header + 1 dict record + 1 pdf record
        assert len(lines) == 3

        dict_rec = json.loads(lines[1])
        assert dict_rec["source_leg"] == "dictionary"
        assert dict_rec["record_index"] == 0
        assert "content" in dict_rec
        assert dict_rec["content"]["Variable"] == "SUBJID"

        pdf_rec = json.loads(lines[2])
        assert pdf_rec["source_leg"] == "pdf"
        assert pdf_rec["record_index"] == 0
        assert "content" in pdf_rec
        assert pdf_rec["content"]["text"] == "INDEX CASE SCREENING FORM"

    def test_source_leg_identity_preserved(self, study_tree):
        """Dictionary and PDF records have distinct source_leg values."""
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        lines = manifest.read_text(encoding="utf-8").strip().splitlines()
        records = [json.loads(ln) for ln in lines[1:]]
        legs = {r["source_leg"] for r in records}
        assert legs == {"dictionary", "pdf"}

    def test_record_hash_present(self, study_tree):
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        lines = manifest.read_text(encoding="utf-8").strip().splitlines()
        for line in lines[1:]:
            rec = json.loads(line)
            assert "record_hash" in rec
            assert len(rec["record_hash"]) == 16


# ── 5. Dataset exclusion ─────────────────────────────────────────────────


class TestDatasetExclusion:
    def test_header_dataset_included_false(self, study_tree):
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        header = json.loads(
            manifest.read_text(encoding="utf-8").strip().splitlines()[0]
        )
        assert header["dataset_included"] is False

    def test_no_dataset_source_leg(self, study_tree):
        """No record carries source_leg='dataset'."""
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        lines = manifest.read_text(encoding="utf-8").strip().splitlines()
        for line in lines[1:]:
            rec = json.loads(line)
            assert rec["source_leg"] != "dataset"

    def test_no_dataset_path_references(self, study_tree):
        """Manifest content must not reference any dataset paths."""
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        raw_text = manifest.read_text(encoding="utf-8")
        assert "datasets/cleaned" not in raw_text
        assert "datasets/original" not in raw_text


# ── 6. Deterministic output ──────────────────────────────────────────────


class TestDeterminism:
    def test_idempotent_runs_produce_identical_output(self, study_tree):
        """Two consecutive runs with same inputs → byte-identical manifest."""
        out1 = study_tree["bundle_dir"] / "run1"
        out2 = study_tree["bundle_dir"] / "run2"

        build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=out1,
        )
        build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=out2,
        )

        content1 = (out1 / "manifest.jsonl").read_text(encoding="utf-8")
        content2 = (out2 / "manifest.jsonl").read_text(encoding="utf-8")
        assert content1 == content2

    def test_hash_determinism(self):
        """Same record → same hash every time."""
        h1 = _hash_record(SAMPLE_DICT_RECORD)
        h2 = _hash_record(SAMPLE_DICT_RECORD)
        assert h1 == h2
        assert len(h1) == 16


# ── 7. Correct output location ───────────────────────────────────────────


class TestOutputLocation:
    def test_manifest_inside_output_dir(self, study_tree):
        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        assert manifest.parent == study_tree["bundle_dir"]

    def test_no_files_outside_output_dir(self, study_tree, tmp_path: Path):
        """Only manifest.jsonl should exist in the bundle dir."""
        build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=study_tree["dict_dir"],
            pdf_dir=study_tree["pdf_dir"],
            output_dir=study_tree["bundle_dir"],
        )
        files = list(study_tree["bundle_dir"].iterdir())
        assert len(files) == 1
        assert files[0].name == "manifest.jsonl"

    def test_config_trio_bundle_dir_under_clean_jsonl(self):
        """config.TRIO_BUNDLE_DIR lives under output/{STUDY}/clean/jsonl/."""
        import config

        assert config.TRIO_BUNDLE_DIR.startswith(config.STUDY_CLEAN_JSONL_DIR)
        assert config.TRIO_BUNDLE_DIR.endswith("trio_bundle")


# ── 8. Multi-record / multi-file scenarios ────────────────────────────────


class TestMultiFile:
    def test_multiple_dict_files(self, tmp_path: Path):
        """Multiple dict subdirectories are collected in sorted order."""
        dict_dir = tmp_path / "dict"
        pdf_dir = tmp_path / "pdf"
        bundle_dir = tmp_path / "bundle"

        rec_a = {**SAMPLE_DICT_RECORD, "Variable": "AAA"}
        rec_b = {**SAMPLE_DICT_RECORD, "Variable": "BBB"}
        _write_jsonl(dict_dir / "tblA" / "tblA_table.jsonl", [rec_a])
        _write_jsonl(dict_dir / "tblB" / "tblB_table.jsonl", [rec_b])
        _write_jsonl(pdf_dir / "form.jsonl", [SAMPLE_PDF_RECORD])

        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=dict_dir,
            pdf_dir=pdf_dir,
            output_dir=bundle_dir,
        )
        lines = manifest.read_text(encoding="utf-8").strip().splitlines()
        header = json.loads(lines[0])
        assert header["dictionary_record_count"] == 2
        assert header["pdf_record_count"] == 1
        assert header["total_records"] == 3

        # Dictionary records come first, sorted by relative path
        d1 = json.loads(lines[1])
        d2 = json.loads(lines[2])
        assert d1["source_leg"] == "dictionary"
        assert d2["source_leg"] == "dictionary"
        assert d1["source_file"] < d2["source_file"]  # sorted

    def test_multiple_pdf_files(self, tmp_path: Path):
        dict_dir = tmp_path / "dict"
        pdf_dir = tmp_path / "pdf"
        bundle_dir = tmp_path / "bundle"

        _write_jsonl(dict_dir / "tbl.jsonl", [SAMPLE_DICT_RECORD])

        pdf_a = {**SAMPLE_PDF_RECORD, "source": "A.pdf"}
        pdf_b = {**SAMPLE_PDF_RECORD, "source": "B.pdf"}
        _write_jsonl(pdf_dir / "A.jsonl", [pdf_a])
        _write_jsonl(pdf_dir / "B.jsonl", [pdf_b])

        manifest = build_initial_trio_bundle(
            study_name="TestStudy",
            dictionary_dir=dict_dir,
            pdf_dir=pdf_dir,
            output_dir=bundle_dir,
        )
        lines = manifest.read_text(encoding="utf-8").strip().splitlines()
        header = json.loads(lines[0])
        assert header["pdf_record_count"] == 2

    def test_collect_leg_preserves_relative_paths(self, tmp_path: Path):
        """_collect_leg stores source_file relative to the leg directory."""
        leg_dir = tmp_path / "leg"
        _write_jsonl(leg_dir / "sub" / "file.jsonl", [{"a": 1}])

        records = _collect_leg("test", leg_dir)
        assert len(records) == 1
        assert records[0].source_file == "sub/file.jsonl"
