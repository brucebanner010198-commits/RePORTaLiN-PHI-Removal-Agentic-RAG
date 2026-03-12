"""End-to-end integration test for the full §2.2 pipeline.

Validates the complete local flow against trio_min fixtures:
  Extract → Sanitize → Build Registry → Chunk → Index → Retrieve → Query

All heavy deps (FAISS, sentence-transformers) are required; tests are
skipped gracefully if missing.  No real LLM calls — uses a mock.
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

# Heavy-dep availability
_FAISS = _ST = False
try:
    import faiss  # noqa: F401

    _FAISS = True
except ImportError:
    pass
try:
    from sentence_transformers import SentenceTransformer  # noqa: F401

    _ST = True
except ImportError:
    pass

needs_deps = pytest.mark.skipif(
    not (_FAISS and _ST),
    reason="faiss-cpu and/or sentence-transformers not installed",
)


# ===================================================================
# Fixture: build clean zone + index from trio_min golden outputs
# ===================================================================


@pytest.fixture()
def pipeline_artifacts(tmp_path: Path):
    """Build the full pipeline artifacts in a temp tree.

    Layout mirrors production:
        tmp/output/clean/jsonl/{study}/   — clean JSONL (golden excel + dict + pdf)
        tmp/output/clean/variables/{study}/ — variables.jsonl
        tmp/output/index/{study}/         — clean.faiss + clean_meta.json
    """
    study = "TestStudy"

    # ── Set up clean JSONL from golden fixtures ──
    clean_jsonl = tmp_path / "output" / "clean" / "jsonl" / study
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
    zg._CLEAN_MARKER = os.path.realpath(str(tmp_path / "output" / "clean"))

    # ── Build variable registry ──
    from scripts.variables.registry_builder import build_variable_registry

    var_dir = tmp_path / "output" / "clean" / "variables" / study
    registry = build_variable_registry(
        dictionary_jsonl_dir=dict_target,
        dataset_jsonl_dir=clean_jsonl,
        pdf_jsonl_dir=pdf_target,
        output_dir=var_dir,
    )

    # ── Chunk + Index ──
    from scripts.vector_db.clean_chunker import chunk_clean_jsonl
    from scripts.vector_db.faiss_indexer import build_faiss_index

    chunks = chunk_clean_jsonl(clean_jsonl)
    idx_dir = tmp_path / "output" / "index" / study
    index_result = build_faiss_index(chunks, idx_dir)

    # Restore zone guard
    zg._CLEAN_MARKER = orig_clean

    return {
        "index_dir": idx_dir,
        "registry_path": var_dir,
        "registry": registry,
        "index_result": index_result,
        "clean_jsonl": clean_jsonl,
    }


# ===================================================================
# E2E: Variable registry correctness
# ===================================================================


@needs_deps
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
# E2E: FAISS index built correctly
# ===================================================================


@needs_deps
class TestPipelineIndex:
    def test_index_files_exist(self, pipeline_artifacts: dict) -> None:
        idx_dir = pipeline_artifacts["index_dir"]
        assert (idx_dir / "clean.faiss").exists()
        assert (idx_dir / "clean_meta.json").exists()

    def test_index_has_vectors(self, pipeline_artifacts: dict) -> None:
        result = pipeline_artifacts["index_result"]
        assert result.num_chunks > 0
        assert result.embedding_dim > 0

    def test_metadata_aligned(self, pipeline_artifacts: dict) -> None:
        idx_dir = pipeline_artifacts["index_dir"]
        meta = json.loads((idx_dir / "clean_meta.json").read_text(encoding="utf-8"))
        assert len(meta) == pipeline_artifacts["index_result"].num_chunks
        for entry in meta:
            assert "chunk_id" in entry
            assert "source_file" in entry
            assert "text" in entry


# ===================================================================
# E2E: Retrieval returns provenance
# ===================================================================


@needs_deps
class TestPipelineRetrieval:
    def test_retrieve_returns_evidence(self, pipeline_artifacts: dict) -> None:
        from scripts.rag.evidence_retriever import retrieve_evidence

        result = retrieve_evidence("age of enrollment", pipeline_artifacts["index_dir"], top_k=3)
        assert len(result.chunks) > 0

    def test_evidence_has_provenance(self, pipeline_artifacts: dict) -> None:
        from scripts.rag.evidence_retriever import retrieve_evidence

        result = retrieve_evidence("subject identifier", pipeline_artifacts["index_dir"], top_k=3)
        for c in result.chunks:
            assert c.chunk_id
            assert c.source_file
            assert c.source_type

    def test_variable_matching_on_evidence(self, pipeline_artifacts: dict) -> None:
        from scripts.rag.evidence_retriever import retrieve_evidence
        from scripts.variables.variable_matcher import load_registry, match_variables

        evidence = retrieve_evidence("AGE SEX enrollment", pipeline_artifacts["index_dir"], top_k=5)
        registry = load_registry(pipeline_artifacts["registry_path"])
        matched = match_variables(evidence.texts, registry)
        names = {m.name for m in matched}
        # At least one core variable should be found in evidence
        assert names & {"AGE", "SEX", "SUBJID", "ENROLLDT", "SITE"}, (
            f"No core variables matched in evidence. Got: {names}"
        )


# ===================================================================
# E2E: Full query pipeline with mock LLM
# ===================================================================


@needs_deps
class TestPipelineQuery:
    """Full query pipeline: PHI gate → retrieve → match → LLM(mock) → validate."""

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

        # Mock LLM + PHI gate + retriever.  We mock retrieval because golden
        # fixture text triggers false-positive PERSON_NAME hits in the PHI
        # gate.  PHI gate correctness is covered in test_phi_pipeline.py.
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

        with (
            patch("scripts.api.query_pipeline.phi_gate_check", return_value=phi_pass),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=fake_evidence),
        ):
            result = execute_query(
                question="What is the age distribution?",
                index_dir=pipeline_artifacts["index_dir"],
                registry_path=pipeline_artifacts["registry_path"],
                llm_generate=llm_fn,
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

        result = execute_query(
            question="What about SSN 123-45-6789?",
            index_dir=pipeline_artifacts["index_dir"],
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

        with (
            patch("scripts.api.query_pipeline.phi_gate_check", return_value=phi_pass),
            patch("scripts.api.query_pipeline.retrieve_evidence", return_value=empty_evidence),
        ):
            result = execute_query(
                question="xyznonexistenttopic9999",
                index_dir=pipeline_artifacts["index_dir"],
                registry_path=pipeline_artifacts["registry_path"],
                llm_generate=MagicMock(
                    return_value='{"answer":"no data","citations":[],"variables_used":[],"plot_table_suggestions":[]}'
                ),
            )
        # Should not crash; should return something
        assert result.answer_markdown
