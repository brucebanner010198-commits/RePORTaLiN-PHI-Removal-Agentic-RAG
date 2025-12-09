#!/usr/bin/env python3
"""Migration script from ChromaDB/Qdrant to FAISS/BM25 hybrid search.

This script migrates existing vector data from the legacy ChromaDB or Qdrant
backends to the new FAISS + BM25 hybrid search infrastructure introduced in
RePORTaLiN v2.0.

Migration Steps:
    1. Export documents from ChromaDB/Qdrant collections
    2. Re-embed documents using bge-m3 model (1024 dimensions)
    3. Build FAISS indexes with embeddings
    4. Build BM25 indexes with medical tokenization
    5. Verify migration integrity
    6. Generate migration report

Usage:
    # Dry run (no changes)
    python -m scripts.utils.migrate_to_faiss --dry-run

    # Full migration
    python -m scripts.utils.migrate_to_faiss

    # Migrate specific collection
    python -m scripts.utils.migrate_to_faiss --collection Indo-VAP_pdf_forms

    # Skip verification (faster)
    python -m scripts.utils.migrate_to_faiss --skip-verify

Requirements:
    - faiss-cpu or faiss-gpu installed
    - rank_bm25 installed
    - sentence-transformers installed
    - Existing ChromaDB or Qdrant data in output/vector_db/

See Also:
    - scripts/vector_db/faiss_backend.py: New FAISS backend
    - scripts/vector_db/bm25_backend.py: New BM25 backend
    - config.py: Migration paths configuration
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import config

logger = logging.getLogger(__name__)


def setup_logging(verbose: bool = False) -> None:
    """Configure logging for migration script."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format='%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )


def export_chromadb_collection(
    collection_name: str,
    chroma_path: str
) -> Tuple[List[str], List[str], List[Dict[str, Any]]]:
    """Export documents from ChromaDB collection.

    Args:
        collection_name: Name of the collection to export
        chroma_path: Path to ChromaDB storage

    Returns:
        Tuple of (ids, documents, metadatas)
    """
    try:
        import chromadb
        from chromadb.config import Settings
    except ImportError:
        raise ImportError("chromadb is required for migration. Install with: pip install chromadb")

    logger.info(f"Exporting ChromaDB collection: {collection_name}")

    client = chromadb.PersistentClient(
        path=chroma_path,
        settings=Settings(anonymized_telemetry=False)
    )

    try:
        collection = client.get_collection(collection_name)
    except Exception as e:
        logger.warning(f"Collection {collection_name} not found: {e}")
        return [], [], []

    # Get all documents
    results = collection.get(
        include=["documents", "metadatas"]
    )

    ids = results.get("ids", [])
    documents = results.get("documents", [])
    metadatas = results.get("metadatas", [])

    # Handle None values
    documents = [d or "" for d in documents]
    metadatas = [m or {} for m in metadatas]

    logger.info(f"Exported {len(ids)} documents from {collection_name}")
    return ids, documents, metadatas


def export_qdrant_collection(
    collection_name: str,
    qdrant_path: str
) -> Tuple[List[str], List[str], List[Dict[str, Any]]]:
    """Export documents from Qdrant collection.

    Args:
        collection_name: Name of the collection to export
        qdrant_path: Path to Qdrant storage

    Returns:
        Tuple of (ids, documents, metadatas)
    """
    try:
        from qdrant_client import QdrantClient
    except ImportError:
        raise ImportError("qdrant-client is required. Install with: pip install qdrant-client")

    logger.info(f"Exporting Qdrant collection: {collection_name}")

    client = QdrantClient(path=qdrant_path)

    try:
        # Check if collection exists
        collections = [c.name for c in client.get_collections().collections]
        if collection_name not in collections:
            logger.warning(f"Collection {collection_name} not found in Qdrant")
            return [], [], []

        # Scroll through all points
        ids = []
        documents = []
        metadatas = []

        offset = None
        batch_size = 100

        while True:
            results = client.scroll(
                collection_name=collection_name,
                limit=batch_size,
                offset=offset,
                with_payload=True,
                with_vectors=False
            )

            points, next_offset = results

            if not points:
                break

            for point in points:
                ids.append(str(point.id))
                payload = point.payload or {}
                documents.append(payload.get("document", payload.get("text", "")))

                # Extract metadata (exclude document content)
                meta = {k: v for k, v in payload.items() if k not in ("document", "text")}
                metadatas.append(meta)

            if next_offset is None:
                break
            offset = next_offset

        logger.info(f"Exported {len(ids)} documents from {collection_name}")
        return ids, documents, metadatas

    except Exception as e:
        logger.warning(f"Failed to export Qdrant collection {collection_name}: {e}")
        return [], [], []


def build_faiss_index(
    ids: List[str],
    documents: List[str],
    metadatas: List[Dict[str, Any]],
    output_path: str,
    embedding_model: str = "BAAI/bge-m3"
) -> Dict[str, Any]:
    """Build FAISS index from documents.

    Args:
        ids: Document IDs
        documents: Document texts
        metadatas: Document metadatas
        output_path: Path to save index
        embedding_model: Embedding model name

    Returns:
        Index statistics
    """
    from scripts.vector_db.faiss_backend import FAISSBackend, FAISSConfig

    logger.info(f"Building FAISS index with {len(documents)} documents")

    config = FAISSConfig(
        embedding_model=embedding_model,
        normalize_embeddings=True
    )

    backend = FAISSBackend(config=config)
    backend.add_documents(documents, ids, metadatas, show_progress=True)
    backend.save(output_path)

    return backend.get_stats()


def build_bm25_index(
    ids: List[str],
    documents: List[str],
    metadatas: List[Dict[str, Any]],
    output_path: str,
    tokenizer: str = "medical"
) -> Dict[str, Any]:
    """Build BM25 index from documents.

    Args:
        ids: Document IDs
        documents: Document texts
        metadatas: Document metadatas
        output_path: Path to save index
        tokenizer: Tokenizer type

    Returns:
        Index statistics
    """
    from scripts.vector_db.bm25_backend import BM25Backend, BM25Config

    logger.info(f"Building BM25 index with {len(documents)} documents")

    config = BM25Config(tokenizer=tokenizer)

    backend = BM25Backend(config=config)
    backend.add_documents(documents, ids, metadatas)
    backend.save(output_path)

    return backend.get_stats()


def verify_migration(
    source_count: int,
    faiss_stats: Dict[str, Any],
    bm25_stats: Dict[str, Any]
) -> bool:
    """Verify migration integrity.

    Args:
        source_count: Number of documents in source
        faiss_stats: FAISS index statistics
        bm25_stats: BM25 index statistics

    Returns:
        True if verification passes
    """
    faiss_count = faiss_stats.get("num_documents", 0)
    bm25_count = bm25_stats.get("num_documents", 0)

    if faiss_count != source_count:
        logger.error(f"FAISS count mismatch: {faiss_count} vs {source_count}")
        return False

    if bm25_count != source_count:
        logger.error(f"BM25 count mismatch: {bm25_count} vs {source_count}")
        return False

    logger.info(f"Verification passed: {source_count} documents migrated")
    return True


def get_collections_to_migrate(
    collection: Optional[str] = None
) -> List[str]:
    """Get list of collections to migrate.

    Args:
        collection: Specific collection name, or None for all

    Returns:
        List of collection names
    """
    if collection:
        return [collection]

    # Default collections from config
    return [
        config.PDF_COLLECTION,
        config.JSONL_COLLECTION,
        config.JSONL_COLLECTION_CLEANED,
        config.JSONL_COLLECTION_ORIGINAL
    ]


def generate_report(
    migrations: List[Dict[str, Any]],
    output_path: str
) -> None:
    """Generate migration report.

    Args:
        migrations: List of migration results
        output_path: Path to save report
    """
    report = {
        "timestamp": datetime.now().isoformat(),
        "version": "2.0.0",
        "migrations": migrations,
        "summary": {
            "total_collections": len(migrations),
            "successful": sum(1 for m in migrations if m.get("success")),
            "failed": sum(1 for m in migrations if not m.get("success")),
            "total_documents": sum(m.get("source_count", 0) for m in migrations)
        }
    }

    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    with open(output_path, 'w') as f:
        json.dump(report, f, indent=2)

    logger.info(f"Migration report saved to {output_path}")


def migrate_collection(
    collection_name: str,
    dry_run: bool = False,
    skip_verify: bool = False
) -> Dict[str, Any]:
    """Migrate a single collection.

    Args:
        collection_name: Name of collection to migrate
        dry_run: If True, only report what would be done
        skip_verify: Skip verification step

    Returns:
        Migration result dictionary
    """
    result = {
        "collection": collection_name,
        "success": False,
        "source_count": 0,
        "faiss_stats": {},
        "bm25_stats": {},
        "error": None
    }

    try:
        # Try ChromaDB first, then Qdrant
        ids, documents, metadatas = [], [], []

        if os.path.exists(config.CHROMA_DB_PATH):
            ids, documents, metadatas = export_chromadb_collection(
                collection_name,
                config.CHROMA_DB_PATH
            )

        if not ids and os.path.exists(config.QDRANT_STORAGE_PATH):
            ids, documents, metadatas = export_qdrant_collection(
                collection_name,
                config.QDRANT_STORAGE_PATH
            )

        if not ids:
            logger.warning(f"No documents found for collection: {collection_name}")
            result["error"] = "No documents found"
            return result

        result["source_count"] = len(ids)

        if dry_run:
            logger.info(f"[DRY RUN] Would migrate {len(ids)} documents from {collection_name}")
            result["success"] = True
            return result

        # Build output paths
        faiss_path = os.path.join(config.FAISS_INDEX_DIR, collection_name)
        bm25_path = os.path.join(config.BM25_INDEX_DIR, collection_name)

        # Build indexes
        faiss_stats = build_faiss_index(
            ids, documents, metadatas,
            faiss_path,
            config.FAISS_EMBEDDING_MODEL
        )
        result["faiss_stats"] = faiss_stats

        bm25_stats = build_bm25_index(
            ids, documents, metadatas,
            bm25_path,
            config.BM25_TOKENIZER
        )
        result["bm25_stats"] = bm25_stats

        # Verify
        if not skip_verify:
            if not verify_migration(len(ids), faiss_stats, bm25_stats):
                result["error"] = "Verification failed"
                return result

        result["success"] = True
        logger.info(f"Successfully migrated {collection_name}")

    except Exception as e:
        logger.error(f"Failed to migrate {collection_name}: {e}")
        result["error"] = str(e)

    return result


def main():
    """Main migration entry point."""
    parser = argparse.ArgumentParser(
        description="Migrate from ChromaDB/Qdrant to FAISS/BM25"
    )
    parser.add_argument(
        "--collection", "-c",
        help="Specific collection to migrate (default: all)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be done without making changes"
    )
    parser.add_argument(
        "--skip-verify",
        action="store_true",
        help="Skip verification step"
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable verbose logging"
    )

    args = parser.parse_args()
    setup_logging(args.verbose)

    logger.info("Starting migration to FAISS/BM25 hybrid search")

    if args.dry_run:
        logger.info("[DRY RUN MODE] No changes will be made")

    # Ensure output directories exist
    config.ensure_directories()

    # Get collections to migrate
    collections = get_collections_to_migrate(args.collection)
    logger.info(f"Collections to migrate: {collections}")

    # Migrate each collection
    migrations = []
    for collection_name in collections:
        result = migrate_collection(
            collection_name,
            dry_run=args.dry_run,
            skip_verify=args.skip_verify
        )
        migrations.append(result)

    # Generate report
    if not args.dry_run:
        report_path = os.path.join(
            config.OUTPUT_DIR,
            "migration_reports",
            f"migration_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        )
        generate_report(migrations, report_path)

    # Print summary
    successful = sum(1 for m in migrations if m["success"])
    total = len(migrations)

    logger.info(f"\nMigration complete: {successful}/{total} collections migrated")

    if successful < total:
        sys.exit(1)


if __name__ == "__main__":
    main()
