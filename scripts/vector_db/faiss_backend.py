"""FAISS-based dense vector retrieval backend for RePORTaLiN v2.0.

This module provides a file-based FAISS index implementation for semantic search
in air-gapped HPC environments. It supports both CPU and GPU inference, with
automatic fallback to CPU if GPU is unavailable.

Architecture:
    The backend uses FAISS IndexFlatIP (Inner Product) for maximum recall,
    combined with sentence-transformers for embedding generation. The index
    is fully serializable to disk for offline deployment.

Key Features:
    - Dense vector retrieval using FAISS
    - Support for bge-m3 embeddings (1024 dimensions)
    - GPU acceleration with automatic CPU fallback
    - File-based persistence for air-gapped environments
    - Metadata storage alongside embeddings
    - Batch processing with progress tracking

Usage:
    >>> from scripts.vector_db.faiss_backend import FAISSBackend
    >>> backend = FAISSBackend(embedding_model="BAAI/bge-m3")
    >>> backend.add_documents(["doc1", "doc2"], ["id1", "id2"])
    >>> results = backend.search("query text", top_k=5)
    >>> backend.save("/path/to/index")

See Also:
    - scripts/vector_db/bm25_backend.py: Sparse keyword retrieval
    - scripts/vector_db/hybrid_retriever.py: Combined dense+sparse search
    - RePORTaLiN v2.0 Architecture Specification Section 3.1
"""

import json
import logging
import os
import pickle
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import numpy as np

try:
    import faiss
    FAISS_AVAILABLE = True
except ImportError:
    FAISS_AVAILABLE = False
    faiss = None

from sentence_transformers import SentenceTransformer
from tqdm import tqdm

logger = logging.getLogger(__name__)

__all__ = ['FAISSBackend', 'SearchResult', 'FAISSConfig']


@dataclass
class SearchResult:
    """Container for a single search result.

    Attributes:
        id: Unique identifier for the document
        content: Original text content of the document
        score: Relevance score (higher is better for IP similarity)
        metadata: Optional metadata dictionary
        rank: Position in search results (1-indexed)
    """
    id: str
    content: str
    score: float
    metadata: Dict[str, Any] = field(default_factory=dict)
    rank: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            'id': self.id,
            'content': self.content,
            'score': self.score,
            'metadata': self.metadata,
            'rank': self.rank
        }


@dataclass
class FAISSConfig:
    """Configuration for FAISS backend.

    Attributes:
        embedding_model: Name or path to sentence-transformer model
        dimension: Embedding dimension (1024 for bge-m3)
        use_gpu: Whether to use GPU acceleration
        normalize_embeddings: Whether to L2-normalize embeddings
        batch_size: Batch size for embedding generation
        show_progress: Whether to show progress bars
    """
    embedding_model: str = "BAAI/bge-m3"
    dimension: int = 1024
    use_gpu: bool = False
    normalize_embeddings: bool = True
    batch_size: int = 32
    show_progress: bool = True


class FAISSBackend:
    """Dense vector retrieval backend using FAISS.

    This class provides a unified interface for creating, managing, and
    searching FAISS indexes with automatic embedding generation.

    The backend stores three components:
    1. FAISS index (*.faiss) - The actual vector index
    2. Document store (*.docs.pkl) - Mapping from index position to content
    3. Metadata store (*.meta.json) - Configuration and statistics

    Attributes:
        config: FAISSConfig instance with backend settings
        embedder: SentenceTransformer model for embedding generation
        index: FAISS index instance
        documents: List of (id, content, metadata) tuples

    Example:
        >>> config = FAISSConfig(embedding_model="BAAI/bge-m3", use_gpu=True)
        >>> backend = FAISSBackend(config=config)
        >>> backend.add_documents(
        ...     documents=["Patient presented with TB symptoms..."],
        ...     ids=["doc_001"],
        ...     metadata=[{"source": "clinical_notes", "date": "2024-01-15"}]
        ... )
        >>> results = backend.search("tuberculosis diagnosis", top_k=5)
        >>> print(results[0].content)
    """

    def __init__(
        self,
        config: Optional[FAISSConfig] = None,
        embedding_model: Optional[str] = None,
        dimension: Optional[int] = None,
        use_gpu: bool = False,
        index_path: Optional[Path] = None
    ):
        """Initialize FAISS backend.

        Args:
            config: FAISSConfig instance (takes precedence over other args)
            embedding_model: Name or path to sentence-transformer model
            dimension: Embedding dimension (auto-detected if not provided)
            use_gpu: Whether to use GPU acceleration
            index_path: Path to load existing index from

        Raises:
            ImportError: If FAISS is not installed
            ValueError: If dimension mismatch with loaded index
        """
        if not FAISS_AVAILABLE:
            raise ImportError(
                "FAISS is not installed. Install with: pip install faiss-cpu "
                "or pip install faiss-gpu for GPU support."
            )

        # Build config from arguments if not provided
        if config is None:
            config = FAISSConfig(
                embedding_model=embedding_model or "BAAI/bge-m3",
                dimension=dimension or 1024,
                use_gpu=use_gpu
            )

        self.config = config
        self._embedder: Optional[SentenceTransformer] = None
        self._index: Optional[faiss.Index] = None
        self._documents: List[tuple] = []  # (id, content, metadata)
        self._id_to_idx: Dict[str, int] = {}  # Fast ID lookup

        # Load existing index if path provided
        if index_path:
            self.load(index_path)

    @property
    def embedder(self) -> SentenceTransformer:
        """Lazy-load the embedding model."""
        if self._embedder is None:
            logger.info(f"Loading embedding model: {self.config.embedding_model}")
            self._embedder = SentenceTransformer(
                self.config.embedding_model,
                trust_remote_code=True
            )
            # Update dimension from model if not set
            actual_dim = self._embedder.get_sentence_embedding_dimension()
            if self.config.dimension != actual_dim:
                logger.warning(
                    f"Config dimension ({self.config.dimension}) differs from "
                    f"model dimension ({actual_dim}). Using model dimension."
                )
                self.config.dimension = actual_dim
        return self._embedder

    @property
    def index(self) -> faiss.Index:
        """Lazy-initialize the FAISS index."""
        if self._index is None:
            self._index = self._create_index()
        return self._index

    @property
    def documents(self) -> List[tuple]:
        """Access document store."""
        return self._documents

    @property
    def size(self) -> int:
        """Number of documents in the index."""
        return len(self._documents)

    def _create_index(self) -> faiss.Index:
        """Create a new FAISS index.

        Uses IndexFlatIP (Inner Product) for maximum recall. For very large
        indexes (>1M vectors), consider using IVF or HNSW indexes.

        Returns:
            Initialized FAISS index
        """
        # Create flat inner product index (best for normalized embeddings)
        index = faiss.IndexFlatIP(self.config.dimension)

        # Optionally move to GPU
        if self.config.use_gpu:
            try:
                # Check if GPU resources are available
                if faiss.get_num_gpus() > 0:
                    logger.info("Moving FAISS index to GPU")
                    res = faiss.StandardGpuResources()
                    index = faiss.index_cpu_to_gpu(res, 0, index)
                else:
                    logger.warning("No GPU available, using CPU index")
            except Exception as e:
                logger.warning(f"Failed to create GPU index: {e}. Using CPU.")

        return index

    def _embed_texts(
        self,
        texts: List[str],
        show_progress: Optional[bool] = None
    ) -> np.ndarray:
        """Generate embeddings for a list of texts.

        Args:
            texts: List of text strings to embed
            show_progress: Override config.show_progress

        Returns:
            numpy array of shape (n_texts, dimension)
        """
        show_progress = show_progress if show_progress is not None else self.config.show_progress

        embeddings = self.embedder.encode(
            texts,
            batch_size=self.config.batch_size,
            show_progress_bar=show_progress,
            normalize_embeddings=self.config.normalize_embeddings,
            convert_to_numpy=True
        )

        return embeddings.astype(np.float32)

    def add_documents(
        self,
        documents: List[str],
        ids: List[str],
        metadata: Optional[List[Dict[str, Any]]] = None,
        show_progress: bool = True
    ) -> int:
        """Add documents to the index.

        Args:
            documents: List of document text contents
            ids: List of unique document identifiers
            metadata: Optional list of metadata dictionaries
            show_progress: Whether to show progress bar

        Returns:
            Number of documents added

        Raises:
            ValueError: If lengths don't match or duplicate IDs found
        """
        if len(documents) != len(ids):
            raise ValueError(
                f"Document count ({len(documents)}) must match ID count ({len(ids)})"
            )

        if metadata is None:
            metadata = [{} for _ in documents]
        elif len(metadata) != len(documents):
            raise ValueError(
                f"Metadata count ({len(metadata)}) must match document count ({len(documents)})"
            )

        # Check for duplicate IDs
        existing_ids = set(self._id_to_idx.keys())
        new_ids = set(ids)
        duplicates = existing_ids & new_ids
        if duplicates:
            raise ValueError(f"Duplicate IDs found: {duplicates}")

        # Generate embeddings
        logger.info(f"Generating embeddings for {len(documents)} documents")
        embeddings = self._embed_texts(documents, show_progress=show_progress)

        # Add to FAISS index
        self.index.add(embeddings)

        # Store documents and build ID lookup
        start_idx = len(self._documents)
        for i, (doc_id, content, meta) in enumerate(zip(ids, documents, metadata)):
            self._documents.append((doc_id, content, meta))
            self._id_to_idx[doc_id] = start_idx + i

        logger.info(f"Added {len(documents)} documents. Total: {self.size}")
        return len(documents)

    def search(
        self,
        query: str,
        top_k: int = 10,
        score_threshold: Optional[float] = None,
        filters: Optional[Dict[str, Any]] = None
    ) -> List[SearchResult]:
        """Search the index for similar documents.

        Args:
            query: Query text string
            top_k: Maximum number of results to return
            score_threshold: Minimum score threshold (0-1 for normalized)
            filters: Metadata filters (post-retrieval filtering)

        Returns:
            List of SearchResult objects sorted by relevance
        """
        if self.size == 0:
            logger.warning("Search on empty index")
            return []

        # Generate query embedding
        query_embedding = self._embed_texts([query], show_progress=False)

        # Search FAISS index (get more results if filtering)
        search_k = top_k * 3 if filters else top_k
        search_k = min(search_k, self.size)

        scores, indices = self.index.search(query_embedding, search_k)
        scores = scores[0]  # Remove batch dimension
        indices = indices[0]

        # Build results
        results = []
        for rank, (idx, score) in enumerate(zip(indices, scores), start=1):
            if idx == -1:  # FAISS returns -1 for missing results
                continue

            # Apply score threshold
            if score_threshold is not None and score < score_threshold:
                continue

            doc_id, content, metadata = self._documents[idx]

            # Apply metadata filters
            if filters:
                if not self._matches_filters(metadata, filters):
                    continue

            results.append(SearchResult(
                id=doc_id,
                content=content,
                score=float(score),
                metadata=metadata,
                rank=len(results) + 1
            ))

            if len(results) >= top_k:
                break

        return results

    def _matches_filters(
        self,
        metadata: Dict[str, Any],
        filters: Dict[str, Any]
    ) -> bool:
        """Check if metadata matches all filters.

        Supports simple equality matching. For complex filters,
        extend this method.

        Args:
            metadata: Document metadata dictionary
            filters: Filter conditions

        Returns:
            True if all filters match
        """
        for key, value in filters.items():
            if key not in metadata:
                return False
            if metadata[key] != value:
                return False
        return True

    def get_document(self, doc_id: str) -> Optional[SearchResult]:
        """Retrieve a document by ID.

        Args:
            doc_id: Document identifier

        Returns:
            SearchResult if found, None otherwise
        """
        if doc_id not in self._id_to_idx:
            return None

        idx = self._id_to_idx[doc_id]
        doc_id, content, metadata = self._documents[idx]

        return SearchResult(
            id=doc_id,
            content=content,
            score=1.0,
            metadata=metadata,
            rank=0
        )

    def delete_documents(self, ids: List[str]) -> int:
        """Delete documents by ID.

        Note: FAISS doesn't support efficient deletion. This rebuilds
        the index without the specified documents.

        Args:
            ids: List of document IDs to delete

        Returns:
            Number of documents deleted
        """
        ids_to_delete = set(ids)
        original_count = len(self._documents)

        # Filter out deleted documents
        remaining = [
            (doc_id, content, meta)
            for doc_id, content, meta in self._documents
            if doc_id not in ids_to_delete
        ]

        deleted_count = original_count - len(remaining)

        if deleted_count > 0:
            # Rebuild index
            self._documents = []
            self._id_to_idx = {}
            self._index = self._create_index()

            if remaining:
                docs = [content for _, content, _ in remaining]
                doc_ids = [doc_id for doc_id, _, _ in remaining]
                metadata = [meta for _, _, meta in remaining]
                self.add_documents(docs, doc_ids, metadata, show_progress=False)

        logger.info(f"Deleted {deleted_count} documents. Remaining: {self.size}")
        return deleted_count

    def save(self, path: Union[str, Path]) -> None:
        """Save index to disk.

        Creates three files:
        - {path}.faiss: FAISS index
        - {path}.docs.pkl: Document store
        - {path}.meta.json: Configuration metadata

        Args:
            path: Base path for saving (without extension)
        """
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        # Save FAISS index
        faiss_path = str(path) + ".faiss"
        if self.config.use_gpu and hasattr(self._index, 'index'):
            # Convert GPU index back to CPU for saving
            cpu_index = faiss.index_gpu_to_cpu(self._index)
            faiss.write_index(cpu_index, faiss_path)
        else:
            faiss.write_index(self.index, faiss_path)

        # Save document store
        docs_path = str(path) + ".docs.pkl"
        with open(docs_path, 'wb') as f:
            pickle.dump(self._documents, f)

        # Save metadata
        meta_path = str(path) + ".meta.json"
        meta = {
            'embedding_model': self.config.embedding_model,
            'dimension': self.config.dimension,
            'normalize_embeddings': self.config.normalize_embeddings,
            'num_documents': len(self._documents),
            'index_type': 'IndexFlatIP'
        }
        with open(meta_path, 'w') as f:
            json.dump(meta, f, indent=2)

        logger.info(f"Saved FAISS index to {path} ({self.size} documents)")

    def load(self, path: Union[str, Path]) -> None:
        """Load index from disk.

        Args:
            path: Base path (without extension)

        Raises:
            FileNotFoundError: If index files don't exist
            ValueError: If index configuration doesn't match
        """
        path = Path(path)

        faiss_path = str(path) + ".faiss"
        docs_path = str(path) + ".docs.pkl"
        meta_path = str(path) + ".meta.json"

        # Verify files exist
        for p in [faiss_path, docs_path, meta_path]:
            if not os.path.exists(p):
                raise FileNotFoundError(f"Index file not found: {p}")

        # Load metadata first to verify compatibility
        with open(meta_path, 'r') as f:
            meta = json.load(f)

        # Update config from saved metadata
        self.config.embedding_model = meta['embedding_model']
        self.config.dimension = meta['dimension']
        self.config.normalize_embeddings = meta.get('normalize_embeddings', True)

        # Load FAISS index
        self._index = faiss.read_index(faiss_path)

        # Optionally move to GPU
        if self.config.use_gpu:
            try:
                if faiss.get_num_gpus() > 0:
                    res = faiss.StandardGpuResources()
                    self._index = faiss.index_cpu_to_gpu(res, 0, self._index)
                    logger.info("Loaded index to GPU")
            except Exception as e:
                logger.warning(f"Failed to move loaded index to GPU: {e}")

        # Load document store
        with open(docs_path, 'rb') as f:
            self._documents = pickle.load(f)

        # Rebuild ID lookup
        self._id_to_idx = {
            doc_id: idx
            for idx, (doc_id, _, _) in enumerate(self._documents)
        }

        logger.info(f"Loaded FAISS index from {path} ({self.size} documents)")

    def get_stats(self) -> Dict[str, Any]:
        """Get index statistics.

        Returns:
            Dictionary with index statistics
        """
        return {
            'num_documents': self.size,
            'embedding_model': self.config.embedding_model,
            'dimension': self.config.dimension,
            'use_gpu': self.config.use_gpu,
            'index_type': type(self._index).__name__ if self._index else None,
            'is_trained': self._index.is_trained if self._index else False
        }

    def clear(self) -> None:
        """Clear all documents from the index."""
        self._documents = []
        self._id_to_idx = {}
        self._index = self._create_index()
        logger.info("Cleared FAISS index")


# Convenience function for quick initialization
def create_faiss_backend(
    embedding_model: str = "BAAI/bge-m3",
    use_gpu: bool = False,
    index_path: Optional[Path] = None
) -> FAISSBackend:
    """Create a FAISS backend with common defaults.

    Args:
        embedding_model: Sentence transformer model name
        use_gpu: Whether to use GPU acceleration
        index_path: Optional path to load existing index

    Returns:
        Configured FAISSBackend instance
    """
    config = FAISSConfig(
        embedding_model=embedding_model,
        use_gpu=use_gpu
    )
    return FAISSBackend(config=config, index_path=index_path)
