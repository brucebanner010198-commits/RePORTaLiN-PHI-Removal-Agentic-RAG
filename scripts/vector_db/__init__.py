"""Vector database subsystem for RePORTaLiN.

Provides document chunking (clean_chunker) and index building (indexer)
for the hybrid FAISS (dense) + BM25 (sparse) retrieval backend.
"""

from .clean_chunker import chunk_trio_bundle
from .indexer import build_and_save_index, load_index

__all__ = ["build_and_save_index", "chunk_trio_bundle", "load_index"]
