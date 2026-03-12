"""RAG (Retrieval-Augmented Generation) module for RePORTaLiN.

This package provides evidence retrieval from an index built from
clean-zone JSONL.  The evidence retriever is used by the query
pipeline (Phase 7) to fetch top-k chunks for LLM context injection.

.. note::
    FAISS and sentence-transformers were removed in v0.12.
    ``retrieve_evidence`` currently raises ``NotImplementedError``
    until a replacement search backend is integrated.

Module Contents:
    - EvidenceChunk: Single retrieved chunk with score and provenance
    - EvidenceBlock: Top-k evidence assembled for LLM prompt
    - retrieve_evidence: Search index and return EvidenceBlock
"""

from .evidence_retriever import EvidenceBlock, EvidenceChunk, retrieve_evidence

__all__ = [
    "EvidenceBlock",
    "EvidenceChunk",
    "retrieve_evidence",
]
