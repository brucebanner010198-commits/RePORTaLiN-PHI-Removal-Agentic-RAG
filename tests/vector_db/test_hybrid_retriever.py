"""Unit tests for hybrid retriever."""

import pytest
from typing import List, Dict, Any
from unittest.mock import MagicMock, patch

# Import test subjects
from scripts.vector_db.hybrid_retriever import (
    HybridRetriever,
    HybridConfig,
    HybridSearchResult,
    ReciprocalRankFusion,
    create_hybrid_retriever,
)
from scripts.vector_db.faiss_backend import SearchResult
from scripts.vector_db.bm25_backend import BM25SearchResult


class TestHybridSearchResult:
    """Tests for HybridSearchResult dataclass."""

    def test_creation(self):
        """Test result creation."""
        result = HybridSearchResult(
            id="doc1",
            content="Test content",
            score=0.8,
            dense_score=0.9,
            sparse_score=5.0,
            metadata={"type": "test"},
            rank=1,
            source="both"
        )
        assert result.id == "doc1"
        assert result.score == 0.8
        assert result.dense_score == 0.9
        assert result.sparse_score == 5.0
        assert result.source == "both"

    def test_to_dict(self):
        """Test to_dict method."""
        result = HybridSearchResult(
            id="doc1",
            content="Test",
            score=0.5,
            rank=1,
            source="dense"
        )
        d = result.to_dict()
        assert d["id"] == "doc1"
        assert d["score"] == 0.5
        assert d["source"] == "dense"


class TestHybridConfig:
    """Tests for HybridConfig dataclass."""

    def test_default_config(self):
        """Test default configuration."""
        config = HybridConfig()
        assert config.rrf_k == 60
        assert config.dense_weight == 0.5
        assert config.sparse_weight == 0.5
        assert config.use_reranker is True
        assert config.reranker_top_k == 5

    def test_custom_config(self):
        """Test custom configuration."""
        config = HybridConfig(
            rrf_k=100,
            dense_weight=0.7,
            sparse_weight=0.3,
            use_reranker=False
        )
        assert config.rrf_k == 100
        assert config.dense_weight == 0.7
        assert config.use_reranker is False


class TestReciprocalRankFusion:
    """Tests for RRF algorithm."""

    def test_empty_lists(self):
        """Test RRF with empty lists."""
        rrf = ReciprocalRankFusion(k=60)
        result = rrf.fuse([])
        assert result == []

    def test_single_list(self):
        """Test RRF with single list."""
        rrf = ReciprocalRankFusion(k=60)
        ranked = [("doc1", 0.9), ("doc2", 0.8), ("doc3", 0.7)]

        result = rrf.fuse([ranked])

        # Order should be preserved
        assert len(result) == 3
        assert result[0][0] == "doc1"
        assert result[1][0] == "doc2"
        assert result[2][0] == "doc3"

    def test_two_lists_same_docs(self):
        """Test RRF with overlapping documents."""
        rrf = ReciprocalRankFusion(k=60)

        # Both lists have same documents in different order
        list1 = [("doc1", 0.9), ("doc2", 0.8)]
        list2 = [("doc2", 5.0), ("doc1", 4.0)]

        result = rrf.fuse([list1, list2])

        # Both docs should appear
        doc_ids = [doc_id for doc_id, _ in result]
        assert "doc1" in doc_ids
        assert "doc2" in doc_ids

    def test_two_lists_different_docs(self):
        """Test RRF with non-overlapping documents."""
        rrf = ReciprocalRankFusion(k=60)

        list1 = [("doc1", 0.9), ("doc2", 0.8)]
        list2 = [("doc3", 5.0), ("doc4", 4.0)]

        result = rrf.fuse([list1, list2])

        # All docs should appear
        doc_ids = [doc_id for doc_id, _ in result]
        assert len(doc_ids) == 4

    def test_weighted_fusion(self):
        """Test RRF with custom weights."""
        rrf = ReciprocalRankFusion(k=60)

        # Give much more weight to list1
        list1 = [("doc1", 0.9)]
        list2 = [("doc2", 5.0)]

        result = rrf.fuse([list1, list2], weights=[0.9, 0.1])

        # doc1 should rank higher due to weight
        assert result[0][0] == "doc1"

    def test_k_parameter_effect(self):
        """Test that k parameter affects scores."""
        rrf_low_k = ReciprocalRankFusion(k=1)
        rrf_high_k = ReciprocalRankFusion(k=100)

        ranked = [("doc1", 0.9), ("doc2", 0.8)]

        result_low = rrf_low_k.fuse([ranked])
        result_high = rrf_high_k.fuse([ranked])

        # Scores should differ based on k
        # Lower k gives higher scores (1/(k+rank))
        assert result_low[0][1] > result_high[0][1]


class TestHybridRetriever:
    """Tests for HybridRetriever."""

    @pytest.fixture
    def mock_faiss(self):
        """Create mock FAISS backend."""
        mock = MagicMock()
        mock.search.return_value = [
            SearchResult(id="doc1", content="Dense result 1", score=0.95, rank=1),
            SearchResult(id="doc2", content="Dense result 2", score=0.85, rank=2),
        ]
        mock.get_stats.return_value = {"num_documents": 10}
        return mock

    @pytest.fixture
    def mock_bm25(self):
        """Create mock BM25 backend."""
        mock = MagicMock()
        mock.search.return_value = [
            BM25SearchResult(id="doc2", content="Sparse result 2", score=5.0, rank=1),
            BM25SearchResult(id="doc3", content="Sparse result 3", score=4.0, rank=2),
        ]
        mock.get_stats.return_value = {"num_documents": 10}
        return mock

    @pytest.fixture
    def retriever(self, mock_faiss, mock_bm25):
        """Create retriever with mocked backends."""
        config = HybridConfig(use_reranker=False)  # Disable reranker for unit tests
        return HybridRetriever(
            faiss_backend=mock_faiss,
            bm25_backend=mock_bm25,
            config=config
        )

    def test_search_uses_both_backends(self, retriever, mock_faiss, mock_bm25):
        """Test that search queries both backends."""
        retriever.search("test query", top_k=5)

        mock_faiss.search.assert_called_once()
        mock_bm25.search.assert_called_once()

    def test_search_returns_hybrid_results(self, retriever):
        """Test search returns HybridSearchResult objects."""
        results = retriever.search("test query", top_k=5)

        assert all(isinstance(r, HybridSearchResult) for r in results)

    def test_search_merges_results(self, retriever):
        """Test search merges results from both backends."""
        results = retriever.search("test query", top_k=5)

        # Should have results from both backends
        doc_ids = [r.id for r in results]
        assert "doc1" in doc_ids  # Only in FAISS
        assert "doc2" in doc_ids  # In both
        assert "doc3" in doc_ids  # Only in BM25

    def test_search_assigns_source(self, retriever):
        """Test search correctly identifies result source."""
        results = retriever.search("test query", top_k=5)

        result_map = {r.id: r for r in results}

        assert result_map["doc1"].source == "dense"  # Only FAISS
        assert result_map["doc2"].source == "both"   # Both backends
        assert result_map["doc3"].source == "sparse" # Only BM25

    def test_search_dense_only(self, retriever, mock_faiss, mock_bm25):
        """Test dense-only search."""
        results = retriever.search_dense_only("test query", top_k=5)

        mock_faiss.search.assert_called()
        # BM25 search called in main search, but dense_only uses search with flag
        # Check that results are from dense backend
        assert all(r.source == "dense" for r in results)

    def test_search_sparse_only(self, retriever, mock_faiss, mock_bm25):
        """Test sparse-only search."""
        results = retriever.search_sparse_only("test query", top_k=5)

        # Should only have sparse results
        assert all(r.source == "sparse" for r in results)

    def test_search_respects_top_k(self, retriever):
        """Test search respects top_k parameter."""
        results = retriever.search("test query", top_k=2)
        assert len(results) <= 2

    def test_search_empty_backends(self, mock_faiss, mock_bm25):
        """Test search with empty backend results."""
        mock_faiss.search.return_value = []
        mock_bm25.search.return_value = []

        config = HybridConfig(use_reranker=False)
        retriever = HybridRetriever(mock_faiss, mock_bm25, config)

        results = retriever.search("test query", top_k=5)
        assert results == []

    def test_search_neither_backend_enabled(self, retriever):
        """Test search with both backends disabled."""
        results = retriever.search(
            "test query",
            top_k=5,
            use_dense=False,
            use_sparse=False
        )
        assert results == []

    def test_get_stats(self, retriever):
        """Test get_stats method."""
        stats = retriever.get_stats()

        assert "faiss_stats" in stats
        assert "bm25_stats" in stats
        assert "config" in stats
        assert stats["config"]["rrf_k"] == 60


class TestHybridRetrieverWithReranker:
    """Tests for hybrid retriever with re-ranking."""

    @pytest.fixture
    def mock_reranker(self):
        """Create mock reranker."""
        mock = MagicMock()
        mock.rerank.return_value = [0.95, 0.85, 0.75]
        return mock

    @pytest.fixture
    def retriever_with_reranker(self, mock_reranker):
        """Create retriever with mock reranker."""
        mock_faiss = MagicMock()
        mock_faiss.search.return_value = [
            SearchResult(id="doc1", content="Result 1", score=0.9, rank=1),
            SearchResult(id="doc2", content="Result 2", score=0.8, rank=2),
            SearchResult(id="doc3", content="Result 3", score=0.7, rank=3),
        ]
        mock_faiss.get_stats.return_value = {}

        mock_bm25 = MagicMock()
        mock_bm25.search.return_value = []
        mock_bm25.get_stats.return_value = {}

        config = HybridConfig(use_reranker=True, reranker_top_k=2)
        retriever = HybridRetriever(
            faiss_backend=mock_faiss,
            bm25_backend=mock_bm25,
            config=config,
            reranker=mock_reranker
        )
        return retriever

    def test_reranker_is_called(self, retriever_with_reranker, mock_reranker):
        """Test that reranker is invoked."""
        retriever_with_reranker.search("test query", top_k=2)
        mock_reranker.rerank.assert_called_once()

    def test_reranker_can_be_disabled(self, retriever_with_reranker, mock_reranker):
        """Test reranker can be disabled per-query."""
        retriever_with_reranker.search("test query", top_k=2, use_reranker=False)
        mock_reranker.rerank.assert_not_called()


class TestHybridRetrieverFilters:
    """Tests for metadata filtering."""

    def test_filters_passed_to_faiss(self):
        """Test that filters are passed to FAISS backend."""
        mock_faiss = MagicMock()
        mock_faiss.search.return_value = []
        mock_faiss.get_stats.return_value = {}

        mock_bm25 = MagicMock()
        mock_bm25.search.return_value = []
        mock_bm25.get_stats.return_value = {}

        config = HybridConfig(use_reranker=False)
        retriever = HybridRetriever(mock_faiss, mock_bm25, config)

        filters = {"source": "pdf", "study": "Indo-VAP"}
        retriever.search("test", top_k=5, filters=filters)

        # Check filters were passed to FAISS
        call_args = mock_faiss.search.call_args
        assert call_args.kwargs.get("filters") == filters


class TestCreateHybridRetriever:
    """Tests for create_hybrid_retriever factory function."""

    @patch('scripts.vector_db.faiss_backend.create_faiss_backend')
    @patch('scripts.vector_db.bm25_backend.create_bm25_backend')
    def test_creates_retriever(self, mock_bm25_factory, mock_faiss_factory):
        """Test factory creates retriever with backends."""
        mock_faiss = MagicMock()
        mock_bm25 = MagicMock()
        mock_faiss_factory.return_value = mock_faiss
        mock_bm25_factory.return_value = mock_bm25

        retriever = create_hybrid_retriever()

        assert retriever.faiss_backend == mock_faiss
        assert retriever.bm25_backend == mock_bm25

    @patch('scripts.vector_db.faiss_backend.create_faiss_backend')
    @patch('scripts.vector_db.bm25_backend.create_bm25_backend')
    def test_respects_reranker_flag(self, mock_bm25_factory, mock_faiss_factory):
        """Test factory respects use_reranker parameter."""
        mock_faiss_factory.return_value = MagicMock()
        mock_bm25_factory.return_value = MagicMock()

        retriever = create_hybrid_retriever(use_reranker=False)
        assert retriever.config.use_reranker is False
