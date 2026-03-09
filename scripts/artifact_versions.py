"""Artifact and schema version registry for RePORTaLiN.

Single source of truth for all generated artifact versions.
Bump the relevant constant when you change the corresponding schema,
strategy, model, or output format — then rebuild affected artifacts.

Usage:
    >>> from scripts.artifact_versions import VERSIONS
    >>> VERSIONS["clean_jsonl_schema"]
    '1.0.0'
"""

from __future__ import annotations

__all__ = ["VERSIONS"]

VERSIONS: dict[str, str] = {
    # --- Data schemas ---
    "clean_jsonl_schema": "1.0.0",       # Structure of de-identified JSONL records
    "variable_registry_schema": "1.0.0", # Structure of variables.jsonl records
    # --- Pipeline strategies ---
    "chunking_strategy": "1.0.0",        # clean_chunker.py chunk logic + chunk_id hash
    "embedding_model": "BAAI/bge-m3",    # Model used for FAISS dense embeddings
    "faiss_index_format": "1.0.0",       # Index type + sidecar metadata layout
    # --- LLM interface ---
    "prompt_pack": "1.0.0",              # System/user prompt templates in prompt_pack.py
    # --- API ---
    "api_response_schema": "1.0.0",      # QueryResponse / VariableRecord pydantic models
}
"""Version map keyed by artifact type.

Whenever a version here changes, previously generated artifacts for that
type must be rebuilt (``make gc-indexes && make build-index``, etc.).
"""
