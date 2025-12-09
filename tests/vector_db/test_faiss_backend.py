"""Unit tests for FAISS backend."""

import json
import os
import pickle
import tempfile
from pathlib import Path
from typing import List
from unittest.mock import MagicMock, patch

import pytest

# Skip all tests if dependencies not available
pytest.importorskip("faiss")
pytest.importorskip("sentence_transformers")

from scripts.vector_db.faiss_backend import (
    FAISSBackend,
    FAISSConfig,
    SearchResult,
    create_faiss_backend,
)


class TestFAISSConfig:
    """Tests for FAISSConfig dataclass."""

    def test_default_config(self):
        """Test default configuration values."""
        config = FAISSConfig()
        assert config.embedding_model == "BAAI/bge-m3"
        assert config.dimension == 1024
        assert config.use_gpu is False
        assert config.normalize_embeddings is True
        assert config.batch_size == 32

    def test_custom_config(self):
        """Test custom configuration."""
        config = FAISSConfig(
            embedding_model="custom-model",
            dimension=512,
            use_gpu=True
        )
        assert config.embedding_model == "custom-model"
        assert config.dimension == 512
        assert config.use_gpu is True


class TestSearchResult:
    """Tests for SearchResult dataclass."""

    def test_search_result_creation(self):
        """Test SearchResult creation."""
        result = SearchResult(
            id="doc1",
            content="Test content",
            score=0.95,
            metadata={"source": "test"},
            rank=1
        )
        assert result.id == "doc1"
        assert result.content == "Test content"
        assert result.score == 0.95
        assert result.metadata == {"source": "test"}
        assert result.rank == 1

    def test_search_result_to_dict(self):
        """Test SearchResult to_dict method."""
        result = SearchResult(
            id="doc1",
            content="Test",
            score=0.9,
            rank=1
        )
        d = result.to_dict()
        assert d["id"] == "doc1"
        assert d["content"] == "Test"
        assert d["score"] == 0.9
        assert d["rank"] == 1
        assert "metadata" in d


class TestFAISSBackendInit:
    """Tests for FAISSBackend initialization."""

    @patch('scripts.vector_db.faiss_backend.SentenceTransformer')
    def test_init_with_defaults(self, mock_st):
        """Test initialization with default config."""
        mock_st.return_value.get_sentence_embedding_dimension.return_value = 1024

        backend = FAISSBackend()
        assert backend.config.embedding_model == "BAAI/bge-m3"
        assert backend.config.dimension == 1024
        assert backend.size == 0

    @patch('scripts.vector_db.faiss_backend.SentenceTransformer')
    def test_init_with_custom_model(self, mock_st):
        """Test initialization with custom embedding model."""
        mock_st.return_value.get_sentence_embedding_dimension.return_value = 384

        backend = FAISSBackend(embedding_model="all-MiniLM-L6-v2", dimension=384)
        assert backend.config.embedding_model == "all-MiniLM-L6-v2"

    @patch('scripts.vector_db.faiss_backend.SentenceTransformer')
    def test_init_with_config(self, mock_st):
        """Test initialization with FAISSConfig."""
        mock_st.return_value.get_sentence_embedding_dimension.return_value = 768

        config = FAISSConfig(
            embedding_model="test-model",
            dimension=768,
            use_gpu=False
        )
        backend = FAISSBackend(config=config)
        assert backend.config.embedding_model == "test-model"
        assert backend.config.dimension == 768


class TestFAISSBackendOperations:
    """Tests for FAISSBackend document operations."""

    @pytest.fixture
    def mock_backend(self):
        """Create a backend with mocked embedder."""
        import numpy as np

        with patch('scripts.vector_db.faiss_backend.SentenceTransformer') as mock_st:
            mock_embedder = MagicMock()
            mock_embedder.get_sentence_embedding_dimension.return_value = 384
            mock_embedder.encode.return_value = np.random.rand(3, 384).astype(np.float32)
            mock_st.return_value = mock_embedder

            backend = FAISSBackend(dimension=384)
            backend._embedder = mock_embedder
            yield backend

    def test_add_documents(self, mock_backend):
        """Test adding documents to index."""
        import numpy as np

        mock_backend._embedder.encode.return_value = np.random.rand(2, 384).astype(np.float32)

        count = mock_backend.add_documents(
            documents=["Doc 1", "Doc 2"],
            ids=["id1", "id2"],
            metadata=[{"type": "a"}, {"type": "b"}]
        )

        assert count == 2
        assert mock_backend.size == 2

    def test_add_documents_mismatched_lengths(self, mock_backend):
        """Test error on mismatched document/ID lengths."""
        with pytest.raises(ValueError, match="must match"):
            mock_backend.add_documents(
                documents=["Doc 1", "Doc 2"],
                ids=["id1"]
            )

    def test_add_documents_duplicate_ids(self, mock_backend):
        """Test error on duplicate IDs."""
        import numpy as np

        mock_backend._embedder.encode.return_value = np.random.rand(2, 384).astype(np.float32)
        mock_backend.add_documents(["Doc 1"], ["id1"])

        mock_backend._embedder.encode.return_value = np.random.rand(1, 384).astype(np.float32)
        with pytest.raises(ValueError, match="Duplicate"):
            mock_backend.add_documents(["Doc 2"], ["id1"])

    def test_search_empty_index(self, mock_backend):
        """Test search on empty index."""
        results = mock_backend.search("query")
        assert results == []

    def test_search_returns_results(self, mock_backend):
        """Test search returns ranked results."""
        import numpy as np

        # Add documents
        mock_backend._embedder.encode.return_value = np.array([
            [1.0] + [0.0] * 383,
            [0.0, 1.0] + [0.0] * 382
        ], dtype=np.float32)
        mock_backend.add_documents(["Doc 1", "Doc 2"], ["id1", "id2"])

        # Search
        mock_backend._embedder.encode.return_value = np.array([[1.0] + [0.0] * 383], dtype=np.float32)
        results = mock_backend.search("query", top_k=2)

        assert len(results) <= 2
        assert all(isinstance(r, SearchResult) for r in results)

    def test_get_document(self, mock_backend):
        """Test retrieving document by ID."""
        import numpy as np

        mock_backend._embedder.encode.return_value = np.random.rand(1, 384).astype(np.float32)
        mock_backend.add_documents(["Test content"], ["test_id"])

        result = mock_backend.get_document("test_id")
        assert result is not None
        assert result.id == "test_id"
        assert result.content == "Test content"

    def test_get_document_not_found(self, mock_backend):
        """Test get_document returns None for missing ID."""
        result = mock_backend.get_document("nonexistent")
        assert result is None

    def test_clear(self, mock_backend):
        """Test clearing the index."""
        import numpy as np

        mock_backend._embedder.encode.return_value = np.random.rand(1, 384).astype(np.float32)
        mock_backend.add_documents(["Doc"], ["id"])
        assert mock_backend.size == 1

        mock_backend.clear()
        assert mock_backend.size == 0


class TestFAISSBackendPersistence:
    """Tests for FAISS index save/load."""

    @pytest.fixture
    def backend_with_docs(self):
        """Create a backend with documents."""
        import numpy as np

        with patch('scripts.vector_db.faiss_backend.SentenceTransformer') as mock_st:
            mock_embedder = MagicMock()
            mock_embedder.get_sentence_embedding_dimension.return_value = 384
            mock_embedder.encode.return_value = np.random.rand(2, 384).astype(np.float32)
            mock_st.return_value = mock_embedder

            backend = FAISSBackend(dimension=384)
            backend._embedder = mock_embedder
            backend.add_documents(
                documents=["Doc 1", "Doc 2"],
                ids=["id1", "id2"],
                metadata=[{"type": "a"}, {"type": "b"}]
            )
            yield backend

    def test_save_creates_files(self, backend_with_docs):
        """Test save creates all required files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "test_index")
            backend_with_docs.save(path)

            assert os.path.exists(path + ".faiss")
            assert os.path.exists(path + ".docs.pkl")
            assert os.path.exists(path + ".meta.json")

    def test_save_metadata_content(self, backend_with_docs):
        """Test saved metadata has correct content."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "test_index")
            backend_with_docs.save(path)

            with open(path + ".meta.json", 'r') as f:
                meta = json.load(f)

            assert meta["num_documents"] == 2
            assert meta["dimension"] == 384
            assert "embedding_model" in meta

    def test_load_restores_state(self, backend_with_docs):
        """Test load restores backend state."""
        import numpy as np

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "test_index")
            backend_with_docs.save(path)

            # Create new backend and load
            with patch('scripts.vector_db.faiss_backend.SentenceTransformer') as mock_st:
                mock_embedder = MagicMock()
                mock_embedder.get_sentence_embedding_dimension.return_value = 384
                mock_st.return_value = mock_embedder

                new_backend = FAISSBackend(dimension=384)
                new_backend.load(path)

                assert new_backend.size == 2
                assert new_backend.get_document("id1") is not None
                assert new_backend.get_document("id2") is not None

    def test_load_nonexistent_raises(self):
        """Test load raises for nonexistent path."""
        with patch('scripts.vector_db.faiss_backend.SentenceTransformer'):
            backend = FAISSBackend(dimension=384)

            with pytest.raises(FileNotFoundError):
                backend.load("/nonexistent/path")


class TestFAISSBackendStats:
    """Tests for get_stats method."""

    def test_get_stats_empty(self):
        """Test stats on empty backend."""
        with patch('scripts.vector_db.faiss_backend.SentenceTransformer') as mock_st:
            mock_st.return_value.get_sentence_embedding_dimension.return_value = 384

            backend = FAISSBackend(dimension=384)
            stats = backend.get_stats()

            assert stats["num_documents"] == 0
            assert stats["dimension"] == 384
            assert "embedding_model" in stats


class TestCreateFaissBackend:
    """Tests for create_faiss_backend convenience function."""

    @patch('scripts.vector_db.faiss_backend.SentenceTransformer')
    def test_create_with_defaults(self, mock_st):
        """Test factory function with defaults."""
        mock_st.return_value.get_sentence_embedding_dimension.return_value = 1024

        backend = create_faiss_backend()
        assert backend.config.embedding_model == "BAAI/bge-m3"
        assert backend.config.use_gpu is False

    @patch('scripts.vector_db.faiss_backend.SentenceTransformer')
    def test_create_with_gpu(self, mock_st):
        """Test factory function with GPU enabled."""
        mock_st.return_value.get_sentence_embedding_dimension.return_value = 1024

        backend = create_faiss_backend(use_gpu=True)
        assert backend.config.use_gpu is True
