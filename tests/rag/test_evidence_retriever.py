"""Tests for Phase 6: Evidence retrieval from FAISS index.

Coverage:
  1. Zone guardrails (rejects raw, rejects keyvault).
  2. Missing index raises FileNotFoundError.
  3. EvidenceBlock formatting.
  4. End-to-end: build index → retrieve → verify provenance.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Generator
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.rag.evidence_retriever import EvidenceBlock, EvidenceChunk, retrieve_evidence
from scripts.security.zone_guard import ZoneViolationError

_FAISS_AVAILABLE = False
try:
    import faiss  # noqa: F401

    _FAISS_AVAILABLE = True
except ImportError:
    pass

_ST_AVAILABLE = False
try:
    from sentence_transformers import SentenceTransformer  # noqa: F401

    _ST_AVAILABLE = True
except ImportError:
    pass

needs_deps = pytest.mark.skipif(
    not (_FAISS_AVAILABLE and _ST_AVAILABLE),
    reason="faiss-cpu and/or sentence-transformers not installed",
)


# ===================================================================
# Fixtures
# ===================================================================


@pytest.fixture()
def raw_zone(tmp_path: Path) -> Generator[Path, None, None]:
    raw = tmp_path / "data" / "raw" / "Study"
    raw.mkdir(parents=True)
    import scripts.security.zone_guard as zg

    orig = zg._RAW_MARKER
    zg._RAW_MARKER = os.path.realpath(str(tmp_path / "data" / "raw"))
    yield raw
    zg._RAW_MARKER = orig


@pytest.fixture()
def keyvault_zone(tmp_path: Path) -> Generator[Path, None, None]:
    kv = tmp_path / "data" / "keyvault" / "Study"
    kv.mkdir(parents=True)
    import scripts.security.zone_guard as zg

    orig = zg._KEYVAULT_MARKER
    zg._KEYVAULT_MARKER = os.path.realpath(str(tmp_path / "data" / "keyvault"))
    yield kv
    zg._KEYVAULT_MARKER = orig


@pytest.fixture()
def built_index(tmp_path: Path) -> Generator[Path, None, None]:
    """Build a small FAISS index for retrieval tests."""
    if not _FAISS_AVAILABLE or not _ST_AVAILABLE:
        pytest.skip("faiss/sentence-transformers required")

    # Monkey-patch clean zone so chunker works
    clean = tmp_path / "data" / "clean" / "jsonl" / "Study"
    clean.mkdir(parents=True)
    import scripts.security.zone_guard as zg

    orig_clean = zg._CLEAN_MARKER
    zg._CLEAN_MARKER = os.path.realpath(str(tmp_path / "data" / "clean"))

    # Write sample JSONL
    records = [
        {"source_type": "dataset", "SUBJID": "P001", "AGE": 45, "TB_STATUS": "positive"},
        {"source_type": "dataset", "SUBJID": "P002", "AGE": 32, "TB_STATUS": "negative"},
        {
            "source_type": "pdf",
            "doc_id": "CRF",
            "text": "Enrollment form with SUBJID and AGE fields.",
        },
    ]
    (clean / "data.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n",
        encoding="utf-8",
    )

    from scripts.vector_db.clean_chunker import chunk_clean_jsonl
    from scripts.vector_db.faiss_indexer import build_faiss_index

    chunks = chunk_clean_jsonl(clean)
    idx_dir = tmp_path / "data" / "index" / "Study"
    build_faiss_index(chunks, idx_dir)

    zg._CLEAN_MARKER = orig_clean
    yield idx_dir


# ===================================================================
# Zone guardrails
# ===================================================================


class TestRetrieverGuardrails:
    def test_rejects_raw_zone(self, raw_zone: Path) -> None:
        with pytest.raises(ZoneViolationError, match="raw"):
            retrieve_evidence("test query", raw_zone)

    def test_rejects_keyvault_zone(self, keyvault_zone: Path) -> None:
        with pytest.raises(ZoneViolationError, match="[Kk]eyvault"):
            retrieve_evidence("test query", keyvault_zone)

    def test_missing_index_raises(self, tmp_path: Path) -> None:
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()
        with pytest.raises(FileNotFoundError):
            retrieve_evidence("test", empty_dir)


# ===================================================================
# EvidenceBlock formatting
# ===================================================================


class TestEvidenceBlock:
    def test_texts_property(self) -> None:
        c1 = EvidenceChunk("id1", "text one", 0.9, "f.jsonl", "dataset", 0, 0, "")
        c2 = EvidenceChunk("id2", "text two", 0.8, "f.jsonl", "pdf", 1, 0, "")
        block = EvidenceBlock(chunks=(c1, c2), query="test")
        assert block.texts == ["text one", "text two"]

    def test_to_prompt_block(self) -> None:
        c = EvidenceChunk("abc", "Sample text", 0.95, "f.jsonl", "dataset", 0, 0, "")
        block = EvidenceBlock(chunks=(c,), query="q")
        prompt = block.to_prompt_block()
        assert "chunk_id=abc" in prompt
        assert "Sample text" in prompt
        assert "[1]" in prompt


# ===================================================================
# End-to-end retrieval
# ===================================================================


@needs_deps
class TestRetrievalRoundTrip:
    def test_returns_evidence_block(self, built_index: Path) -> None:
        result = retrieve_evidence("TB positive patient", built_index, top_k=3)
        assert isinstance(result, EvidenceBlock)
        assert len(result.chunks) > 0

    def test_provenance_populated(self, built_index: Path) -> None:
        result = retrieve_evidence("enrollment AGE", built_index, top_k=3)
        for c in result.chunks:
            assert c.chunk_id
            assert c.source_file
            assert c.source_type in ("dataset", "pdf", "unknown")

    def test_scores_descending(self, built_index: Path) -> None:
        result = retrieve_evidence("SUBJID AGE", built_index, top_k=5)
        scores = [c.score for c in result.chunks]
        assert scores == sorted(scores, reverse=True)

    def test_top_k_respected(self, built_index: Path) -> None:
        result = retrieve_evidence("test", built_index, top_k=1)
        assert len(result.chunks) <= 1
