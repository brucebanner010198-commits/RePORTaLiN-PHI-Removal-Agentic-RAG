"""Evidence-retriever tests for the active RePORTaLiN FAISS retrieval path.

These tests verify:
- ``EvidenceChunk`` and ``EvidenceBlock`` data-model behavior
- cached study-index loading
- top-k retrieval, score filtering, and model-name resolution
- input validation and empty-index behavior
- zone-guard enforcement for raw/keyvault/output boundaries
- prompt-block formatting with real chunk IDs

Why this shape is correct:
- Retrieval tests should exercise the live FAISS-backed contract, not the retired
  phase-based prompt format.
- ``unittest.mock.patch`` must target the namespace where the object is looked up.
- The prompt block must expose real chunk IDs because downstream prompting now
  cites chunk identifiers directly.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import faiss
import numpy as np
import pytest

from scripts.rag.evidence_retriever import (
    EvidenceBlock,
    EvidenceChunk,
    EvidenceRetrieverError,
    load_study_index,
    retrieve_evidence,
)
from scripts.vector_db.embedder import CHUNK_MAP_FILENAME, INDEX_FILENAME, StudyIndex

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SAMPLE_CHUNKS = [
    {
        "chunk_id": "abc123",
        "text": "Patient enrolled in study on day one with informed consent.",
        "source_file": "datasets/cleaned/enrollment.jsonl",
        "source_type": "dataset",
        "record_index": 0,
        "chunk_seq": 0,
        "doc_id": "SUBJ001",
    },
    {
        "chunk_id": "def456",
        "text": "Ventilator-associated pneumonia diagnosed based on clinical criteria.",
        "source_file": "pdf_extractions/CRF-ENR.jsonl",
        "source_type": "pdf",
        "record_index": 1,
        "chunk_seq": 0,
        "doc_id": "SUBJ002",
    },
    {
        "chunk_id": "ghi789",
        "text": "Variable ENROLL_DATE: date of enrollment in DD-MMM-YYYY format.",
        "source_file": "data_dictionary/enrollment_table.jsonl",
        "source_type": "dictionary",
        "record_index": 0,
        "chunk_seq": 0,
        "doc_id": "",
    },
]


def _build_test_index(index_dir: Path, chunks: list[dict] | None = None, dim: int = 384) -> Path:
    """Build a small persisted FAISS index in *index_dir*."""
    chunks = chunks or SAMPLE_CHUNKS
    n = len(chunks)

    rng = np.random.default_rng(42)
    embeddings = rng.standard_normal((n, dim)).astype(np.float32)
    embeddings /= np.linalg.norm(embeddings, axis=1, keepdims=True)

    index = faiss.IndexFlatIP(dim)
    index.add(embeddings)

    index_dir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(index_dir / INDEX_FILENAME))

    map_data = {
        "model_name": "mock-model",
        "dimension": dim,
        "num_vectors": n,
        "chunks": chunks,
    }
    (index_dir / CHUNK_MAP_FILENAME).write_text(json.dumps(map_data), encoding="utf-8")
    return index_dir


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def index_dir(tmp_path: Path) -> Path:
    """Build a test FAISS index and return its directory."""
    idx_dir = tmp_path / "output" / "TestStudy" / "index"
    _build_test_index(idx_dir)
    return idx_dir


@pytest.fixture(autouse=True)
def _clear_index_cache():
    """Clear the LRU cache before and after each test."""
    load_study_index.cache_clear()
    yield
    load_study_index.cache_clear()


@pytest.fixture(autouse=True)
def _patch_zone_guard(tmp_path: Path):
    """Patch zone-guard markers so tmp_path/output/ is accepted."""
    import scripts.security.zone_guard as zg

    output_marker = str((tmp_path / "output").resolve())
    orig_output = zg._OUTPUT_MARKER
    zg._OUTPUT_MARKER = output_marker
    yield
    zg._OUTPUT_MARKER = orig_output


# ---------------------------------------------------------------------------
# Tests: EvidenceChunk
# ---------------------------------------------------------------------------


class TestEvidenceChunk:
    """Tests for the EvidenceChunk data model."""

    def test_creation(self) -> None:
        chunk = EvidenceChunk(
            chunk_id="c1",
            text="Hello",
            score=0.95,
            source_file="f.jsonl",
            source_type="dataset",
            record_index=0,
            chunk_seq=0,
            doc_id="P001",
        )
        assert chunk.chunk_id == "c1"
        assert chunk.score == 0.95
        assert chunk.source_type == "dataset"

    def test_frozen(self) -> None:
        chunk = EvidenceChunk("c1", "text", 0.9, "f", "t", 0, 0, "d")
        with pytest.raises(AttributeError):
            chunk.text = "new"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Tests: EvidenceBlock
# ---------------------------------------------------------------------------


class TestEvidenceBlock:
    """Tests for the EvidenceBlock data model."""

    def test_texts_property(self) -> None:
        block = EvidenceBlock(
            chunks=(
                EvidenceChunk("c1", "Alpha", 0.9, "", "", 0, 0, ""),
                EvidenceChunk("c2", "Beta", 0.8, "", "", 0, 0, ""),
            ),
            query="test",
        )
        assert block.texts == ["Alpha", "Beta"]

    def test_to_prompt_block(self) -> None:
        block = EvidenceBlock(
            chunks=(
                EvidenceChunk("c1", "Alpha text", 0.9, "f1.jsonl", "dataset", 0, 0, ""),
                EvidenceChunk("c2", "Beta text", 0.8, "f2.jsonl", "pdf", 0, 0, ""),
            ),
            query="test",
        )
        # Default (clean) format uses [chunk_id] — source_label (file)
        prompt = block.to_prompt_block()
        assert "[c1]" in prompt
        assert "[c2]" in prompt
        assert "Alpha text" in prompt
        assert "Beta text" in prompt
        assert "Dataset" in prompt  # source_type title-cased
        assert "Pdf" in prompt

        # Verbose format uses [chunk_id=...] with score
        verbose_prompt = block.to_prompt_block(verbose=True)
        assert "[chunk_id=c1]" in verbose_prompt
        assert "source=f1.jsonl" in verbose_prompt
        assert "type=pdf" in verbose_prompt

    def test_empty_block(self) -> None:
        block = EvidenceBlock(chunks=(), query="test")
        assert block.texts == []
        assert block.to_prompt_block() == ""


# ---------------------------------------------------------------------------
# Tests: load_study_index
# ---------------------------------------------------------------------------


class TestLoadStudyIndex:
    """Tests for index loading and caching."""

    def test_loads_index(self, index_dir: Path) -> None:
        study_idx = load_study_index(str(index_dir))
        assert isinstance(study_idx, StudyIndex)
        assert len(study_idx) == 3
        assert study_idx.model_name == "mock-model"

    def test_caches_result(self, index_dir: Path) -> None:
        idx1 = load_study_index(str(index_dir))
        idx2 = load_study_index(str(index_dir))
        assert idx1 is idx2

    def test_missing_index_raises(self, tmp_path: Path) -> None:
        empty_dir = tmp_path / "output" / "empty" / "index"
        empty_dir.mkdir(parents=True)
        with pytest.raises(FileNotFoundError):
            load_study_index(str(empty_dir))


# ---------------------------------------------------------------------------
# Tests: retrieve_evidence
# ---------------------------------------------------------------------------


class TestRetrieveEvidence:
    """Tests for the main retrieval function."""

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_returns_evidence_block(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("What is enrollment?", index_dir, top_k=3, score_threshold=-1.0)

        assert isinstance(result, EvidenceBlock)
        assert len(result.chunks) == 3
        assert result.query == "What is enrollment?"

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_chunk_metadata_preserved(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=3, score_threshold=-1.0)

        chunk_ids = {chunk.chunk_id for chunk in result.chunks}
        assert chunk_ids == {"abc123", "def456", "ghi789"}
        for chunk in result.chunks:
            assert isinstance(chunk.score, float)
            assert chunk.text

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_top_k_limits_results(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=2)
        assert len(result.chunks) == 2

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_top_k_clamped_to_index_size(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=100, score_threshold=-1.0)
        assert len(result.chunks) == 3

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_score_threshold(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=3, score_threshold=1.0)
        assert len(result.chunks) == 0

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_chunks_ordered_by_score(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=3)
        scores = [chunk.score for chunk in result.chunks]
        assert scores == sorted(scores, reverse=True)

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_empty_index(self, mock_embed, tmp_path: Path) -> None:
        idx_dir = tmp_path / "output" / "empty" / "index"
        idx_dir.mkdir(parents=True, exist_ok=True)

        dim = 384
        index = faiss.IndexFlatIP(dim)
        faiss.write_index(index, str(idx_dir / INDEX_FILENAME))
        map_data = {
            "model_name": "mock-model",
            "dimension": dim,
            "num_vectors": 0,
            "chunks": [],
        }
        (idx_dir / CHUNK_MAP_FILENAME).write_text(json.dumps(map_data), encoding="utf-8")

        result = retrieve_evidence("query", idx_dir, top_k=5)
        assert len(result.chunks) == 0
        assert result.query == "query"
        mock_embed.assert_not_called()

    def test_missing_index_raises(self, tmp_path: Path) -> None:
        missing_dir = tmp_path / "output" / "missing" / "index"
        missing_dir.mkdir(parents=True)
        with pytest.raises(FileNotFoundError):
            retrieve_evidence("query", missing_dir)

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_model_name_override(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        retrieve_evidence("query", index_dir, model_name="custom-model")
        mock_embed.assert_called_once_with("query", "custom-model")

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_uses_index_model_name(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        retrieve_evidence("query", index_dir)
        mock_embed.assert_called_once_with("query", "mock-model")

    def test_invalid_query_raises(self, index_dir: Path) -> None:
        with pytest.raises(EvidenceRetrieverError, match="query must be a non-empty string"):
            retrieve_evidence("", index_dir)

    def test_invalid_top_k_raises(self, index_dir: Path) -> None:
        with pytest.raises(EvidenceRetrieverError, match="top_k must be a positive integer"):
            retrieve_evidence("query", index_dir, top_k=0)

    def test_invalid_score_threshold_raises(self, index_dir: Path) -> None:
        with pytest.raises(EvidenceRetrieverError, match="score_threshold must be numeric"):
            retrieve_evidence("query", index_dir, score_threshold="bad")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Tests: Zone guard enforcement
# ---------------------------------------------------------------------------


class TestZoneGuards:
    """Verify zone guards block raw and keyvault paths and enforce output zone."""

    def test_rejects_raw_path(self, tmp_path: Path) -> None:
        import scripts.security.zone_guard as zg

        raw_dir = tmp_path / "data" / "raw" / "study" / "index"
        raw_dir.mkdir(parents=True)
        raw_marker = str((tmp_path / "data" / "raw").resolve())
        output_marker = str((tmp_path / "output").resolve())

        with (
            patch.object(zg, "_RAW_MARKER", raw_marker),
            patch.object(zg, "_OUTPUT_MARKER", output_marker),
            pytest.raises(zg.ZoneViolationError),
        ):
            retrieve_evidence("query", raw_dir)

    def test_rejects_keyvault_path(self, tmp_path: Path) -> None:
        import scripts.security.zone_guard as zg

        kv_dir = tmp_path / "output" / "study" / "keyvault"
        kv_dir.mkdir(parents=True)
        kv_marker = str(kv_dir.resolve())
        output_marker = str((tmp_path / "output").resolve())

        with (
            patch.object(zg, "_KEYVAULT_MARKER", kv_marker),
            patch.object(zg, "_OUTPUT_MARKER", output_marker),
            pytest.raises(zg.ZoneViolationError),
        ):
            retrieve_evidence("query", kv_dir)

    def test_rejects_non_output_path(self, tmp_path: Path) -> None:
        import scripts.security.zone_guard as zg

        idx_dir = tmp_path / "somewhere" / "else" / "index"
        idx_dir.mkdir(parents=True)
        output_marker = str((tmp_path / "output").resolve())

        with (
            patch.object(zg, "_OUTPUT_MARKER", output_marker),
            pytest.raises(zg.ZoneViolationError),
        ):
            retrieve_evidence("query", idx_dir)


# ---------------------------------------------------------------------------
# Tests: Integration with prompt construction
# ---------------------------------------------------------------------------


class TestQueryPipelineIntegration:
    """Verify retrieval output matches downstream prompt expectations."""

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_evidence_block_to_prompt(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("What is enrollment?", index_dir, top_k=2)
        prompt = result.to_prompt_block()

        for chunk in result.chunks:
            assert f"[{chunk.chunk_id}]" in prompt
            assert chunk.chunk_id in prompt
            assert chunk.text in prompt

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_evidence_chunk_ids_are_valid(self, mock_embed, index_dir: Path) -> None:
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=3)
        valid_ids = {"abc123", "def456", "ghi789"}
        for chunk in result.chunks:
            assert chunk.chunk_id in valid_ids
