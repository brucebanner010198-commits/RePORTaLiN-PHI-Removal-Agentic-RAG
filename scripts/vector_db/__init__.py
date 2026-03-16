"""Document chunking utilities for RePORTaLiN.

This subpackage provides document chunking and PDF chunking for the
Phase 1–8 pipeline. FAISS indexing, BM25, sentence-transformers, and
related embedding/vector-search modules were removed in v0.12.

Package Architecture:
    **Document Chunking**:
        - clean_chunker.py: Trio chunking (dataset + PDF + dictionary) for indexing
        - pdf_chunking.py: PDF document chunking with structure awareness
        - jsonl_chunking_nl.py: NL text extraction and chunking (used by pdf_chunking)

Public API:
    - Chunk, chunk_trio, persist_chunks: Chunk the full Trio for indexing
    - PDFChunker, PDFChunk: PDF chunking with structure awareness

Example:
    >>> from scripts.vector_db import chunk_trio, persist_chunks
    >>> chunks = chunk_trio(dataset_dir, pdf_dir, dict_dir)  # doctest: +SKIP
    >>> persist_chunks(chunks, output_dir)                    # doctest: +SKIP

See Also:
    config.py: Chunking configuration (chunk size, overlap, strategy)
"""


# Lazy imports for performance
def __getattr__(name):
    """Lazy load modules on first access."""
    if name == "PDFChunker":
        from .pdf_chunking import PDFChunker

        return PDFChunker
    elif name == "PDFChunk":
        from .pdf_chunking import PDFChunk

        return PDFChunk
    elif name == "Chunk":
        from .clean_chunker import Chunk

        return Chunk
    elif name == "chunk_trio":
        from .clean_chunker import chunk_trio

        return chunk_trio
    elif name == "persist_chunks":
        from .clean_chunker import persist_chunks

        return persist_chunks
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    # PDF chunking (Phase 3)
    "PDFChunker",
    "PDFChunk",
    # Trio chunking for indexing (Phase 5)
    "Chunk",
    "chunk_trio",
    "persist_chunks",
]
