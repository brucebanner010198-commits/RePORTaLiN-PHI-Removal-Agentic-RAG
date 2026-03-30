"""Phase 3 — PDF extraction tests.

Validates:
- PDF source detection from ``data/raw/{STUDY}/annotated_pdfs/``
- Failure on missing / invalid PDF source
- Structured JSON output generation with provenance
- JSON → JSONL bridge for downstream consumers
- Correct output location (``output/{STUDY}/trio_bundle/pdf_extractions/``)
- Deterministic, reproducible output
- Hidden / system file exclusion
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config
from tests.schemas import PDFOriginalRecord

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TRIO_MIN = FIXTURES / "trio_min"
GOLDEN = FIXTURES / "golden"

# Keys that vary across machines/runs (PDF metadata timestamps)
PDF_VOLATILE_KEYS = {"CreationDate", "ModDate"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines]


def _strip_volatile(record: dict[str, Any], keys: set[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in record.items():
        if k in keys:
            continue
        out[k] = _strip_volatile(v, keys) if isinstance(v, dict) else v
    return out


# ===================================================================
# 1. Config path sanity
# ===================================================================


class TestConfigPaths:
    """PDF_EXTRACTIONS_DIR must point to the trio_bundle/ subtree."""

    def test_pdf_extractions_dir_under_trio_bundle(self) -> None:
        expected_suffix = Path(config.STUDY_NAME) / "trio_bundle" / "pdf_extractions"
        actual = Path(config.PDF_EXTRACTIONS_DIR)
        assert actual.parts[-3:] == expected_suffix.parts, (
            f"PDF_EXTRACTIONS_DIR should end with {expected_suffix}, got {actual}"
        )

    def test_pdf_extractions_dir_not_legacy_path(self) -> None:
        """Must NOT be output/{STUDY}/pdf_extractions/ (the legacy path)."""
        legacy = Path(config.OUTPUT_DIR) / config.STUDY_NAME / "pdf_extractions"
        actual = Path(config.PDF_EXTRACTIONS_DIR)
        assert actual != legacy, "PDF_EXTRACTIONS_DIR still points to legacy path"

    def test_annotated_pdfs_source_path(self) -> None:
        expected_suffix = Path("data") / "raw" / config.STUDY_NAME / "annotated_pdfs"
        actual = Path(config.ANNOTATED_PDFS_DIR)
        assert str(actual).endswith(str(expected_suffix))


# ===================================================================
# 2. Source detection and failure modes
# ===================================================================


class TestSourceDetection:
    """extract_pdfs_to_jsonl must fail clearly on bad sources."""

    def test_missing_pdf_dir_returns_error(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        result = extract_pdfs_to_jsonl(
            pdf_dir=tmp_path / "nonexistent",
            output_dir=tmp_path / "out",
        )
        assert result["errors"], "Expected error for missing PDF dir"
        assert result["files_found"] == 0

    def test_empty_pdf_dir_returns_zero(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        empty_dir = tmp_path / "empty_pdfs"
        empty_dir.mkdir()
        result = extract_pdfs_to_jsonl(
            pdf_dir=empty_dir,
            output_dir=tmp_path / "out",
        )
        assert result["files_found"] == 0
        assert result["files_created"] == 0
        assert not result["errors"]

    def test_hidden_files_ignored(self, tmp_path: Path) -> None:
        """Hidden and temp files (.foo.pdf, ~bar.pdf) must be skipped."""
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        pdf_dir = tmp_path / "pdfs"
        pdf_dir.mkdir()
        # Create dummy hidden/temp files (not valid PDFs, but should be filtered
        # before extraction is attempted)
        (pdf_dir / ".hidden.pdf").write_bytes(b"%PDF-1.4 dummy")
        (pdf_dir / "~temp.pdf").write_bytes(b"%PDF-1.4 dummy")

        result = extract_pdfs_to_jsonl(
            pdf_dir=pdf_dir,
            output_dir=tmp_path / "out",
        )
        # Both files should be ignored by the discovery filter
        assert result["files_found"] == 0


# ===================================================================
# 3. Structured output generation
# ===================================================================


class TestStructuredOutput:
    """Extraction must produce structured JSON with provenance."""

    def test_extraction_produces_json(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        result = extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )
        assert result["files_created"] >= 1
        assert result["total_chunks"] >= 1
        assert not result["errors"]

    def test_json_output_has_required_fields(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )

        json_files = list(tmp_path.glob("*_variables.json"))
        assert json_files, "No JSON output files found"

        for jf in json_files:
            data = json.loads(jf.read_text(encoding="utf-8"))
            assert "form_name" in data, "Missing 'form_name' field"
            assert "variables" in data, "Missing 'variables' field"
            assert "sections" in data, "Missing 'sections' field"
            assert len(data["variables"]) > 0, "No variables extracted"

    def test_bridge_produces_jsonl_with_provenance(self, tmp_path: Path) -> None:
        """json_to_jsonl_bridge must produce JSONL with required provenance fields."""
        from scripts.extraction.extract_pdf_data import (
            extract_pdfs_to_jsonl,
            json_to_jsonl_bridge,
        )

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )
        bridge_result = json_to_jsonl_bridge(json_dir=tmp_path, output_dir=tmp_path)
        assert bridge_result["files_converted"] >= 1

        jsonl_files = list(tmp_path.glob("*.jsonl"))
        assert jsonl_files, "No JSONL output files found after bridge"

        for jf in jsonl_files:
            records = _load_jsonl(jf)
            assert records, f"Empty JSONL: {jf.name}"
            for rec in records:
                # Provenance fields required by Phase 3
                assert "source" in rec, "Missing 'source' provenance field"
                assert "page_number" in rec, "Missing 'page_number' provenance field"
                assert "form_code" in rec, "Missing 'form_code' provenance field"
                assert "form_title" in rec, "Missing 'form_title' provenance field"
                assert "section_title" in rec, "Missing 'section_title' provenance field"
                assert "text" in rec, "Missing 'text' content field"
                assert "chunk_strategy" in rec, "Missing 'chunk_strategy' field"
                assert "annotations" in rec, "Missing 'annotations' field"
                assert isinstance(rec["annotations"], list), "'annotations' must be a list"
                assert "metadata" in rec, "Missing 'metadata' block"
                assert rec["metadata"].get("source_type") == "pdf"

    def test_schema_validation(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import (
            extract_pdfs_to_jsonl,
            json_to_jsonl_bridge,
        )

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )
        json_to_jsonl_bridge(json_dir=tmp_path, output_dir=tmp_path)

        for jf in tmp_path.glob("*.jsonl"):
            for rec in _load_jsonl(jf):
                PDFOriginalRecord.model_validate(rec)

    def test_text_not_empty_blob(self, tmp_path: Path) -> None:
        """Each chunk text should be non-trivial (not a single empty string)."""
        from scripts.extraction.extract_pdf_data import (
            extract_pdfs_to_jsonl,
            json_to_jsonl_bridge,
        )

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )
        json_to_jsonl_bridge(json_dir=tmp_path, output_dir=tmp_path)

        for jf in tmp_path.glob("*.jsonl"):
            for rec in _load_jsonl(jf):
                assert rec["text"].strip(), "Chunk text must not be empty"
                assert rec["token_count"] > 0, "Token count must be > 0"


# ===================================================================
# 4. Output location correctness
# ===================================================================


class TestOutputLocation:
    """Outputs must land in the correct study-scoped path."""

    def test_default_output_dir_is_trio_bundle(self) -> None:
        """When no output_dir is given, extract_pdfs_to_jsonl uses
        config.PDF_EXTRACTIONS_DIR which must be under trio_bundle/."""
        expected = Path(config.TRIO_BUNDLE_DIR) / "pdf_extractions"
        actual = Path(config.PDF_EXTRACTIONS_DIR)
        assert actual == expected

    def test_output_files_written_to_specified_dir(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        out = tmp_path / "my_output"
        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=out,
            force=True,
        )
        assert out.exists()
        json_files = list(out.glob("*_variables.json"))
        assert json_files, "No JSON files in specified output dir"


# ===================================================================
# 5. Deterministic / reproducible output
# ===================================================================


class TestDeterminism:
    """Two runs with the same input must produce the same output."""

    def test_deterministic_output(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        out1 = tmp_path / "run1"
        out2 = tmp_path / "run2"

        extract_pdfs_to_jsonl(pdf_dir=TRIO_MIN / "annotated_pdfs", output_dir=out1, force=True)
        extract_pdfs_to_jsonl(pdf_dir=TRIO_MIN / "annotated_pdfs", output_dir=out2, force=True)

        files1 = sorted(out1.glob("*_variables.json"))
        files2 = sorted(out2.glob("*_variables.json"))
        assert len(files1) == len(files2), "Different file count between runs"

        for f1, f2 in zip(files1, files2):
            data1 = json.loads(f1.read_text(encoding="utf-8"))
            data2 = json.loads(f2.read_text(encoding="utf-8"))
            data1 = _strip_volatile(data1, PDF_VOLATILE_KEYS)
            data2 = _strip_volatile(data2, PDF_VOLATILE_KEYS)
            assert data1 == data2, f"Non-deterministic output for {f1.name}"


# ===================================================================
# 6. Skip / force behaviour
# ===================================================================


class TestSkipForce:
    """Verify idempotent skip logic and --force override."""

    def test_skip_existing_valid_output(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        r1 = extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs", output_dir=tmp_path, force=True
        )
        r2 = extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs", output_dir=tmp_path, force=False
        )
        assert r2["files_skipped"] == r1["files_created"]
        assert r2["files_created"] == 0

    def test_force_reprocesses(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        extract_pdfs_to_jsonl(pdf_dir=TRIO_MIN / "annotated_pdfs", output_dir=tmp_path, force=True)
        r2 = extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs", output_dir=tmp_path, force=True
        )
        assert r2["files_created"] >= 1
        assert r2["files_skipped"] == 0


# ===================================================================
# 7. Annotation classification, normalization, and quality detection
# ===================================================================


class TestAnnotationClassification:
    """Unit tests for annotation filtering and normalization pipeline."""

    def test_classify_numeric_codes(self) -> None:
        """Bare integers should be classified as numeric_code."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        for code in ("0", "1", "2", "3", "4", "5", "9"):
            assert PDFChunker._classify_annotation_content(code) == "numeric_code", f"Failed for '{code}'"

    def test_classify_text_labels(self) -> None:
        """Descriptive text and single-letter codes should be classified as text_label."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        labels = [
            "F", "M",                                        # single-letter gender codes
            "Never Allowed", "No Rules",                     # multi-word labels (spaces)
            "lacks time", "too sick", "blood volumes",       # multi-word labels (spaces)
            "absent", "other",                               # blocklisted common words
            "uncomfortable", "uninterested",                 # English suffixes (-able, -ted)
            "sample collection", "no locate",                # multi-word labels (spaces)
            "Allowed", "Exeptions",                          # known text labels (Form 9 Q16)
        ]
        for label in labels:
            result = PDFChunker._classify_annotation_content(label)
            assert result == "text_label", f"Expected 'text_label' for '{label}', got '{result}'"

    def test_classify_truncated_prefix(self) -> None:
        """Trailing-underscore prefixes should be classified as truncated."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        for prefix in ("IS_", "CC_", "HC_"):
            assert PDFChunker._classify_annotation_content(prefix) == "truncated", f"Failed for '{prefix}'"

    def test_classify_valid_variables(self) -> None:
        """Real CRF variable names should be classified as variable."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        variables = [
            "SUBJID", "IS_AGE", "HC_MEDHx", "CC_DMTx", "BIDICURR",
            "LUMPS", "COPD", "CANCER", "HHC-ENROLLCP", "CC-WSH",
            "SC_SputumA", "FOB_VIST", "CXR_COMPDTE",
            # Bare medical condition names (Form 2B)
            "Hepatitis", "Removstom", "Kidneyfail", "Silicosis",
        ]
        for var in variables:
            result = PDFChunker._classify_annotation_content(var)
            assert result == "variable", f"Expected 'variable' for '{var}', got '{result}'"

    def test_classify_space_in_annotation_kept(self) -> None:
        """'HC EXP' (Form 2B) has a space but is a real variable — must be kept."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        # After normalization, "HC EXP" becomes "HC_EXP" which has an underscore
        result = PDFChunker._classify_annotation_content("HC EXP")
        assert result == "variable", f"'HC EXP' must be 'variable', got '{result}'"

    def test_classify_lowercase_subjid_kept(self) -> None:
        """'subjid' (Form 13) is all lowercase but is a real variable — must be kept."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        # subjid has no English suffix and isn't in the common-word blocklist
        result = PDFChunker._classify_annotation_content("subjid")
        assert result == "variable", f"'subjid' must be 'variable', got '{result}'"

    def test_normalize_variable_name(self) -> None:
        """Normalization should fix hyphens, spaces, and case."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        cases = [
            ("HHC-ENROLLCP", "HHC_ENROLLCP"),
            ("CC-WSH", "CC_WSH"),
            ("CC-NOPRGTESTSP", "CC_NOPRGTESTSP"),
            ("HC_MEDHx", "HC_MEDHX"),
            ("CC_DMTx", "CC_DMTX"),
            ("subjid", "SUBJID"),
            ("SC_SputumA", "SC_SPUTUMA"),
            ("HC EXP", "HC_EXP"),
            ("SUBJID", "SUBJID"),  # already clean
        ]
        for raw, expected in cases:
            result = PDFChunker._normalize_variable_name(raw)
            assert result == expected, f"normalize('{raw}') = '{result}', expected '{expected}'"

    def test_merge_split_annotations(self) -> None:
        """Truncated prefix + nearby bare name should merge."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        annotations = [
            {
                "variable_name": "CC_",
                "normalized_name": "CC_",
                "annotation_class": "truncated",
                "page_number": 6,
                "x0": 100.0, "top": 300.0, "x1": 130.0, "bottom": 315.0,
                "nearby_text": "some text",
            },
            {
                "variable_name": "LUMPS",
                "normalized_name": "LUMPS",
                "annotation_class": "variable",
                "page_number": 6,
                "x0": 135.0, "top": 300.0, "x1": 180.0, "bottom": 315.0,
                "nearby_text": "some text",
            },
        ]
        result = PDFChunker._merge_split_annotations(annotations)
        assert len(result) == 1
        assert result[0]["variable_name"] == "CC_LUMPS"
        assert result[0]["annotation_class"] == "variable"

    def test_orphaned_truncated_prefix_dropped(self) -> None:
        """Truncated prefix with no nearby bare name should be dropped."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        annotations = [
            {
                "variable_name": "IS_",
                "normalized_name": "IS_",
                "annotation_class": "truncated",
                "page_number": 1,
                "x0": 500.0, "top": 50.0, "x1": 530.0, "bottom": 65.0,
                "nearby_text": "Form 1A",
            },
            {
                "variable_name": "SUBJID",
                "normalized_name": "SUBJID",
                "annotation_class": "variable",
                "page_number": 1,
                "x0": 100.0, "top": 100.0, "x1": 160.0, "bottom": 115.0,
                "nearby_text": "Subject ID",
            },
        ]
        result = PDFChunker._merge_split_annotations(annotations)
        # IS_ should be dropped (SUBJID has underscore so not a merge candidate),
        # SUBJID should remain
        names = [a["variable_name"] for a in result]
        assert "IS_" not in names
        assert "SUBJID" in names

    def test_detect_duplicate_annotations(self) -> None:
        """Duplicate normalized_name on same page should produce a warning."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        annotations = [
            {"variable_name": "HIV_ARTDAT", "normalized_name": "HIV_ARTDAT", "page_number": 1},
            {"variable_name": "HIV_ARTDAT", "normalized_name": "HIV_ARTDAT", "page_number": 1},
            {"variable_name": "HIV_HIV", "normalized_name": "HIV_HIV", "page_number": 1},
        ]
        warnings = PDFChunker._detect_annotation_quality_issues(annotations, "6 HIV v1.0.pdf")
        assert len(warnings) == 1
        assert "HIV_ARTDAT" in warnings[0]
        assert "2 occurrences" in warnings[0]

    def test_known_text_labels_filtered(self) -> None:
        """Known text labels from CLAUDE.md (Allowed, Exeptions, etc.) must be filtered."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        for label in PDFChunker._KNOWN_TEXT_LABELS:
            result = PDFChunker._classify_annotation_content(label)
            assert result == "text_label", f"Known label '{label}' should be text_label, got '{result}'"

    def test_annotation_corrections_applied(self) -> None:
        """Corrections table entries should produce valid variable classifications."""
        from scripts.vector_db.pdf_chunking import PDFChunker

        for raw, corrected in PDFChunker._ANNOTATION_CORRECTIONS.items():
            # The corrected form should always classify as variable
            result = PDFChunker._classify_annotation_content(corrected)
            assert result == "variable", f"Corrected '{corrected}' (from '{raw}') should be 'variable', got '{result}'"
