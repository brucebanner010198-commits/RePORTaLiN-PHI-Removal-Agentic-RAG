"""Tests for scripts/rag/evidence_retriever.py — Phase 11 retrieval pipeline.

Tests cover:
- retrieve_evidence: end-to-end retrieval from a FAISS index
- load_study_index: loading and caching
- EvidenceBlock: data model and prompt formatting
- EvidenceChunk: data model
- Zone guard enforcement on index paths
- Edge cases: empty index, top_k clamping, score threshold
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import faiss
import numpy as np
import pytest

from scripts.rag.evidence_retriever import (
    EvidenceBlock,
    EvidenceChunk,
    load_study_index,
    retrieve_evidence,
)
from scripts.vector_db.embedder import (
    CHUNK_MAP_FILENAME,
    INDEX_FILENAME,
    ChunkMeta,
    StudyIndex,
)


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
    """Build a small test FAISS index in *index_dir* with random embeddings."""
    chunks = chunks or SAMPLE_CHUNKS
    n = len(chunks)

    # Generate random normalized embeddings
    rng = np.random.default_rng(42)
    embeddings = rng.standard_normal((n, dim)).astype(np.float32)
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    embeddings = embeddings / norms  # L2-normalize

    # Build FAISS index
    index = faiss.IndexFlatIP(dim)
    index.add(embeddings)

    # Persist
    index_dir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(index_dir / INDEX_FILENAME))

    map_data = {
        "model_name": "mock-model",
        "dimension": dim,
        "num_vectors": n,
        "chunks": chunks,
    }
    with open(index_dir / CHUNK_MAP_FILENAME, "w") as fh:
        json.dump(map_data, fh)

    return index_dir


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def index_dir(tmp_path: Path) -> Path:
    """Build a test FAISS index and return its directory."""
    idx_dir = tmp_path / "output" / "TestStudy" / "index"
    _build_test_index(idx_dir)
    return idx_dir


@pytest.fixture(autouse=True)
def _clear_index_cache():
    """Clear the lru_cache before each test so tests are independent."""
    load_study_index.cache_clear()
    yield
    load_study_index.cache_clear()


# ---------------------------------------------------------------------------
# Tests: EvidenceChunk
# ---------------------------------------------------------------------------


class TestEvidenceChunk:
    """Tests for the EvidenceChunk data model."""

    def test_creation(self):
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

    def test_frozen(self):
        chunk = EvidenceChunk("c1", "text", 0.9, "f", "t", 0, 0, "d")
        with pytest.raises(AttributeError):
            chunk.text = "new"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Tests: EvidenceBlock
# ---------------------------------------------------------------------------


class TestEvidenceBlock:
    """Tests for the EvidenceBlock data model."""

    def test_texts_property(self):
        block = EvidenceBlock(
            chunks=(
                EvidenceChunk("c1", "Alpha", 0.9, "", "", 0, 0, ""),
                EvidenceChunk("c2", "Beta", 0.8, "", "", 0, 0, ""),
            ),
            query="test",
        )
        assert block.texts == ["Alpha", "Beta"]

    def test_to_prompt_block(self):
        block = EvidenceBlock(
            chunks=(
                EvidenceChunk("c1", "Alpha text", 0.9, "f1.jsonl", "dataset", 0, 0, ""),
                EvidenceChunk("c2", "Beta text", 0.8, "f2.jsonl", "pdf", 0, 0, ""),
            ),
            query="test",
        )
        prompt = block.to_prompt_block()
        assert "[1] (chunk_id=c1" in prompt
        assert "[2] (chunk_id=c2" in prompt
        assert "Alpha text" in prompt
        assert "Beta text" in prompt
        assert "source=f1.jsonl" in prompt
        assert "type=pdf" in prompt

    def test_empty_block(self):
        block = EvidenceBlock(chunks=(), query="test")
        assert block.texts == []
        assert block.to_prompt_block() == ""


# ---------------------------------------------------------------------------
# Tests: load_study_index
# ---------------------------------------------------------------------------


class TestLoadStudyIndex:
    """Tests for index loading and caching."""

    def test_loads_index(self, index_dir: Path):
        study_idx = load_study_index(str(index_dir))
        assert isinstance(study_idx, StudyIndex)
        assert len(study_idx) == 3
        assert study_idx.model_name == "mock-model"

    def test_caches_result(self, index_dir: Path):
        idx1 = load_study_index(str(index_dir))
        idx2 = load_study_index(str(index_dir))
        assert idx1 is idx2  # same object from cache

    def test_missing_index_raises(self, tmp_path: Path):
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
    def test_returns_evidence_block(self, mock_embed, index_dir: Path):
        """Basic retrieval returns an EvidenceBlock with chunks."""
        # Return a random query vector (normalized)
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        # score_threshold=-1 to include chunks with negative inner product
        result = retrieve_evidence(
            "What is enrollment?", index_dir, top_k=3, score_threshold=-1.0
        )

        assert isinstance(result, EvidenceBlock)
        assert len(result.chunks) == 3
        assert result.query == "What is enrollment?"

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_chunk_metadata_preserved(self, mock_embed, index_dir: Path):
        """Retrieved chunks preserve metadata from the index."""
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=3, score_threshold=-1.0)

        chunk_ids = {c.chunk_id for c in result.chunks}
        assert chunk_ids == {"abc123", "def456", "ghi789"}
        # All chunks have scores
        for chunk in result.chunks:
            assert isinstance(chunk.score, float)
            assert chunk.text  # non-empty

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_top_k_limits_results(self, mock_embed, index_dir: Path):
        """top_k limits the number of returned chunks."""
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=2)
        assert len(result.chunks) == 2

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_top_k_clamped_to_index_size(self, mock_embed, index_dir: Path):
        """top_k larger than index size returns all chunks."""
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=100, score_threshold=-1.0)
        assert len(result.chunks) == 3  # only 3 in the index

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_score_threshold(self, mock_embed, index_dir: Path):
        """score_threshold filters out low-scoring chunks."""
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        # With threshold=1.0, cosine scores of random vectors should all be < 1.0
        result = retrieve_evidence("query", index_dir, top_k=3, score_threshold=1.0)
        assert len(result.chunks) == 0

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_chunks_ordered_by_score(self, mock_embed, index_dir: Path):
        """Returned chunks are in descending order of score (FAISS default)."""
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=3)
        scores = [c.score for c in result.chunks]
        assert scores == sorted(scores, reverse=True)

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_empty_index(self, mock_embed, tmp_path: Path):
        """Empty index returns an EvidenceBlock with no chunks."""
        idx_dir = tmp_path / "output" / "empty" / "index"
        idx_dir.mkdir(parents=True, exist_ok=True)

        # Build a genuinely empty FAISS index (0 vectors)
        dim = 384
        index = faiss.IndexFlatIP(dim)
        faiss.write_index(index, str(idx_dir / INDEX_FILENAME))
        map_data = {
            "model_name": "mock-model",
            "dimension": dim,
            "num_vectors": 0,
            "chunks": [],
        }
        with open(idx_dir / CHUNK_MAP_FILENAME, "w") as fh:
            json.dump(map_data, fh)

        # _embed_query should NOT be called because the empty index triggers early return
        result = retrieve_evidence("query", idx_dir, top_k=5)
        assert len(result.chunks) == 0
        assert result.query == "query"
        mock_embed.assert_not_called()

    def test_missing_index_raises(self, tmp_path: Path):
        """Missing index directory raises FileNotFoundError."""
        missing_dir = tmp_path / "output" / "missing" / "index"
        missing_dir.mkdir(parents=True)
        with pytest.raises(FileNotFoundError):
            retrieve_evidence("query", missing_dir)

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_model_name_override(self, mock_embed, index_dir: Path):
        """model_name kwarg is passed to _embed_query."""
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        retrieve_evidence("query", index_dir, model_name="custom-model")
        mock_embed.assert_called_once_with("query", "custom-model")

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_uses_index_model_name(self, mock_embed, index_dir: Path):
        """When no model_name override, uses the model name from the index metadata."""
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        retrieve_evidence("query", index_dir)
        # Index was built with model_name="mock-model"
        mock_embed.assert_called_once_with("query", "mock-model")


# ---------------------------------------------------------------------------
# Tests: Zone guard enforcement
# ---------------------------------------------------------------------------


class TestZoneGuards:
    """Verify zone guards block raw and keyvault paths."""

    def test_rejects_raw_path(self, tmp_path: Path):
        import scripts.security.zone_guard as zg

        raw_dir = tmp_path / "data" / "raw" / "study" / "index"
        raw_dir.mkdir(parents=True)
        raw_marker = str((tmp_path / "data" / "raw").resolve())

        with patch.object(zg, "_RAW_MARKER", raw_marker):
            with pytest.raises(zg.ZoneViolationError):
                retrieve_evidence("query", raw_dir)

    def test_rejects_keyvault_path(self, tmp_path: Path):
        import scripts.security.zone_guard as zg

        kv_dir = tmp_path / "output" / "study" / "keyvault"
        kv_dir.mkdir(parents=True)
        kv_marker = str((tmp_path / "output" / "study" / "keyvault").resolve())

        with patch.object(zg, "_KEYVAULT_MARKER", kv_marker):
            with pytest.raises(zg.ZoneViolationError):
                retrieve_evidence("query", kv_dir)


# ---------------------------------------------------------------------------
# Tests: Integration with query pipeline
# ---------------------------------------------------------------------------


class TestQueryPipelineIntegration:
    """Verify retrieve_evidence integrates with the query pipeline contract."""

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_evidence_block_to_prompt(self, mock_embed, index_dir: Path):
        """EvidenceBlock.to_prompt_block() produces the expected format."""
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("What is enrollment?", index_dir, top_k=2)
        prompt = result.to_prompt_block()

        assert "[1]" in prompt
        assert "[2]" in prompt
        # Prompt should contain chunk_id references
        for chunk in result.chunks:
            assert chunk.chunk_id in prompt

    @patch("scripts.rag.evidence_retriever._embed_query")
    def test_evidence_chunk_ids_are_valid(self, mock_embed, index_dir: Path):
        """All chunk_ids in evidence are from the original index."""
        rng = np.random.default_rng(99)
        qvec = rng.standard_normal((1, 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec)
        mock_embed.return_value = qvec

        result = retrieve_evidence("query", index_dir, top_k=3)
        valid_ids = {"abc123", "def456", "ghi789"}
        for chunk in result.chunks:
            assert chunk.chunk_id in valid_ids
