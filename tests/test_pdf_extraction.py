"""Phase 3 — PDF extraction tests.

Validates:
- PDF source detection from ``data/raw/{STUDY}/annotated_pdfs/``
- Failure on missing / invalid PDF source
- Structured JSONL output generation with provenance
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
    """Extraction must produce structured JSONL with provenance."""

    def test_extraction_produces_jsonl(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        result = extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )
        assert result["files_created"] >= 1
        assert result["total_chunks"] >= 1
        assert not result["errors"]

    def test_output_has_required_provenance_fields(self, tmp_path: Path) -> None:
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )

        jsonl_files = list(tmp_path.glob("*.jsonl"))
        assert jsonl_files, "No JSONL output files found"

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
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )

        for jf in tmp_path.glob("*.jsonl"):
            for rec in _load_jsonl(jf):
                PDFOriginalRecord.model_validate(rec)

    def test_text_not_empty_blob(self, tmp_path: Path) -> None:
        """Each chunk text should be non-trivial (not a single empty string)."""
        from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl

        extract_pdfs_to_jsonl(
            pdf_dir=TRIO_MIN / "annotated_pdfs",
            output_dir=tmp_path,
            force=True,
        )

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
        jsonl_files = list(out.glob("*.jsonl"))
        assert jsonl_files, "No JSONL files in specified output dir"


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

        files1 = sorted(out1.glob("*.jsonl"))
        files2 = sorted(out2.glob("*.jsonl"))
        assert len(files1) == len(files2), "Different file count between runs"

        for f1, f2 in zip(files1, files2):
            recs1 = [_strip_volatile(r, PDF_VOLATILE_KEYS) for r in _load_jsonl(f1)]
            recs2 = [_strip_volatile(r, PDF_VOLATILE_KEYS) for r in _load_jsonl(f2)]
            assert recs1 == recs2, f"Non-deterministic output for {f1.name}"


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
