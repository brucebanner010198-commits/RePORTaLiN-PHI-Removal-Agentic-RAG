"""Canonical vector-db package for RePORTaLiN.

This package contains the active chunking and indexing layer for the
single-study, privacy-first, local-first runtime. It exposes:

- ``Chunk`` / ``chunk_trio`` / ``persist_chunks`` from ``clean_chunker``
- ``TextChunk`` / ``TextChunker`` base classes used by PDF chunking
- ``PDFChunk`` / ``PDFChunker`` / ``PDFChunkingError`` from ``pdf_chunking``
- ``ChunkMeta`` / ``StudyIndex`` / embedding-index helpers from ``embedder``
- explicit validation errors for chunking and embedding/indexing

Design rules:
  - Clean-Trio chunking is the only supported study chunking path.
  - PDF chunking is deterministic and metadata-safe.
  - Embedding/indexing only operates on clean-zone chunks.
  - This package must not expose legacy or alternate vector-db entry points.
"""

from .clean_chunker import (
    Chunk,
    ChunkingError,
    TextChunk,
    TextChunker,
    chunk_trio,
    generate_form_summary_chunks,
    load_field_map_from_dictionary,
    persist_chunks,
)
from .embedder import (
    DEFAULT_EMBEDDING_MODEL,
    ChunkMeta,
    EmbeddingIndexError,
    StudyIndex,
    build_and_persist_index,
    build_faiss_index,
    embed_chunks,
    load_chunks_jsonl,
    load_faiss_index,
    persist_index,
)
from .pdf_chunking import PDFChunk, PDFChunker, PDFChunkingError

__all__ = [
    "Chunk",
    "ChunkingError",
    "chunk_trio",
    "generate_form_summary_chunks",
    "load_field_map_from_dictionary",
    "persist_chunks",
    "TextChunk",
    "TextChunker",
    "PDFChunk",
    "PDFChunker",
    "PDFChunkingError",
    "ChunkMeta",
    "DEFAULT_EMBEDDING_MODEL",
    "EmbeddingIndexError",
    "StudyIndex",
    "build_and_persist_index",
    "build_faiss_index",
    "embed_chunks",
    "load_chunks_jsonl",
    "load_faiss_index",
    "persist_index",
]
