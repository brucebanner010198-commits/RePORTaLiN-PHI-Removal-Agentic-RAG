from __future__ import annotations

import json
import logging
import pickle
import tempfile
from pathlib import Path

from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings
from rank_bm25 import BM25Okapi

import config
from scripts.security.secure_env import assert_output_zone
from scripts.vector_db.clean_chunker import chunk_trio_bundle

logger = logging.getLogger(__name__)

_BM25_FILENAME = "bm25_index.pkl"
_CORPUS_FILENAME = "corpus.json"


def _tokenize(text: str) -> list[str]:
    """Simple whitespace tokenizer for BM25."""
    return text.lower().split()


def build_and_save_index(
    trio_bundle_dir: str | Path | None = None,
    vector_db_dir: str | Path | None = None,
) -> None:
    """Build FAISS + BM25 indices from the trio bundle and persist to disk.

    Args:
        trio_bundle_dir: Path to trio_bundle/ (defaults to config.TRIO_BUNDLE_DIR).
        vector_db_dir: Output path for indices (defaults to config.VECTOR_DB_DIR).
    """
    bundle_path = Path(trio_bundle_dir or config.TRIO_BUNDLE_DIR).resolve()
    db_path = Path(vector_db_dir or config.VECTOR_DB_DIR).resolve()
    assert_output_zone(db_path)

    logger.info("Building index from %s → %s", bundle_path, db_path)

    # 1. Chunk
    docs = chunk_trio_bundle(bundle_path)
    if not docs:
        logger.error("No documents to index — aborting")
        return

    # 2. Embed + FAISS
    embeddings = HuggingFaceEmbeddings(model_name=config.EMBEDDING_MODEL)
    faiss_store = FAISS.from_documents(docs, embeddings)

    # 3. BM25
    corpus_texts = [doc.page_content for doc in docs]
    tokenized = [_tokenize(t) for t in corpus_texts]
    bm25 = BM25Okapi(tokenized)

    # 4. Atomic save — write to temp dir, then rename
    tmp_dir = tempfile.mkdtemp(prefix="rpln_idx_", dir=db_path.parent)
    tmp_path = Path(tmp_dir)

    try:
        # FAISS index
        faiss_store.save_local(str(tmp_path / "faiss"))

        # BM25 index
        with open(tmp_path / _BM25_FILENAME, "wb") as f:
            pickle.dump(bm25, f)

        # Corpus (for BM25 reconstruction)
        with open(tmp_path / _CORPUS_FILENAME, "w", encoding="utf-8") as f:
            json.dump(corpus_texts, f, ensure_ascii=False)

        # Atomic swap
        final_path = db_path
        if final_path.exists():
            backup = final_path.with_suffix(".old")
            if backup.exists():
                import shutil

                shutil.rmtree(backup)
            final_path.rename(backup)

        tmp_path.rename(final_path)
        logger.info(
            "Index saved: %d documents, FAISS + BM25 at %s",
            len(docs),
            final_path,
        )
    except Exception:
        # Cleanup temp on failure
        import shutil

        shutil.rmtree(tmp_path, ignore_errors=True)
        raise


def load_index(
    vector_db_dir: str | Path | None = None,
) -> tuple[FAISS, BM25Okapi, list[str]]:
    """Load persisted FAISS + BM25 indices.

    Args:
        vector_db_dir: Path to the index directory.

    Returns:
        Tuple of (FAISS vectorstore, BM25Okapi index, corpus texts).

    Raises:
        FileNotFoundError: If index directory or files don't exist.
    """
    db_path = Path(vector_db_dir or config.VECTOR_DB_DIR).resolve()
    if not db_path.exists():
        raise FileNotFoundError(f"Index directory not found: {db_path}")

    embeddings = HuggingFaceEmbeddings(model_name=config.EMBEDDING_MODEL)
    faiss_store = FAISS.load_local(
        str(db_path / "faiss"),
        embeddings,
        allow_dangerous_deserialization=True,
    )

    with open(db_path / _BM25_FILENAME, "rb") as f:
        bm25: BM25Okapi = pickle.load(f)  # noqa: S301

    with open(db_path / _CORPUS_FILENAME, encoding="utf-8") as f:
        corpus: list[str] = json.load(f)

    logger.info("Loaded index from %s: %d docs", db_path, len(corpus))
    return faiss_store, bm25, corpus
