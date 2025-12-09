"""BM25-based sparse keyword retrieval backend for RePORTaLiN v2.0.

This module provides a BM25 (Best Matching 25) implementation for keyword-based
retrieval, particularly optimized for medical acronyms and exact term matching
in clinical research documents.

Architecture:
    Uses rank_bm25 library with custom tokenization designed for medical
    terminology. The index is serialized using pickle for offline deployment
    in air-gapped HPC environments.

Key Features:
    - Sparse keyword retrieval using BM25Okapi algorithm
    - Custom tokenizer for medical acronyms (TB-LAM, IGRA, HHC, etc.)
    - Exact term matching for IDs and codes
    - File-based persistence via pickle
    - Complementary to dense (FAISS) retrieval for hybrid search

Medical Acronym Support:
    The tokenizer preserves medical acronyms as single tokens:
    - TB-LAM, TB-LAM+ → preserved as "TB-LAM"
    - IGRA → preserved as "IGRA"
    - HHC → preserved as "HHC"
    - Patient IDs (e.g., "PAT-001") → preserved

Usage:
    >>> from scripts.vector_db.bm25_backend import BM25Backend
    >>> backend = BM25Backend()
    >>> backend.add_documents(["Patient TB-LAM positive"], ["doc1"])
    >>> results = backend.search("TB-LAM", top_k=5)

See Also:
    - scripts/vector_db/faiss_backend.py: Dense vector retrieval
    - scripts/vector_db/hybrid_retriever.py: Combined dense+sparse search
    - RePORTaLiN v2.0 Architecture Specification Section 3.1
"""

import json
import logging
import os
import pickle
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

try:
    from rank_bm25 import BM25Okapi
    BM25_AVAILABLE = True
except ImportError:
    BM25_AVAILABLE = False
    BM25Okapi = None

logger = logging.getLogger(__name__)

__all__ = ['BM25Backend', 'BM25SearchResult', 'BM25Config', 'MedicalTokenizer']


@dataclass
class BM25SearchResult:
    """Container for a single BM25 search result.

    Attributes:
        id: Unique identifier for the document
        content: Original text content of the document
        score: BM25 relevance score (unbounded, higher is better)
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
class BM25Config:
    """Configuration for BM25 backend.

    Attributes:
        tokenizer: Tokenizer function or "medical" for MedicalTokenizer
        k1: BM25 k1 parameter (term frequency saturation)
        b: BM25 b parameter (document length normalization)
        epsilon: BM25 epsilon for IDF smoothing
    """
    tokenizer: str = "medical"  # "medical", "word_punct", or "simple"
    k1: float = 1.5
    b: float = 0.75
    epsilon: float = 0.25


class MedicalTokenizer:
    """Custom tokenizer optimized for medical and clinical terminology.

    This tokenizer preserves medical acronyms, patient IDs, and clinical
    codes as single tokens while still performing standard word tokenization
    for regular text.

    Preserved Patterns:
        - Medical acronyms: TB-LAM, IGRA, HIV, HHC, TST, CBC, etc.
        - Test results: TB-LAM+, TB-LAM-, HIV+, HIV-
        - Patient/Sample IDs: PAT-001, SAMPLE-123, ID-456
        - Clinical codes: ICD-10, V1.0, etc.
        - Hyphenated terms: Follow-up, X-Ray, etc.

    Example:
        >>> tokenizer = MedicalTokenizer()
        >>> tokens = tokenizer("Patient TB-LAM+ on Follow-up visit")
        >>> print(tokens)
        ['patient', 'tb-lam+', 'on', 'follow-up', 'visit']
    """

    # Medical acronyms to preserve (case-insensitive matching)
    MEDICAL_ACRONYMS = {
        'TB-LAM', 'TB-LAM+', 'TB-LAM-',
        'IGRA', 'TST', 'CBC', 'HIV', 'HIV+', 'HIV-',
        'HHC', 'HHCs',  # Household contacts
        'AFB', 'MTB', 'XDR', 'MDR',  # TB-related
        'CXR', 'X-RAY', 'CT', 'MRI',  # Imaging
        'BMI', 'BP', 'HR', 'RR',  # Vitals
        'WBC', 'RBC', 'HGB', 'PLT',  # Blood counts
        'ALT', 'AST', 'BUN', 'CR',  # Lab values
        'IPT', 'TPT', 'DOT', 'DOTS',  # TB treatment
        'ART', 'ARV',  # HIV treatment
        'PHI', 'PII',  # Privacy terms
        'Follow-up', 'X-Ray',  # Hyphenated medical terms
    }

    def __init__(self, lowercase: bool = True, preserve_acronyms: bool = True):
        """Initialize tokenizer.

        Args:
            lowercase: Convert tokens to lowercase
            preserve_acronyms: Preserve medical acronyms as single tokens
        """
        self.lowercase = lowercase
        self.preserve_acronyms = preserve_acronyms

        # Build case-insensitive acronym lookup
        self._acronym_set = {a.lower() for a in self.MEDICAL_ACRONYMS}

    def __call__(self, text: str) -> List[str]:
        """Tokenize text.

        Args:
            text: Input text string

        Returns:
            List of tokens
        """
        if not text:
            return []

        if not self.preserve_acronyms:
            # Simple tokenization without preservation
            tokens = re.findall(r'\b\w+\b', text)
            if self.lowercase:
                tokens = [t.lower() for t in tokens]
            return tokens

        # Complex pattern to match all special tokens we want to preserve
        # Order matters: more specific patterns first
        # Pattern priority (longer matches first):
        # 1. Test results with +/- suffix: TB-LAM+, TB-LAM-
        # 2. Hyphenated compound terms: TB-LAM, Follow-up, X-Ray
        # 3. ID patterns: PAT-001, SAMPLE-123, V1.0
        # 4. Standalone +/- results: HIV+, HIV-
        # 5. Regular words

        # Master pattern that captures special medical tokens
        pattern = re.compile(
            r'''
            # Test results with +/- suffix (TB-LAM+, TB-LAM-, comes before hyphenated)
            ([A-Za-z]+-[A-Za-z]+[+\-]) |
            # Hyphenated terms: TB-LAM, Follow-up, X-Ray (2+ letter parts joined by hyphen)
            ([A-Za-z]+-[A-Za-z]+(?:-[A-Za-z]+)*) |
            # ID patterns: PAT-001, SAMPLE-123, V1.0, ICD-10
            ([A-Z]{2,}-\d+|V\d+\.\d+|ICD-\d+) |
            # Standalone +/- results (HIV+, HIV- - must be at least 2 chars before +/-)
            ([A-Za-z]{2,}[+\-]) |
            # Regular words
            ([A-Za-z0-9]+)
            ''',
            re.VERBOSE | re.IGNORECASE
        )

        tokens = []
        for match in pattern.finditer(text):
            # Get the matched group (whichever one matched)
            token = match.group(0)
            if token:
                if self.lowercase:
                    tokens.append(token.lower())
                else:
                    tokens.append(token)

        return tokens


def simple_tokenizer(text: str) -> List[str]:
    """Simple whitespace tokenizer with lowercase.

    Args:
        text: Input text

    Returns:
        List of lowercase tokens
    """
    return text.lower().split()


def word_punct_tokenizer(text: str) -> List[str]:
    """Word and punctuation tokenizer.

    Args:
        text: Input text

    Returns:
        List of lowercase word tokens
    """
    return re.findall(r'\b\w+\b', text.lower())


class BM25Backend:
    """Sparse keyword retrieval backend using BM25.

    This class provides BM25-based retrieval optimized for medical terminology
    and exact matching of clinical codes and acronyms.

    The backend stores:
    1. BM25 index (*.bm25.pkl) - Pickled BM25 model with tokenized corpus
    2. Document store (*.docs.pkl) - Document content and metadata
    3. Configuration (*.meta.json) - Index configuration

    Attributes:
        config: BM25Config instance
        tokenizer: Tokenizer function
        bm25: BM25Okapi index
        documents: List of (id, content, metadata) tuples

    Example:
        >>> backend = BM25Backend()
        >>> backend.add_documents(
        ...     documents=["Patient TB-LAM positive, IGRA pending"],
        ...     ids=["note_001"],
        ...     metadata=[{"type": "clinical_note"}]
        ... )
        >>> results = backend.search("TB-LAM", top_k=5)
        >>> print(results[0].content)
    """

    def __init__(
        self,
        config: Optional[BM25Config] = None,
        tokenizer: Optional[Union[str, Callable]] = None,
        index_path: Optional[Path] = None
    ):
        """Initialize BM25 backend.

        Args:
            config: BM25Config instance
            tokenizer: Tokenizer name ("medical", "word_punct", "simple")
                      or custom callable
            index_path: Path to load existing index from

        Raises:
            ImportError: If rank_bm25 is not installed
        """
        if not BM25_AVAILABLE:
            raise ImportError(
                "rank_bm25 is not installed. Install with: pip install rank_bm25"
            )

        # If tokenizer is explicitly provided, update config
        if tokenizer is not None and isinstance(tokenizer, str):
            if config is None:
                self.config = BM25Config(tokenizer=tokenizer)
            else:
                self.config = BM25Config(
                    tokenizer=tokenizer,
                    k1=config.k1,
                    b=config.b,
                    epsilon=config.epsilon
                )
        else:
            self.config = config or BM25Config()

        self._tokenizer = self._get_tokenizer(tokenizer or self.config.tokenizer)
        self._bm25: Optional[BM25Okapi] = None
        self._documents: List[tuple] = []  # (id, content, metadata)
        self._tokenized_corpus: List[List[str]] = []
        self._id_to_idx: Dict[str, int] = {}

        if index_path:
            self.load(index_path)

    def _get_tokenizer(
        self,
        tokenizer: Union[str, Callable]
    ) -> Callable[[str], List[str]]:
        """Get tokenizer function.

        Args:
            tokenizer: Tokenizer name or callable

        Returns:
            Tokenizer function
        """
        if callable(tokenizer):
            return tokenizer

        tokenizers = {
            'medical': MedicalTokenizer(),
            'word_punct': word_punct_tokenizer,
            'simple': simple_tokenizer
        }

        if tokenizer not in tokenizers:
            logger.warning(f"Unknown tokenizer '{tokenizer}', using 'medical'")
            return tokenizers['medical']

        return tokenizers[tokenizer]

    @property
    def tokenizer(self) -> Callable[[str], List[str]]:
        """Access tokenizer function."""
        return self._tokenizer

    @property
    def bm25(self) -> Optional[BM25Okapi]:
        """Access BM25 index."""
        return self._bm25

    @property
    def size(self) -> int:
        """Number of documents in the index."""
        return len(self._documents)

    def add_documents(
        self,
        documents: List[str],
        ids: List[str],
        metadata: Optional[List[Dict[str, Any]]] = None
    ) -> int:
        """Add documents to the index.

        Note: BM25 index is rebuilt on each add. For batch adding,
        collect all documents first and add in a single call.

        Args:
            documents: List of document text contents
            ids: List of unique document identifiers
            metadata: Optional list of metadata dictionaries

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

        # Tokenize new documents
        logger.info(f"Tokenizing {len(documents)} documents for BM25")
        new_tokenized = [self._tokenizer(doc) for doc in documents]

        # Add to corpus
        start_idx = len(self._documents)
        for i, (doc_id, content, meta, tokens) in enumerate(
            zip(ids, documents, metadata, new_tokenized)
        ):
            self._documents.append((doc_id, content, meta))
            self._tokenized_corpus.append(tokens)
            self._id_to_idx[doc_id] = start_idx + i

        # Rebuild BM25 index
        self._bm25 = BM25Okapi(
            self._tokenized_corpus,
            k1=self.config.k1,
            b=self.config.b,
            epsilon=self.config.epsilon
        )

        logger.info(f"Added {len(documents)} documents. Total: {self.size}")
        return len(documents)

    def search(
        self,
        query: str,
        top_k: int = 10,
        score_threshold: Optional[float] = None
    ) -> List[BM25SearchResult]:
        """Search the index using BM25.

        Args:
            query: Query text string
            top_k: Maximum number of results to return
            score_threshold: Minimum BM25 score threshold

        Returns:
            List of BM25SearchResult objects sorted by relevance
        """
        if self._bm25 is None or self.size == 0:
            logger.warning("Search on empty BM25 index")
            return []

        # Tokenize query
        query_tokens = self._tokenizer(query)

        if not query_tokens:
            logger.warning("Empty query after tokenization")
            return []

        # Get BM25 scores for all documents
        scores = self._bm25.get_scores(query_tokens)

        # Get top-k indices
        top_indices = scores.argsort()[::-1][:top_k]

        # Build results
        results = []
        for rank, idx in enumerate(top_indices, start=1):
            score = float(scores[idx])

            # Apply score threshold
            if score_threshold is not None and score < score_threshold:
                continue

            # Skip zero scores
            if score <= 0:
                continue

            doc_id, content, metadata = self._documents[idx]

            results.append(BM25SearchResult(
                id=doc_id,
                content=content,
                score=score,
                metadata=metadata,
                rank=rank
            ))

        return results

    def get_document(self, doc_id: str) -> Optional[BM25SearchResult]:
        """Retrieve a document by ID.

        Args:
            doc_id: Document identifier

        Returns:
            BM25SearchResult if found, None otherwise
        """
        if doc_id not in self._id_to_idx:
            return None

        idx = self._id_to_idx[doc_id]
        doc_id, content, metadata = self._documents[idx]

        return BM25SearchResult(
            id=doc_id,
            content=content,
            score=1.0,
            metadata=metadata,
            rank=0
        )

    def delete_documents(self, ids: List[str]) -> int:
        """Delete documents by ID and rebuild index.

        Args:
            ids: List of document IDs to delete

        Returns:
            Number of documents deleted
        """
        ids_to_delete = set(ids)
        original_count = len(self._documents)

        # Filter out deleted documents
        remaining_docs = []
        remaining_tokens = []
        for i, (doc_id, content, meta) in enumerate(self._documents):
            if doc_id not in ids_to_delete:
                remaining_docs.append((doc_id, content, meta))
                remaining_tokens.append(self._tokenized_corpus[i])

        deleted_count = original_count - len(remaining_docs)

        if deleted_count > 0:
            # Rebuild
            self._documents = remaining_docs
            self._tokenized_corpus = remaining_tokens
            self._id_to_idx = {
                doc_id: idx
                for idx, (doc_id, _, _) in enumerate(self._documents)
            }

            if self._documents:
                self._bm25 = BM25Okapi(
                    self._tokenized_corpus,
                    k1=self.config.k1,
                    b=self.config.b,
                    epsilon=self.config.epsilon
                )
            else:
                self._bm25 = None

        logger.info(f"Deleted {deleted_count} documents. Remaining: {self.size}")
        return deleted_count

    def save(self, path: Union[str, Path]) -> None:
        """Save index to disk.

        Creates:
        - {path}.bm25.pkl: BM25 index and tokenized corpus
        - {path}.docs.pkl: Document store
        - {path}.meta.json: Configuration

        Args:
            path: Base path for saving (without extension)
        """
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        # Save BM25 index and tokenized corpus
        bm25_path = str(path) + ".bm25.pkl"
        with open(bm25_path, 'wb') as f:
            pickle.dump({
                'bm25': self._bm25,
                'tokenized_corpus': self._tokenized_corpus
            }, f)

        # Save document store
        docs_path = str(path) + ".docs.pkl"
        with open(docs_path, 'wb') as f:
            pickle.dump(self._documents, f)

        # Save metadata
        meta_path = str(path) + ".meta.json"
        meta = {
            'tokenizer': self.config.tokenizer,
            'k1': self.config.k1,
            'b': self.config.b,
            'epsilon': self.config.epsilon,
            'num_documents': len(self._documents)
        }
        with open(meta_path, 'w') as f:
            json.dump(meta, f, indent=2)

        logger.info(f"Saved BM25 index to {path} ({self.size} documents)")

    def load(self, path: Union[str, Path]) -> None:
        """Load index from disk.

        Args:
            path: Base path (without extension)

        Raises:
            FileNotFoundError: If index files don't exist
        """
        path = Path(path)

        bm25_path = str(path) + ".bm25.pkl"
        docs_path = str(path) + ".docs.pkl"
        meta_path = str(path) + ".meta.json"

        # Verify files exist
        for p in [bm25_path, docs_path, meta_path]:
            if not os.path.exists(p):
                raise FileNotFoundError(f"Index file not found: {p}")

        # Load metadata
        with open(meta_path, 'r') as f:
            meta = json.load(f)

        self.config = BM25Config(
            tokenizer=meta['tokenizer'],
            k1=meta['k1'],
            b=meta['b'],
            epsilon=meta['epsilon']
        )
        self._tokenizer = self._get_tokenizer(self.config.tokenizer)

        # Load BM25 index
        with open(bm25_path, 'rb') as f:
            data = pickle.load(f)
            self._bm25 = data['bm25']
            self._tokenized_corpus = data['tokenized_corpus']

        # Load document store
        with open(docs_path, 'rb') as f:
            self._documents = pickle.load(f)

        # Rebuild ID lookup
        self._id_to_idx = {
            doc_id: idx
            for idx, (doc_id, _, _) in enumerate(self._documents)
        }

        logger.info(f"Loaded BM25 index from {path} ({self.size} documents)")

    def get_stats(self) -> Dict[str, Any]:
        """Get index statistics.

        Returns:
            Dictionary with index statistics
        """
        avg_doc_len = 0
        if self._tokenized_corpus:
            avg_doc_len = sum(len(t) for t in self._tokenized_corpus) / len(self._tokenized_corpus)

        return {
            'num_documents': self.size,
            'tokenizer': self.config.tokenizer,
            'k1': self.config.k1,
            'b': self.config.b,
            'avg_document_length': avg_doc_len,
            'vocabulary_size': len(set(
                token
                for tokens in self._tokenized_corpus
                for token in tokens
            )) if self._tokenized_corpus else 0
        }

    def clear(self) -> None:
        """Clear all documents from the index."""
        self._documents = []
        self._tokenized_corpus = []
        self._id_to_idx = {}
        self._bm25 = None
        logger.info("Cleared BM25 index")


# Convenience function
def create_bm25_backend(
    tokenizer: str = "medical",
    index_path: Optional[Path] = None
) -> BM25Backend:
    """Create a BM25 backend with common defaults.

    Args:
        tokenizer: Tokenizer type ("medical", "word_punct", "simple")
        index_path: Optional path to load existing index

    Returns:
        Configured BM25Backend instance
    """
    config = BM25Config(tokenizer=tokenizer)
    return BM25Backend(config=config, index_path=index_path)
