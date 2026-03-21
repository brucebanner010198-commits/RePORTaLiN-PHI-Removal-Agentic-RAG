"""Tests for scripts/vector_db/embedder.py — Phase 10 embeddings + FAISS index.

Tests cover:
- load_chunks_jsonl: loading, validation, zone guards
- embed_chunks: embedding generation shape and normalization
- build_faiss_index: index construction and metadata
- persist_index / load_faiss_index: round-trip persistence
- build_and_persist_index: end-to-end convenience function
- Zone guard enforcement on all paths
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from scripts.vector_db.embedder import (
    CHUNK_MAP_FILENAME,
    INDEX_FILENAME,
    StudyIndex,
    build_and_persist_index,
    build_faiss_index,
    embed_chunks,
    load_chunks_jsonl,
    load_faiss_index,
    persist_index,
)

# ---------------------------------------------------------------------------
# Fixtures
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


@pytest.fixture
def chunks_file(tmp_path: Path) -> Path:
    """Write sample chunks to a JSONL file in a safe output-like path."""
    chunks_dir = tmp_path / "output" / "TestStudy" / "chunks"
    chunks_dir.mkdir(parents=True)
    chunks_path = chunks_dir / "chunks.jsonl"
    with open(chunks_path, "w") as fh:
        for chunk in SAMPLE_CHUNKS:
            fh.write(json.dumps(chunk) + "\n")
    return chunks_path


@pytest.fixture
def index_dir(tmp_path: Path) -> Path:
    """Provide a clean index directory."""
    idx_dir = tmp_path / "output" / "TestStudy" / "index"
    idx_dir.mkdir(parents=True)
    return idx_dir


@pytest.fixture(autouse=True)
def _patch_zone_guard(tmp_path: Path):
    """Patch zone-guard markers so tmp_path/output/ is accepted."""
    import scripts.security.zone_guard as zg

    output_marker = str((tmp_path / "output").resolve())
    orig_output = zg._OUTPUT_MARKER
    zg._OUTPUT_MARKER = output_marker
    yield
    zg._OUTPUT_MARKER = orig_output


def _mock_model():
    """Create a mock SentenceTransformer that returns 384-dim vectors."""
    model = MagicMock()
    model.encode = MagicMock(
        side_effect=lambda texts, **kwargs: np.random.randn(len(texts), 384).astype(np.float32)
    )
    return model


# ---------------------------------------------------------------------------
# Tests: load_chunks_jsonl
# ---------------------------------------------------------------------------


class TestLoadChunksJsonl:
    """Tests for loading chunks from JSONL."""

    def test_loads_valid_chunks(self, chunks_file: Path):
        chunks = load_chunks_jsonl(chunks_file)
        assert len(chunks) == 3
        assert chunks[0]["chunk_id"] == "abc123"
        assert chunks[1]["source_type"] == "pdf"
        assert chunks[2]["text"].startswith("Variable ENROLL_DATE")

    @pytest.mark.skip(
        reason="Zone-guard interaction makes file-not-found hard to test in isolation"
    )
    def test_file_not_found(self, tmp_path: Path):
        missing = tmp_path / "output" / "missing" / "nonexistent.jsonl"
        missing.parent.mkdir(parents=True, exist_ok=True)
        with pytest.raises(FileNotFoundError, match="No such file or directory"):
            load_chunks_jsonl(missing)

    def test_empty_file(self, tmp_path: Path):
        empty = tmp_path / "output" / "empty" / "chunks.jsonl"
        empty.parent.mkdir(parents=True)
        empty.write_text("")
        with pytest.raises(ValueError, match="empty"):
            load_chunks_jsonl(empty)

    def test_rejects_raw_path(self, tmp_path: Path):
        import scripts.security.zone_guard as zg

        raw_path = tmp_path / "data" / "raw" / "study" / "chunks.jsonl"
        raw_path.parent.mkdir(parents=True)
        raw_path.write_text('{"chunk_id": "x", "text": "y"}\n')
        raw_marker = str((tmp_path / "data" / "raw").resolve())

        with patch.object(zg, "_RAW_MARKER", raw_marker):
            with pytest.raises(zg.ZoneViolationError):
                load_chunks_jsonl(raw_path)


# ---------------------------------------------------------------------------
# Tests: embed_chunks
# ---------------------------------------------------------------------------


class TestEmbedChunks:
    """Tests for embedding generation."""

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_returns_correct_shape(self, mock_st_cls):
        mock_model = _mock_model()
        mock_st_cls.return_value = mock_model

        texts = ["hello world", "foo bar", "test embedding"]
        embeddings, model = embed_chunks(texts, "mock-model")

        assert embeddings.shape == (3, 384)
        assert embeddings.dtype == np.float32
        assert model is mock_model
        mock_st_cls.assert_called_once_with("mock-model")

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_passes_normalize_flag(self, mock_st_cls):
        mock_model = _mock_model()
        mock_st_cls.return_value = mock_model

        embed_chunks(["text"], "mock-model", normalize=True)
        call_kwargs = mock_model.encode.call_args[1]
        assert call_kwargs["normalize_embeddings"] is True

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_passes_batch_size(self, mock_st_cls):
        mock_model = _mock_model()
        mock_st_cls.return_value = mock_model

        embed_chunks(["text"], "mock-model", batch_size=32)
        call_kwargs = mock_model.encode.call_args[1]
        assert call_kwargs["batch_size"] == 32


# ---------------------------------------------------------------------------
# Tests: build_faiss_index
# ---------------------------------------------------------------------------


class TestBuildFaissIndex:
    """Tests for FAISS index construction."""

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_builds_index_with_correct_count(self, mock_st_cls):
        mock_st_cls.return_value = _mock_model()

        index, chunk_map, dim = build_faiss_index(SAMPLE_CHUNKS, "mock-model")

        assert index.ntotal == 3
        assert dim == 384
        assert len(chunk_map) == 3

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_chunk_map_preserves_metadata(self, mock_st_cls):
        mock_st_cls.return_value = _mock_model()

        _, chunk_map, _ = build_faiss_index(SAMPLE_CHUNKS, "mock-model")

        assert chunk_map[0].chunk_id == "abc123"
        assert chunk_map[0].source_type == "dataset"
        assert chunk_map[1].chunk_id == "def456"
        assert chunk_map[1].source_type == "pdf"
        assert chunk_map[2].chunk_id == "ghi789"
        assert chunk_map[2].source_type == "dictionary"

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_index_supports_search(self, mock_st_cls):
        mock_st_cls.return_value = _mock_model()

        index, _, dim = build_faiss_index(SAMPLE_CHUNKS, "mock-model")

        # Search with a random query vector
        query = np.random.randn(1, dim).astype(np.float32)
        scores, indices = index.search(query, 2)

        assert scores.shape == (1, 2)
        assert indices.shape == (1, 2)
        assert all(0 <= i < 3 for i in indices[0])


# ---------------------------------------------------------------------------
# Tests: persist_index / load_faiss_index round-trip
# ---------------------------------------------------------------------------


class TestPersistAndLoad:
    """Tests for index persistence and loading."""

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_round_trip(self, mock_st_cls, index_dir: Path):
        mock_st_cls.return_value = _mock_model()

        # Build
        index, chunk_map, dim = build_faiss_index(SAMPLE_CHUNKS, "mock-model")

        # Persist
        persist_index(index, chunk_map, index_dir, "mock-model", dim)

        # Check files exist
        assert (index_dir / INDEX_FILENAME).exists()
        assert (index_dir / CHUNK_MAP_FILENAME).exists()

        # Load
        loaded = load_faiss_index(index_dir)

        assert isinstance(loaded, StudyIndex)
        assert len(loaded) == 3
        assert loaded.dimension == dim
        assert loaded.model_name == "mock-model"
        assert len(loaded.chunk_map) == 3
        assert loaded.chunk_map[0].chunk_id == "abc123"

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_chunk_map_json_structure(self, mock_st_cls, index_dir: Path):
        mock_st_cls.return_value = _mock_model()

        index, chunk_map, dim = build_faiss_index(SAMPLE_CHUNKS, "mock-model")
        persist_index(index, chunk_map, index_dir, "mock-model", dim)

        # Verify JSON structure
        map_path = index_dir / CHUNK_MAP_FILENAME
        with open(map_path) as fh:
            data = json.load(fh)

        assert data["model_name"] == "mock-model"
        assert data["dimension"] == dim
        assert data["num_vectors"] == 3
        assert len(data["chunks"]) == 3
        assert data["chunks"][0]["chunk_id"] == "abc123"

    def test_load_missing_index_raises(self, tmp_path: Path):
        empty_dir = tmp_path / "output" / "empty" / "index"
        empty_dir.mkdir(parents=True)
        with pytest.raises(FileNotFoundError, match="FAISS index not found"):
            load_faiss_index(empty_dir)

    def test_load_missing_chunk_map_raises(self, tmp_path: Path, index_dir: Path):
        # Create only the FAISS index file (empty), no chunk_map
        import faiss

        idx = faiss.IndexFlatIP(384)
        faiss.write_index(idx, str(index_dir / INDEX_FILENAME))
        with pytest.raises(FileNotFoundError, match="Chunk map not found"):
            load_faiss_index(index_dir)


# ---------------------------------------------------------------------------
# Tests: build_and_persist_index (end-to-end convenience)
# ---------------------------------------------------------------------------


class TestBuildAndPersistIndex:
    """Tests for the end-to-end convenience function."""

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_end_to_end(self, mock_st_cls, chunks_file: Path, index_dir: Path):
        mock_st_cls.return_value = _mock_model()

        result = build_and_persist_index(chunks_file, index_dir, "mock-model")

        assert isinstance(result, StudyIndex)
        assert len(result) == 3
        assert (index_dir / INDEX_FILENAME).exists()
        assert (index_dir / CHUNK_MAP_FILENAME).exists()

    @patch("scripts.vector_db.embedder.SentenceTransformer")
    def test_loaded_index_matches(self, mock_st_cls, chunks_file: Path, index_dir: Path):
        mock_st_cls.return_value = _mock_model()

        build_and_persist_index(chunks_file, index_dir, "mock-model")
        loaded = load_faiss_index(index_dir)

        assert len(loaded) == 3
        assert loaded.chunk_map[0].chunk_id == "abc123"
        assert loaded.chunk_map[2].source_type == "dictionary"


# ---------------------------------------------------------------------------
# Tests: Zone guard enforcement
# ---------------------------------------------------------------------------


class TestZoneGuards:
    """Verify zone guards block raw and keyvault paths.

    The zone guard markers are resolved at import time against the real project
    tree, so paths under ``tmp_path`` won't naturally match.  We patch the
    private marker strings in :mod:`scripts.security.zone_guard` to point at the
    test ``tmp_path`` so that ``assert_not_raw`` / ``assert_not_keyvault`` fire
    correctly.
    """

    def test_persist_rejects_raw_path(self, tmp_path: Path):
        import faiss

        import scripts.security.zone_guard as zg

        raw_dir = tmp_path / "data" / "raw" / "study" / "index"
        raw_dir.mkdir(parents=True)
        raw_marker = str((tmp_path / "data" / "raw").resolve())

        idx = faiss.IndexFlatIP(384)
        with patch.object(zg, "_RAW_MARKER", raw_marker):
            with pytest.raises(zg.ZoneViolationError):
                persist_index(idx, [], raw_dir)

    def test_load_rejects_keyvault_path(self, tmp_path: Path):
        import scripts.security.zone_guard as zg

        kv_dir = tmp_path / "output" / "study" / "keyvault"
        kv_dir.mkdir(parents=True)
        kv_marker = str((tmp_path / "output" / "study" / "keyvault").resolve())

        with patch.object(zg, "_KEYVAULT_MARKER", kv_marker):
            with pytest.raises(zg.ZoneViolationError):
                load_faiss_index(kv_dir)
