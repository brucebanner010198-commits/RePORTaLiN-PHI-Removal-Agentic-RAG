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

"""Canonical retrieval package for RePORTaLiN.

This package exposes the active FAISS-backed retrieval boundary for the
single-study, privacy-first, local-first runtime. Its public surface is kept
intentionally narrow:

- ``EvidenceChunk``: one retrieved clean-zone chunk with score and provenance
- ``EvidenceBlock``: deterministic evidence bundle for prompt injection
- ``EvidenceRetrieverError``: explicit retrieval validation error
- ``load_study_index``: cached study-index loader
- ``retrieve_evidence``: canonical top-k retrieval entry point

Design rules:
- This package must expose only the current retrieval path.
- Retrieval operates on clean-zone study indexes only.
- Package exports should match the live runtime contract, not legacy phase labels.
"""

from .evidence_retriever import (
    EvidenceBlock,
    EvidenceChunk,
    EvidenceRetrieverError,
    load_study_index,
    retrieve_evidence,
)

__all__ = [
    "EvidenceBlock",
    "EvidenceChunk",
    "EvidenceRetrieverError",
    "load_study_index",
    "retrieve_evidence",
]
