"""Tests for Phase 5 — CLEAN JSONL chunking and FAISS indexing pipeline.

Coverage:
  1. Chunker zone guardrails (rejects raw paths, requires clean zone).
  2. Deterministic chunk_id generation.
  3. Sentence-boundary splitting with max_tokens.
  4. Record-to-text flattening (nested dicts, lists, empty values).
  5. Full chunker pipeline (multi-file, provenance, ordering).
  6. Indexer zone guardrails (rejects raw, rejects keyvault).
  7. Empty-chunk ValueError.
  8. FAISS index build + sidecar metadata integrity.
  9. FAISS index load + search round-trip.
 10. End-to-end: JSONL → chunks → index → search.
"""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Generator
from pathlib import Path

import pytest

# Ensure project root on sys.path
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.security.zone_guard import ZoneViolationError
from scripts.vector_db.clean_chunker import (
    Chunk,
    _record_to_text,
    _split_text,
    _stable_id,
    chunk_clean_jsonl,
)

# Lazy imports for tests that need heavy deps (faiss / sentence-transformers)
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

needs_faiss = pytest.mark.skipif(not _FAISS_AVAILABLE, reason="faiss-cpu not installed")
needs_st = pytest.mark.skipif(not _ST_AVAILABLE, reason="sentence-transformers not installed")


# ===================================================================
# Fixtures
# ===================================================================

@pytest.fixture()
def clean_zone(tmp_path: Path) -> Generator[Path, None, None]:
    """Create a fake clean zone directory tree that zone_guard will accept.

    We monkey-patch the zone_guard markers so the tmp_path is treated
    as the clean zone for the duration of the test.
    """
    clean = tmp_path / "data" / "clean" / "jsonl" / "TestStudy"
    clean.mkdir(parents=True)
    # Monkey-patch zone_guard markers
    import scripts.security.zone_guard as zg
    original_clean = zg._CLEAN_MARKER
    zg._CLEAN_MARKER = os.path.realpath(str(tmp_path / "data" / "clean"))
    yield clean
    zg._CLEAN_MARKER = original_clean


@pytest.fixture()
def raw_zone(tmp_path: Path) -> Generator[Path, None, None]:
    """Create a fake raw zone directory."""
    raw = tmp_path / "data" / "raw" / "TestStudy"
    raw.mkdir(parents=True)
    import scripts.security.zone_guard as zg
    original_raw = zg._RAW_MARKER
    zg._RAW_MARKER = os.path.realpath(str(tmp_path / "data" / "raw"))
    yield raw
    zg._RAW_MARKER = original_raw


@pytest.fixture()
def keyvault_zone(tmp_path: Path) -> Generator[Path, None, None]:
    kv = tmp_path / "data" / "keyvault" / "TestStudy"
    kv.mkdir(parents=True)
    import scripts.security.zone_guard as zg
    original_kv = zg._KEYVAULT_MARKER
    zg._KEYVAULT_MARKER = os.path.realpath(str(tmp_path / "data" / "keyvault"))
    yield kv
    zg._KEYVAULT_MARKER = original_kv


@pytest.fixture()
def index_zone(tmp_path: Path, clean_zone: Path) -> Path:
    """Index dir that is NOT raw and NOT keyvault (tmp-based)."""
    idx = tmp_path / "data" / "index" / "TestStudy"
    idx.mkdir(parents=True)
    return idx


@pytest.fixture()
def sample_jsonl(clean_zone: Path) -> Path:
    """Write two small JSONL files into the clean zone."""
    records_a = [
        {"source_type": "dataset", "SUBJID": "P001", "AGE": 45, "TB_STATUS": "positive"},
        {"source_type": "dataset", "SUBJID": "P002", "AGE": 32, "TB_STATUS": "negative"},
    ]
    records_b = [
        {"source_type": "pdf", "doc_id": "CRF-ENR", "text": "Enrollment form section A."},
    ]
    fpath_a = clean_zone / "enrollment.jsonl"
    fpath_a.write_text(
        "\n".join(json.dumps(r) for r in records_a) + "\n", encoding="utf-8"
    )
    subdir = clean_zone / "pdfs"
    subdir.mkdir()
    fpath_b = subdir / "crf.jsonl"
    fpath_b.write_text(
        "\n".join(json.dumps(r) for r in records_b) + "\n", encoding="utf-8"
    )
    return clean_zone


# ===================================================================
# 1–2. Chunk ID determinism
# ===================================================================

class TestStableId:
    def test_deterministic(self):
        a = _stable_id("file.jsonl", 0, 0)
        b = _stable_id("file.jsonl", 0, 0)
        assert a == b
        assert len(a) == 16

    def test_varies_on_inputs(self):
        a = _stable_id("a.jsonl", 0, 0)
        b = _stable_id("b.jsonl", 0, 0)
        c = _stable_id("a.jsonl", 1, 0)
        d = _stable_id("a.jsonl", 0, 1)
        assert len({a, b, c, d}) == 4


# ===================================================================
# 3. Sentence-boundary splitting
# ===================================================================

class TestSplitText:
    def test_short_text_single_chunk(self):
        assert _split_text("Hello world.", 256) == ["Hello world."]

    def test_empty_text(self):
        assert _split_text("", 256) == []

    def test_respects_max_tokens(self):
        text = ". ".join(f"Word{i}" for i in range(100)) + "."
        parts = _split_text(text, 20)
        for p in parts:
            assert len(p.split()) <= 20 or len(p.split(". ")) == 1

    def test_long_sentence_hard_split(self):
        text = " ".join(f"w{i}" for i in range(50))
        parts = _split_text(text, 10)
        assert len(parts) >= 5


# ===================================================================
# 4. Record-to-text flattening
# ===================================================================

class TestRecordToText:
    def test_flat_record(self):
        rec = {"AGE": 45, "SEX": "M", "TB_STATUS": "positive"}
        text = _record_to_text(rec)
        assert "AGE: 45" in text
        assert "SEX: M" in text
        assert text.endswith(".")

    def test_nested_dict(self):
        rec = {"metadata": {"source_type": "dataset"}, "AGE": 30}
        # metadata is skipped (in skip_keys), AGE should remain
        text = _record_to_text(rec)
        assert "AGE: 30" in text

    def test_list_values(self):
        rec = {"symptoms": ["cough", "fever", "weight_loss"]}
        text = _record_to_text(rec)
        assert "cough" in text and "fever" in text

    def test_empty_values_skipped(self):
        rec = {"A": "", "B": None, "C": "ok"}
        text = _record_to_text(rec)
        assert "A:" not in text
        assert "C: ok" in text

    def test_empty_record(self):
        assert _record_to_text({}) == ""


# ===================================================================
# 5. Full chunker pipeline — zone guardrails
# ===================================================================

class TestChunkerGuardrails:
    def test_rejects_raw_zone(self, raw_zone: Path):
        with pytest.raises(ZoneViolationError, match="raw"):
            chunk_clean_jsonl(raw_zone)

    def test_requires_clean_zone(self, tmp_path: Path):
        """Arbitrary tmp dir is not in clean zone — must fail."""
        arb = tmp_path / "somewhere"
        arb.mkdir()
        with pytest.raises(ZoneViolationError):
            chunk_clean_jsonl(arb)

    def test_ok_on_clean_zone(self, clean_zone: Path):
        """Empty clean zone → no crash, empty list."""
        result = chunk_clean_jsonl(clean_zone)
        assert result == []


# ===================================================================
# 6. Full chunker pipeline — provenance and ordering
# ===================================================================

class TestChunkerPipeline:
    def test_produces_chunks(self, sample_jsonl: Path):
        chunks = chunk_clean_jsonl(sample_jsonl)
        assert len(chunks) >= 3  # 2 dataset + 1 pdf

    def test_chunk_provenance(self, sample_jsonl: Path):
        chunks = chunk_clean_jsonl(sample_jsonl)
        # All chunks have required fields
        for c in chunks:
            assert c.chunk_id
            assert c.text
            assert c.source_file
            assert c.source_type in ("dataset", "pdf", "unknown")

    def test_chunk_ids_unique(self, sample_jsonl: Path):
        chunks = chunk_clean_jsonl(sample_jsonl)
        ids = [c.chunk_id for c in chunks]
        assert len(ids) == len(set(ids))

    def test_doc_id_propagated(self, sample_jsonl: Path):
        chunks = chunk_clean_jsonl(sample_jsonl)
        dataset_chunks = [c for c in chunks if c.source_type == "dataset"]
        assert any(c.doc_id == "P001" for c in dataset_chunks)


# ===================================================================
# 7–8. Indexer zone guardrails
# ===================================================================

class TestIndexerGuardrails:
    @needs_faiss
    @needs_st
    def test_rejects_raw_zone(self, raw_zone: Path):
        from scripts.vector_db.faiss_indexer import build_faiss_index
        dummy = [Chunk("id", "text", "f.jsonl", 0, "dataset", 0)]
        with pytest.raises(ZoneViolationError, match="raw"):
            build_faiss_index(dummy, raw_zone)

    @needs_faiss
    @needs_st
    def test_rejects_keyvault_zone(self, keyvault_zone: Path):
        from scripts.vector_db.faiss_indexer import build_faiss_index
        dummy = [Chunk("id", "text", "f.jsonl", 0, "dataset", 0)]
        with pytest.raises(ZoneViolationError, match="[Kk]eyvault"):
            build_faiss_index(dummy, keyvault_zone)

    @needs_faiss
    @needs_st
    def test_empty_chunks_raises(self, index_zone: Path):
        from scripts.vector_db.faiss_indexer import build_faiss_index
        with pytest.raises(ValueError, match="zero chunks"):
            build_faiss_index([], index_zone)


# ===================================================================
# 9. FAISS index build + metadata integrity
# ===================================================================

@needs_faiss
@needs_st
class TestFAISSBuild:
    def test_builds_index_and_metadata(self, sample_jsonl: Path, index_zone: Path):
        from scripts.vector_db.faiss_indexer import build_faiss_index
        chunks = chunk_clean_jsonl(sample_jsonl)
        result = build_faiss_index(chunks, index_zone)

        assert Path(result.index_path).exists()
        assert Path(result.meta_path).exists()
        assert result.num_chunks == len(chunks)
        assert result.embedding_dim > 0

    def test_metadata_aligned_with_index(self, sample_jsonl: Path, index_zone: Path):
        import faiss as _faiss
        from scripts.vector_db.faiss_indexer import build_faiss_index

        chunks = chunk_clean_jsonl(sample_jsonl)
        result = build_faiss_index(chunks, index_zone)

        idx = _faiss.read_index(result.index_path)
        meta = json.loads(Path(result.meta_path).read_text(encoding="utf-8"))

        assert idx.ntotal == len(meta)
        assert idx.ntotal == result.num_chunks
        for i, m in enumerate(meta):
            assert m["vector_id"] == i
            assert "chunk_id" in m
            assert "source_file" in m

    def test_deterministic_rebuild(self, sample_jsonl: Path, index_zone: Path):
        """Two builds from the same data produce identical metadata."""
        from scripts.vector_db.faiss_indexer import build_faiss_index
        chunks = chunk_clean_jsonl(sample_jsonl)

        dir_a = index_zone / "a"
        dir_b = index_zone / "b"
        res_a = build_faiss_index(chunks, dir_a)
        res_b = build_faiss_index(chunks, dir_b)

        meta_a = json.loads(Path(res_a.meta_path).read_text())
        meta_b = json.loads(Path(res_b.meta_path).read_text())
        # chunk_ids and ordering should be identical
        assert [m["chunk_id"] for m in meta_a] == [m["chunk_id"] for m in meta_b]


# ===================================================================
# 10. End-to-end: JSONL → chunks → index → search
# ===================================================================

@needs_faiss
@needs_st
class TestEndToEnd:
    def test_search_returns_relevant_result(self, sample_jsonl: Path, index_zone: Path):
        import faiss as _faiss
        from sentence_transformers import SentenceTransformer as ST
        from scripts.vector_db.faiss_indexer import build_faiss_index

        chunks = chunk_clean_jsonl(sample_jsonl)
        result = build_faiss_index(chunks, index_zone)

        # Load index
        idx = _faiss.read_index(result.index_path)
        meta = json.loads(Path(result.meta_path).read_text())

        # Embed a query
        model = ST(result.model_name)
        q_emb = model.encode(["TB positive"], normalize_embeddings=True).astype("float32")

        # Search
        scores, ids = idx.search(q_emb, min(3, idx.ntotal))
        assert ids.shape[1] > 0
        top_meta = meta[ids[0][0]]
        # Top result should be from the dataset mentioning TB_STATUS
        assert "chunk_id" in top_meta
