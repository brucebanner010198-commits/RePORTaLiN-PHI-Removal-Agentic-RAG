"""Unit tests for Cross-Encoder reranker."""

import pytest
from typing import List
from unittest.mock import MagicMock, patch

# Skip all tests if dependencies not available
pytest.importorskip("sentence_transformers")

from scripts.vector_db.cross_encoder_reranker import (
    CrossEncoderReranker,
    RerankerConfig,
    RerankResult,
    create_reranker,
)


class TestRerankerConfig:
    """Tests for RerankerConfig dataclass."""

    def test_default_config(self):
        """Test default configuration values."""
        config = RerankerConfig()
        assert config.model_name == "BAAI/bge-reranker-v2-m3"
        assert config.max_length == 8192
        assert config.batch_size == 32
        assert config.show_progress is False

    def test_custom_config(self):
        """Test custom configuration."""
        config = RerankerConfig(
            model_name="custom-model",
            max_length=256,
            batch_size=16
        )
        assert config.model_name == "custom-model"
        assert config.max_length == 256
        assert config.batch_size == 16


class TestRerankResult:
    """Tests for RerankResult dataclass."""

    def test_creation(self):
        """Test result creation."""
        result = RerankResult(
            id="doc1",
            content="Test content",
            score=0.95,
            original_rank=3,
            new_rank=1
        )
        assert result.id == "doc1"
        assert result.score == 0.95
        assert result.original_rank == 3
        assert result.new_rank == 1

    def test_to_dict(self):
        """Test to_dict method."""
        result = RerankResult(
            id="doc1",
            content="Test",
            score=0.9,
            original_rank=2,
            new_rank=1
        )
        d = result.to_dict()
        assert d["id"] == "doc1"
        assert d["score"] == 0.9
        assert d["original_rank"] == 2
        assert d["new_rank"] == 1


class TestCrossEncoderRerankerInit:
    """Tests for CrossEncoderReranker initialization."""

    @patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder')
    def test_init_with_defaults(self, mock_ce):
        """Test initialization with default config."""
        reranker = CrossEncoderReranker()
        assert reranker.config.model_name == "BAAI/bge-reranker-v2-m3"

    @patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder')
    def test_init_with_custom_model(self, mock_ce):
        """Test initialization with custom model."""
        reranker = CrossEncoderReranker(model_name="custom-model")
        assert reranker.config.model_name == "custom-model"

    @patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder')
    def test_init_with_preset(self, mock_ce):
        """Test initialization with preset name."""
        reranker = CrossEncoderReranker(model_name="fast")
        assert "MiniLM-L-6" in reranker.config.model_name

        reranker = CrossEncoderReranker(model_name="balanced")
        assert "bge-reranker-v2-m3" in reranker.config.model_name

        reranker = CrossEncoderReranker(model_name="accurate")
        assert "bge-reranker-large" in reranker.config.model_name

        reranker = CrossEncoderReranker(model_name="medical")
        assert "bge-reranker-v2-m3" in reranker.config.model_name

    @patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder')
    def test_init_with_config(self, mock_ce):
        """Test initialization with RerankerConfig."""
        config = RerankerConfig(model_name="test-model", batch_size=64)
        reranker = CrossEncoderReranker(config=config)
        assert reranker.config.model_name == "test-model"
        assert reranker.config.batch_size == 64


class TestCrossEncoderRerankerOperations:
    """Tests for CrossEncoderReranker scoring operations."""

    @pytest.fixture
    def mock_reranker(self):
        """Create reranker with mocked model."""
        with patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder') as mock_ce:
            mock_model = MagicMock()
            mock_model.predict.return_value = [0.95, 0.75, 0.45]
            mock_ce.return_value = mock_model

            reranker = CrossEncoderReranker()
            reranker._model = mock_model
            yield reranker

    def test_rerank_empty_documents(self, mock_reranker):
        """Test rerank with empty document list."""
        scores = mock_reranker.rerank("query", [])
        assert scores == []

    def test_rerank_returns_scores(self, mock_reranker):
        """Test rerank returns list of scores."""
        documents = ["doc1", "doc2", "doc3"]
        scores = mock_reranker.rerank("test query", documents)

        assert len(scores) == 3
        assert all(isinstance(s, float) for s in scores)

    def test_rerank_sorted_mode(self, mock_reranker):
        """Test rerank with return_sorted=True."""
        documents = ["doc1", "doc2", "doc3"]
        result = mock_reranker.rerank("test query", documents, return_sorted=True)

        # Should return (idx, score) tuples sorted by score
        assert len(result) == 3
        assert all(isinstance(r, tuple) for r in result)
        # Verify sorted descending
        scores = [r[1] for r in result]
        assert scores == sorted(scores, reverse=True)

    def test_rerank_with_details(self, mock_reranker):
        """Test rerank_with_details method."""
        documents = ["doc1 content", "doc2 content", "doc3 content"]
        ids = ["id1", "id2", "id3"]

        results = mock_reranker.rerank_with_details(
            query="test query",
            documents=documents,
            ids=ids
        )

        assert len(results) == 3
        assert all(isinstance(r, RerankResult) for r in results)
        # Verify sorted by score
        scores = [r.score for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_rerank_with_details_top_k(self, mock_reranker):
        """Test rerank_with_details respects top_k."""
        documents = ["doc1", "doc2", "doc3"]

        results = mock_reranker.rerank_with_details(
            query="test query",
            documents=documents,
            top_k=2
        )

        assert len(results) == 2

    def test_rerank_with_details_threshold(self, mock_reranker):
        """Test rerank_with_details respects score_threshold."""
        mock_reranker._model.predict.return_value = [0.95, 0.75, 0.25]

        documents = ["doc1", "doc2", "doc3"]

        results = mock_reranker.rerank_with_details(
            query="test query",
            documents=documents,
            score_threshold=0.5
        )

        # Only scores >= 0.5 should be included
        assert len(results) == 2
        assert all(r.score >= 0.5 for r in results)

    def test_get_best(self, mock_reranker):
        """Test get_best returns single best result."""
        documents = ["doc1", "doc2", "doc3"]
        ids = ["id1", "id2", "id3"]

        result = mock_reranker.get_best("test query", documents, ids=ids)

        assert result is not None
        assert isinstance(result, RerankResult)
        assert result.score == 0.95  # Highest score

    def test_get_best_empty_docs(self, mock_reranker):
        """Test get_best with empty documents."""
        result = mock_reranker.get_best("query", [])
        assert result is None


class TestBatchRerank:
    """Tests for batch reranking."""

    @pytest.fixture
    def mock_reranker(self):
        """Create reranker with mocked model."""
        with patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder') as mock_ce:
            mock_model = MagicMock()
            # Return scores for 5 total pairs (2+3)
            mock_model.predict.return_value = [0.9, 0.8, 0.7, 0.6, 0.5]
            mock_ce.return_value = mock_model

            reranker = CrossEncoderReranker()
            reranker._model = mock_model
            yield reranker

    def test_batch_rerank(self, mock_reranker):
        """Test batch reranking multiple queries."""
        queries = ["query1", "query2"]
        documents = [
            ["doc1", "doc2"],
            ["doc3", "doc4", "doc5"]
        ]

        results = mock_reranker.batch_rerank(queries, documents)

        assert len(results) == 2
        assert len(results[0]) == 2
        assert len(results[1]) == 3

    def test_batch_rerank_mismatched_lengths(self, mock_reranker):
        """Test batch rerank with mismatched lengths."""
        queries = ["query1"]
        documents = [["doc1"], ["doc2"]]

        with pytest.raises(ValueError):
            mock_reranker.batch_rerank(queries, documents)


class TestRerankerStats:
    """Tests for get_stats method."""

    @patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder')
    def test_get_stats(self, mock_ce):
        """Test get_stats method."""
        reranker = CrossEncoderReranker()
        stats = reranker.get_stats()

        assert "model_name" in stats
        assert "max_length" in stats
        assert "batch_size" in stats
        assert "model_loaded" in stats


class TestCreateReranker:
    """Tests for create_reranker factory function."""

    @patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder')
    def test_create_with_quality_levels(self, mock_ce):
        """Test factory with different quality levels."""
        fast = create_reranker(quality="fast")
        assert "MiniLM-L-6" in fast.config.model_name

        balanced = create_reranker(quality="balanced")
        assert "bge-reranker-v2-m3" in balanced.config.model_name

        accurate = create_reranker(quality="accurate")
        assert "bge-reranker-large" in accurate.config.model_name

        medical = create_reranker(quality="medical")
        assert "bge-reranker-v2-m3" in medical.config.model_name

    @patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder')
    def test_create_with_device(self, mock_ce):
        """Test factory with device parameter."""
        reranker = create_reranker(quality="balanced", device="cuda")
        assert reranker.config.device == "cuda"

    @patch('scripts.vector_db.cross_encoder_reranker.CrossEncoder')
    def test_create_bge_uses_long_max_length(self, mock_ce):
        """Test that BGE models use longer max_length."""
        balanced = create_reranker(quality="balanced")
        assert balanced.config.max_length == 8192

        fast = create_reranker(quality="fast")
        assert fast.config.max_length == 512
