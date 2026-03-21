"""End-to-end integration test for the full §2.2 pipeline.

Validates the complete local flow against trio_min fixtures:
  Extract → Sanitize → Build Registry → Chunk → Query

FAISS and sentence-transformers were re-added in v0.13 (Phase 10).
Retrieval is mocked here; see retriever tests for real retriever coverage.
No real LLM calls — uses a mock.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TRIO_MIN = FIXTURES / "trio_min"
GOLDEN = FIXTURES / "golden"


# ===================================================================
# Fixture: build clean zone + chunks from trio_min golden outputs
# ===================================================================


@pytest.fixture()
def pipeline_artifacts(tmp_path: Path):
    """Build the full pipeline artifacts in a temp tree.

    Layout mirrors production (study-scoped):
        tmp/output/{study}/trio_bundle/   — clean JSONL (golden excel + dict + pdf)
        tmp/output/{study}/variables/     — variables.jsonl
    """
    study = "TestStudy"

    # ── Set up clean JSONL from golden fixtures ──
    clean_jsonl = tmp_path / "output" / study / "trio_bundle"
    clean_jsonl.mkdir(parents=True)

    # Copy golden excel cleaned as dataset JSONL
    golden_excel = GOLDEN / "excel" / "cleaned" / "test_enrollment.jsonl"
    if golden_excel.exists():
        content = golden_excel.read_text(encoding="utf-8")
        (clean_jsonl / "test_enrollment.jsonl").write_text(content, encoding="utf-8")

    # Copy golden dictionary
    golden_dict_dir = GOLDEN / "dictionary" / "Enrollment"
    dict_target = clean_jsonl / "dictionary"
    dict_target.mkdir()
    for f in golden_dict_dir.glob("*.jsonl"):
        (dict_target / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")

    # Copy golden PDF
    golden_pdf_dir = GOLDEN / "pdf"
    pdf_target = clean_jsonl / "pdf"
    pdf_target.mkdir()
    for sub in ("original", "by_section"):
        src = golden_pdf_dir / sub
        if src.exists():
            dst = pdf_target / sub
            dst.mkdir(parents=True)
            for f in src.glob("*.jsonl"):
                (dst / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")

    # ── Monkey-patch zone guard so tmp_path is accepted ──
    import scripts.security.zone_guard as zg

    orig_clean = zg._CLEAN_MARKER
    orig_output = zg._OUTPUT_MARKER
    zg._CLEAN_MARKER = os.path.realpath(str(tmp_path / "output" / study / "trio_bundle"))
    zg._OUTPUT_MARKER = os.path.realpath(str(tmp_path / "output"))

    # ── Build variable registry ──
    from scripts.variables.registry_builder import build_variable_registry

    var_dir = tmp_path / "output" / study / "variables"
    registry = build_variable_registry(
        dictionary_jsonl_dir=dict_target,
        dataset_jsonl_dir=clean_jsonl,
        pdf_jsonl_dir=pdf_target,
        output_dir=var_dir,
    )

    # ── Chunk full Trio (dataset, PDF, dictionary) ──
    from scripts.vector_db.clean_chunker import chunk_trio

    # The Trio sources for the test fixture:
    #   - Dataset cleaned JSONL lives directly in clean_jsonl (the golden excel file)
    #   - PDF JSONL in pdf_target
    #   - Dictionary JSONL in dict_target
    chunks = chunk_trio(clean_jsonl, pdf_target, dict_target)

    # Restore zone guard
    zg._CLEAN_MARKER = orig_clean
    zg._OUTPUT_MARKER = orig_output

    return {
        "registry_path": var_dir,
        "registry": registry,
        "chunks": chunks,
        "clean_jsonl": clean_jsonl,
    }


# ===================================================================
# E2E: Variable registry correctness
# ===================================================================


class TestPipelineRegistry:
    """Verify the registry built from golden fixtures."""

    def test_core_variables_present(self, pipeline_artifacts: dict) -> None:
        registry = pipeline_artifacts["registry"]
        names = {r["variable"] for r in registry}
        for var in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
            assert var in names, f"Core variable {var} missing from registry"

    def test_core_variables_all_flags(self, pipeline_artifacts: dict) -> None:
        by_name = {r["variable"]: r for r in pipeline_artifacts["registry"]}
        for var in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
            r = by_name[var]
            assert r["in_dictionary"], f"{var} missing in_dictionary"
            assert r["in_dataset"], f"{var} missing in_dataset"
            # PDF flag depends on whether the golden PDF text mentions it


# ===================================================================
# E2E: Chunking produces valid chunks
# ===================================================================


class TestPipelineChunking:
    """Verify clean JSONL chunking produces valid chunks."""

    def test_chunks_produced(self, pipeline_artifacts: dict) -> None:
        chunks = pipeline_artifacts["chunks"]
        assert len(chunks) > 0, "No chunks produced from golden fixtures"

    def test_chunks_have_required_fields(self, pipeline_artifacts: dict) -> None:
        for c in pipeline_artifacts["chunks"]:
            assert c.chunk_id
            assert c.text
            assert c.source_file


# ===================================================================
# E2E: Full query pipeline with mock LLM
# ===================================================================


class TestPipelineQuery:
    """Full query pipeline: PHI gate → retrieve(mock) → match → LLM(mock) → validate."""

    def _mock_llm_response(self) -> str:
        return json.dumps(
            {
                "answer": "The AGE variable shows enrollment ages. [c1]",
                "citations": [{"chunk_id": "c1", "reason": "contains AGE data"}],
                "variables_used": ["AGE", "FAKE_VAR"],
                "plot_table_suggestions": [
                    {"type": "plot", "variables": ["AGE"], "description": "Age distribution"},
                ],
            }
        )

    def test_query_pipeline_happy_path(self, pipeline_artifacts: dict) -> None:
        from scripts.api.query_pipeline import execute_query
        from scripts.rag.evidence_retriever import EvidenceBlock, EvidenceChunk
        from scripts.security.phi_gate import PHIGateResult

        # Mock LLM + PHI gate + retriever.
        # Retrieval is mocked here; see retriever tests for real retriever coverage.
        llm_fn = MagicMock(return_value=self._mock_llm_response())
        phi_pass = PHIGateResult(blocked=False, findings=())
        fake_evidence = EvidenceBlock(
            chunks=(
                EvidenceChunk(
                    "c1",
                    "AGE: 45, SEX: M, enrollment data",
                    0.95,
                    "test.jsonl",
                    "dataset",
                    0,
                    0,
                    "",
                ),
                EvidenceChunk(
                    "c2",
                    "Enrollment form with AGE and SITE fields",
                    0.85,
                    "crf.jsonl",
                    "pdf",
                    0,
                    0,
                    "",
                ),
            ),
            query="What is the age distribution?",
        )

        # Use a dummy index_dir (retrieval is mocked)
        dummy_index_dir = pipeline_artifacts["registry_path"].parent / "index" / "TestStudy"
        dummy_index_dir.mkdir(parents=True, exist_ok=True)

        with (
            patch("scripts.api.query_pipeline.phi_gate_check", return_value=phi_pass),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=fake_evidence),
        ):
            result = execute_query(
                question="What is the age distribution?",
                index_dir=dummy_index_dir,
                registry_path=pipeline_artifacts["registry_path"],
                llm_generate=llm_fn,
                prompt_mode="json_strict",
            )

        # LLM was called
        llm_fn.assert_called_once()

        # Answer present
        assert result.answer_markdown
        assert "AGE" in result.answer_markdown

        # FAKE_VAR should have been stripped
        assert "FAKE_VAR" not in result.variables_used

        # Hallucination warning issued
        assert any("FAKE_VAR" in w for w in result.warnings)

    def test_phi_gate_blocks_ssn_query(self, pipeline_artifacts: dict) -> None:
        from scripts.api.query_pipeline import execute_query

        dummy_index_dir = pipeline_artifacts["registry_path"].parent / "index" / "TestStudy"
        dummy_index_dir.mkdir(parents=True, exist_ok=True)

        result = execute_query(
            question="What about SSN 123-45-6789?",
            index_dir=dummy_index_dir,
            registry_path=pipeline_artifacts["registry_path"],
            llm_generate=lambda s, u: "",
        )
        assert "blocked" in result.answer_markdown.lower()

    def test_empty_query_no_crash(self, pipeline_artifacts: dict) -> None:
        from scripts.api.query_pipeline import execute_query
        from scripts.rag.evidence_retriever import EvidenceBlock
        from scripts.security.phi_gate import PHIGateResult

        phi_pass = PHIGateResult(blocked=False, findings=())
        empty_evidence = EvidenceBlock(chunks=(), query="xyznonexistenttopic9999")

        dummy_index_dir = pipeline_artifacts["registry_path"].parent / "index" / "TestStudy"
        dummy_index_dir.mkdir(parents=True, exist_ok=True)

        with (
            patch("scripts.api.query_pipeline.phi_gate_check", return_value=phi_pass),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=empty_evidence),
        ):
            result = execute_query(
                question="xyznonexistenttopic9999",
                index_dir=dummy_index_dir,
                registry_path=pipeline_artifacts["registry_path"],
                llm_generate=MagicMock(
                    return_value='{"answer":"no data","citations":[],"variables_used":[],"plot_table_suggestions":[]}'
                ),
                prompt_mode="json_strict",
            )
        # Should not crash; should return something
        assert result.answer_markdown
