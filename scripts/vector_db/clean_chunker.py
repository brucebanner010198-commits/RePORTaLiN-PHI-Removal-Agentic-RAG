from __future__ import annotations

import json
import logging
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from scripts.security.secure_env import assert_output_zone

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200


def _load_jsonl_documents(jsonl_dir: Path) -> list[Document]:
    """Load all JSONL files from a directory as LangChain Documents."""
    docs: list[Document] = []
    if not jsonl_dir.exists():
        logger.warning("JSONL directory not found: %s", jsonl_dir)
        return docs

    for jsonl_file in sorted(jsonl_dir.glob("*.jsonl")):
        filename = jsonl_file.stem
        with open(jsonl_file, encoding="utf-8") as fh:
            for line_num, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    logger.warning("Skipping malformed JSON at %s:%d", jsonl_file.name, line_num)
                    continue

                # Build text representation of the record
                text_parts = [f"Dataset: {filename}"]
                for key, value in record.items():
                    if value is not None and str(value).strip():
                        text_parts.append(f"{key}: {value}")

                docs.append(
                    Document(
                        page_content="\n".join(text_parts),
                        metadata={
                            "source_file": jsonl_file.name,
                            "source_type": "dataset",
                            "line_number": line_num,
                        },
                    )
                )
    logger.info("Loaded %d dataset documents from %s", len(docs), jsonl_dir)
    return docs


def _load_json_documents(json_dir: Path, source_type: str, prefix_key: str) -> list[Document]:
    """Load all JSON files from a directory as LangChain Documents."""
    docs: list[Document] = []
    if not json_dir.exists():
        logger.warning("JSON directory not found: %s", json_dir)
        return docs

    for json_file in sorted(json_dir.glob("*.json")):
        try:
            with open(json_file, encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Skipping %s: %s", json_file.name, exc)
            continue

        if isinstance(data, list):
            for idx, item in enumerate(data):
                prefix = item.get(prefix_key, json_file.stem)
                text_parts = [f"{source_type.title()}: {prefix}"]
                if isinstance(item, dict):
                    for key, value in item.items():
                        if value is not None and str(value).strip():
                            text_parts.append(f"{key}: {value}")
                else:
                    text_parts.append(str(item))
                docs.append(
                    Document(
                        page_content="\n".join(text_parts),
                        metadata={
                            "source_file": json_file.name,
                            "source_type": source_type,
                            "item_index": idx,
                        },
                    )
                )
        elif isinstance(data, dict):
            text_parts = [f"{source_type.title()}: {json_file.stem}"]
            for key, value in data.items():
                if value is not None and str(value).strip():
                    text_parts.append(f"{key}: {value}")
            docs.append(
                Document(
                    page_content="\n".join(text_parts),
                    metadata={
                        "source_file": json_file.name,
                        "source_type": source_type,
                    },
                )
            )

    logger.info("Loaded %d %s documents from %s", len(docs), source_type, json_dir)
    return docs


def chunk_trio_bundle(trio_bundle_dir: str | Path) -> list[Document]:
    """Chunk the entire trio bundle into LangChain Documents.

    Args:
        trio_bundle_dir: Path to the trio_bundle/ directory.

    Returns:
        List of chunked Document objects ready for indexing.
    """
    bundle_path = Path(trio_bundle_dir).resolve()
    assert_output_zone(bundle_path)

    logger.info("Chunking trio bundle: %s", bundle_path)

    # Load from all three sources
    raw_docs: list[Document] = []
    raw_docs.extend(_load_jsonl_documents(bundle_path / "datasets"))
    raw_docs.extend(
        _load_json_documents(
            bundle_path / "pdf_extractions",
            "pdf",
            "form_name",
        )
    )
    raw_docs.extend(
        _load_json_documents(
            bundle_path / "data_dictionary_mappings",
            "dictionary",
            "variable_name",
        )
    )

    if not raw_docs:
        logger.warning("No documents found in trio bundle")
        return []

    # Split into chunks
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    chunks: list[Document] = splitter.split_documents(raw_docs)
    logger.info("Chunked %d raw documents into %d chunks", len(raw_docs), len(chunks))
    return chunks
