"""Retrieve top-k evidence chunks and assemble an EVIDENCE block.

Phase 6.1 (main.instructions.md §6.1):
  * Search an index and return ranked evidence with chunk text + provenance.
  * Hard-fail if index path is under data/raw/ or output/{study}/keyvault/.

.. note::
    FAISS and sentence-transformers were removed in v0.12.  The retrieval
    function now raises ``NotImplementedError`` until a replacement search
    backend is integrated.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from scripts.security.zone_guard import assert_not_keyvault, assert_not_raw
from scripts.utils import logging_system as log

__all__ = ["EvidenceChunk", "EvidenceBlock", "retrieve_evidence"]

logger = log.get_logger(__name__)


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EvidenceChunk:
    """Single retrieved chunk with score and provenance."""

    chunk_id: str
    text: str
    score: float
    source_file: str
    source_type: str
    record_index: int
    chunk_seq: int
    doc_id: str


@dataclass(frozen=True, slots=True)
class EvidenceBlock:
    """Top-k evidence assembled for downstream LLM prompt."""

    chunks: tuple[EvidenceChunk, ...]
    query: str

    @property
    def texts(self) -> list[str]:
        return [c.text for c in self.chunks]

    def to_prompt_block(self) -> str:
        """Format as a numbered EVIDENCE block for LLM context injection."""
        parts: list[str] = []
        for i, c in enumerate(self.chunks, 1):
            parts.append(
                f"[{i}] (chunk_id={c.chunk_id}, source={c.source_file}, "
                f"type={c.source_type})\n{c.text}"
            )
        return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def retrieve_evidence(
    query: str,
    index_dir: str | Path,
    *,
    top_k: int = 5,
    model_name: str | None = None,
    index_filename: str = "clean.faiss",
    meta_filename: str = "clean_meta.json",
) -> EvidenceBlock:
    """Retrieve evidence chunks for *query*.

    .. deprecated:: 0.12
        FAISS and sentence-transformers were removed.  This function raises
        ``NotImplementedError`` until a replacement backend is wired in.

    Args:
        query: User question (post-PHI-gate).
        index_dir: Directory containing index + sidecar metadata.
        top_k: Number of chunks to retrieve.
        model_name: Embedding model (unused after v0.12 removal).
        index_filename: Index filename.
        meta_filename: Sidecar metadata filename.

    Raises:
        NotImplementedError: Always — vector search backend removed in v0.12.
    """
    index_dir = Path(index_dir)
    assert_not_raw(index_dir)
    assert_not_keyvault(index_dir)

    raise NotImplementedError(
        "FAISS/sentence-transformers vector search was removed in v0.12. "
        "Integrate a replacement search backend to restore retrieval."
    )
