"""RAG (Retrieval-Augmented Generation) module for RePORTaLiN.

This package provides evidence retrieval from a FAISS index built from
clean-zone study chunks. The evidence retriever is used by the query
pipeline to fetch top-k chunks for LLM context injection.

Module Contents:
    - EvidenceChunk: Single retrieved chunk with score and provenance
    - EvidenceBlock: Top-k evidence assembled for LLM prompt
    - retrieve_evidence: Search FAISS index and return EvidenceBlock
    - load_study_index: Load and cache a study FAISS index
"""

from .evidence_retriever import EvidenceBlock, EvidenceChunk, load_study_index, retrieve_evidence

__all__ = [
    "EvidenceBlock",
    "EvidenceChunk",
    "load_study_index",
    "retrieve_evidence",
]
