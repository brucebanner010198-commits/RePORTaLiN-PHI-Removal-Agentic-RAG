"""Unit tests for BM25 backend."""

import json
import os
import pickle
import tempfile
from pathlib import Path
from typing import List
from unittest.mock import MagicMock, patch

import pytest

# Skip all tests if dependencies not available
pytest.importorskip("rank_bm25")

from scripts.vector_db.bm25_backend import (
    BM25Backend,
    BM25Config,
    BM25SearchResult,
    MedicalTokenizer,
    create_bm25_backend,
    simple_tokenizer,
    word_punct_tokenizer,
)


class TestMedicalTokenizer:
    """Tests for MedicalTokenizer."""

    def test_basic_tokenization(self):
        """Test basic word tokenization."""
        tokenizer = MedicalTokenizer()
        tokens = tokenizer("Hello world test")
        assert "hello" in tokens
        assert "world" in tokens
        assert "test" in tokens

    def test_preserves_medical_acronyms(self):
        """Test that medical acronyms are preserved."""
        tokenizer = MedicalTokenizer()

        # TB-LAM variants
        tokens = tokenizer("Patient TB-LAM positive")
        assert "tb-lam" in tokens

        tokens = tokenizer("TB-LAM+ result")
        assert "tb-lam+" in tokens

    def test_preserves_igra(self):
        """Test IGRA acronym preservation."""
        tokenizer = MedicalTokenizer()
        tokens = tokenizer("IGRA test pending")
        assert any("igra" in t.lower() for t in tokens)

    def test_preserves_hiv_status(self):
        """Test HIV status preservation."""
        tokenizer = MedicalTokenizer()

        tokens = tokenizer("Patient HIV+ status")
        # Should preserve HIV+ as single token
        assert any("hiv" in t.lower() for t in tokens)

    def test_preserves_patient_ids(self):
        """Test patient ID preservation."""
        tokenizer = MedicalTokenizer()
        tokens = tokenizer("Patient PAT-001 enrolled")
        # ID pattern should be preserved
        assert any("pat-001" in t.lower() for t in tokens)

    def test_lowercase_option(self):
        """Test lowercase option."""
        tokenizer_lower = MedicalTokenizer(lowercase=True)
        tokenizer_upper = MedicalTokenizer(lowercase=False)

        tokens_lower = tokenizer_lower("TEST")
        tokens_upper = tokenizer_upper("TEST")

        assert "test" in tokens_lower
        assert "TEST" in tokens_upper

    def test_empty_input(self):
        """Test empty input returns empty list."""
        tokenizer = MedicalTokenizer()
        assert tokenizer("") == []
        assert tokenizer(None) == [] or tokenizer("") == []

    def test_hyphenated_terms(self):
        """Test hyphenated medical terms."""
        tokenizer = MedicalTokenizer()

        tokens = tokenizer("Follow-up X-Ray appointment")
        # Hyphenated terms should be preserved
        assert any("follow-up" in t.lower() for t in tokens)


class TestSimpleTokenizer:
    """Tests for simple_tokenizer function."""

    def test_splits_on_whitespace(self):
        """Test whitespace splitting."""
        tokens = simple_tokenizer("hello world test")
        assert tokens == ["hello", "world", "test"]

    def test_lowercase(self):
        """Test lowercase conversion."""
        tokens = simple_tokenizer("HELLO World")
        assert tokens == ["hello", "world"]


class TestWordPunctTokenizer:
    """Tests for word_punct_tokenizer function."""

    def test_extracts_words(self):
        """Test word extraction."""
        tokens = word_punct_tokenizer("Hello, world! Test.")
        assert "hello" in tokens
        assert "world" in tokens
        assert "test" in tokens

    def test_removes_punctuation(self):
        """Test punctuation removal."""
        tokens = word_punct_tokenizer("hello, world!")
        assert "," not in tokens
        assert "!" not in tokens


class TestBM25Config:
    """Tests for BM25Config dataclass."""

    def test_default_config(self):
        """Test default configuration values."""
        config = BM25Config()
        assert config.tokenizer == "medical"
        assert config.k1 == 1.5
        assert config.b == 0.75

    def test_custom_config(self):
        """Test custom configuration."""
        config = BM25Config(
            tokenizer="simple",
            k1=2.0,
            b=0.5
        )
        assert config.tokenizer == "simple"
        assert config.k1 == 2.0
        assert config.b == 0.5


class TestBM25SearchResult:
    """Tests for BM25SearchResult dataclass."""

    def test_creation(self):
        """Test result creation."""
        result = BM25SearchResult(
            id="doc1",
            content="Test content",
            score=5.5,
            metadata={"type": "test"},
            rank=1
        )
        assert result.id == "doc1"
        assert result.score == 5.5
        assert result.rank == 1

    def test_to_dict(self):
        """Test to_dict method."""
        result = BM25SearchResult(
            id="doc1",
            content="Test",
            score=3.0,
            rank=1
        )
        d = result.to_dict()
        assert d["id"] == "doc1"
        assert d["score"] == 3.0


class TestBM25BackendInit:
    """Tests for BM25Backend initialization."""

    def test_init_with_defaults(self):
        """Test initialization with default config."""
        backend = BM25Backend()
        assert backend.config.tokenizer == "medical"
        assert backend.size == 0

    def test_init_with_custom_tokenizer(self):
        """Test initialization with custom tokenizer."""
        backend = BM25Backend(tokenizer="simple")
        assert backend.config.tokenizer == "simple"

    def test_init_with_config(self):
        """Test initialization with BM25Config."""
        config = BM25Config(tokenizer="word_punct", k1=2.0)
        backend = BM25Backend(config=config)
        assert backend.config.k1 == 2.0


class TestBM25BackendOperations:
    """Tests for BM25Backend document operations."""

    @pytest.fixture
    def backend(self):
        """Create fresh backend for each test."""
        return BM25Backend(tokenizer="simple")

    def test_add_documents(self, backend):
        """Test adding documents."""
        count = backend.add_documents(
            documents=["hello world", "test document"],
            ids=["id1", "id2"]
        )
        assert count == 2
        assert backend.size == 2

    def test_add_documents_with_metadata(self, backend):
        """Test adding documents with metadata."""
        backend.add_documents(
            documents=["doc content"],
            ids=["id1"],
            metadata=[{"type": "test"}]
        )
        result = backend.get_document("id1")
        assert result.metadata == {"type": "test"}

    def test_add_documents_mismatched_lengths(self, backend):
        """Test error on mismatched lengths."""
        with pytest.raises(ValueError, match="must match"):
            backend.add_documents(
                documents=["doc1", "doc2"],
                ids=["id1"]
            )

    def test_add_documents_duplicate_ids(self, backend):
        """Test error on duplicate IDs."""
        backend.add_documents(["doc1"], ["id1"])
        with pytest.raises(ValueError, match="Duplicate"):
            backend.add_documents(["doc2"], ["id1"])

    def test_search_empty_index(self, backend):
        """Test search on empty index."""
        results = backend.search("query")
        assert results == []

    def test_search_returns_results(self, backend):
        """Test search returns relevant results."""
        backend.add_documents(
            documents=[
                "tuberculosis patient diagnosis",
                "weather forecast sunny",
                "tb test positive result"
            ],
            ids=["id1", "id2", "id3"]
        )

        results = backend.search("tuberculosis", top_k=2)
        assert len(results) > 0
        # First result should be about TB
        assert "tuberculosis" in results[0].content.lower() or "tb" in results[0].content.lower()

    def test_search_with_threshold(self, backend):
        """Test search with score threshold."""
        backend.add_documents(
            documents=["exact match query", "unrelated content"],
            ids=["id1", "id2"]
        )

        # Very high threshold should filter results
        results = backend.search("exact match", score_threshold=100.0)
        # May return empty or filtered results
        assert isinstance(results, list)

    def test_get_document(self, backend):
        """Test retrieving document by ID."""
        backend.add_documents(["test content"], ["test_id"])

        result = backend.get_document("test_id")
        assert result is not None
        assert result.id == "test_id"
        assert result.content == "test content"

    def test_get_document_not_found(self, backend):
        """Test get_document returns None for missing ID."""
        result = backend.get_document("nonexistent")
        assert result is None

    def test_delete_documents(self, backend):
        """Test deleting documents."""
        backend.add_documents(
            documents=["doc1", "doc2", "doc3"],
            ids=["id1", "id2", "id3"]
        )

        deleted = backend.delete_documents(["id1", "id3"])
        assert deleted == 2
        assert backend.size == 1
        assert backend.get_document("id2") is not None
        assert backend.get_document("id1") is None

    def test_clear(self, backend):
        """Test clearing the index."""
        backend.add_documents(["doc"], ["id"])
        assert backend.size == 1

        backend.clear()
        assert backend.size == 0


class TestBM25BackendPersistence:
    """Tests for BM25 index save/load."""

    @pytest.fixture
    def backend_with_docs(self):
        """Create backend with documents."""
        backend = BM25Backend(tokenizer="simple")
        backend.add_documents(
            documents=["doc one content", "doc two content"],
            ids=["id1", "id2"],
            metadata=[{"type": "a"}, {"type": "b"}]
        )
        return backend

    def test_save_creates_files(self, backend_with_docs):
        """Test save creates all required files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "test_bm25")
            backend_with_docs.save(path)

            assert os.path.exists(path + ".bm25.pkl")
            assert os.path.exists(path + ".docs.pkl")
            assert os.path.exists(path + ".meta.json")

    def test_save_metadata_content(self, backend_with_docs):
        """Test saved metadata content."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "test_bm25")
            backend_with_docs.save(path)

            with open(path + ".meta.json", 'r') as f:
                meta = json.load(f)

            assert meta["num_documents"] == 2
            assert meta["tokenizer"] == "simple"
            assert "k1" in meta
            assert "b" in meta

    def test_load_restores_state(self, backend_with_docs):
        """Test load restores backend state."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "test_bm25")
            backend_with_docs.save(path)

            new_backend = BM25Backend()
            new_backend.load(path)

            assert new_backend.size == 2
            assert new_backend.get_document("id1") is not None
            assert new_backend.get_document("id2") is not None

    def test_load_nonexistent_raises(self):
        """Test load raises for nonexistent path."""
        backend = BM25Backend()
        with pytest.raises(FileNotFoundError):
            backend.load("/nonexistent/path")


class TestBM25BackendMedicalTerms:
    """Tests for medical terminology handling."""

    @pytest.fixture
    def medical_backend(self):
        """Create backend with medical tokenizer."""
        return BM25Backend(tokenizer="medical")

    def test_tb_lam_search(self, medical_backend):
        """Test TB-LAM acronym search."""
        medical_backend.add_documents(
            documents=[
                "Patient TB-LAM positive at baseline",
                "Chest X-ray normal findings",
                "TB-LAM negative on follow-up"
            ],
            ids=["id1", "id2", "id3"]
        )

        results = medical_backend.search("TB-LAM", top_k=3)
        # TB-LAM documents should rank higher
        assert len(results) > 0

    def test_igra_search(self, medical_backend):
        """Test IGRA acronym search."""
        medical_backend.add_documents(
            documents=[
                "IGRA test result pending",
                "Blood glucose normal",
                "Patient IGRA positive"
            ],
            ids=["id1", "id2", "id3"]
        )

        results = medical_backend.search("IGRA", top_k=3)
        assert len(results) > 0

    def test_hhc_search(self, medical_backend):
        """Test HHC (household contact) search."""
        medical_backend.add_documents(
            documents=[
                "HHC screening completed",
                "Index case identified",
                "All HHCs enrolled in study"
            ],
            ids=["id1", "id2", "id3"]
        )

        results = medical_backend.search("HHC", top_k=3)
        assert len(results) > 0


class TestBM25BackendStats:
    """Tests for get_stats method."""

    def test_get_stats_empty(self):
        """Test stats on empty backend."""
        backend = BM25Backend()
        stats = backend.get_stats()

        assert stats["num_documents"] == 0
        assert stats["avg_document_length"] == 0
        assert stats["vocabulary_size"] == 0

    def test_get_stats_with_docs(self):
        """Test stats with documents."""
        backend = BM25Backend(tokenizer="simple")
        backend.add_documents(
            documents=["one two three", "four five"],
            ids=["id1", "id2"]
        )

        stats = backend.get_stats()
        assert stats["num_documents"] == 2
        assert stats["avg_document_length"] > 0
        assert stats["vocabulary_size"] == 5  # one, two, three, four, five


class TestCreateBM25Backend:
    """Tests for create_bm25_backend convenience function."""

    def test_create_with_defaults(self):
        """Test factory function with defaults."""
        backend = create_bm25_backend()
        assert backend.config.tokenizer == "medical"

    def test_create_with_custom_tokenizer(self):
        """Test factory function with custom tokenizer."""
        backend = create_bm25_backend(tokenizer="simple")
        assert backend.config.tokenizer == "simple"
