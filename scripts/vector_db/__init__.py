"""Document chunking and embedding utilities for RePORTaLiN.

This subpackage provides document chunking, embedding, and FAISS index
building for the RePORTaLiN pipeline.

Package Architecture:
    **Document Chunking**:
        - clean_chunker.py: Trio chunking (dataset + PDF + dictionary) for indexing
        - pdf_chunking.py: PDF document chunking with structure awareness
        - jsonl_chunking_nl.py: NL text extraction and chunking (used by pdf_chunking)

    **Embedding & Indexing (Phase 10)**:
        - embedder.py: Embed chunks with sentence-transformers, build FAISS index

Public API:
    - Chunk, chunk_trio, persist_chunks: Chunk the full Trio for indexing
    - PDFChunker, PDFChunk: PDF chunking with structure awareness
    - build_and_persist_index, load_faiss_index, StudyIndex: FAISS index operations

Example:
    >>> from scripts.vector_db import chunk_trio, persist_chunks
    >>> chunks = chunk_trio(dataset_dir, pdf_dir, dict_dir)  # doctest: +SKIP
    >>> persist_chunks(chunks, output_dir)                    # doctest: +SKIP

    >>> from scripts.vector_db.embedder import build_and_persist_index
    >>> idx = build_and_persist_index(chunks_path, index_dir)  # doctest: +SKIP

See Also:
    config.py: Chunking and embedding configuration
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
    elif name in ("build_and_persist_index", "load_faiss_index", "StudyIndex"):
        from . import embedder

        return getattr(embedder, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    # PDF chunking (Phase 3)
    "PDFChunker",
    "PDFChunk",
    # Trio chunking for indexing (Phase 5)
    "Chunk",
    "chunk_trio",
    "persist_chunks",
    # Embedding & FAISS index (Phase 10)
    "build_and_persist_index",
    "load_faiss_index",
    "StudyIndex",
]
