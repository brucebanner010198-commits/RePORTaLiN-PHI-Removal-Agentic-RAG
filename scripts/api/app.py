"""FastAPI application for RePORTaLiN Q&A service.

Phase 7.1 (main.instructions.md §7.1):
  POST /query          — Q&A with citations, variables, warnings
  GET  /variables/search — Search registry with presence flags
  GET  /variables/{name} — Variable detail + provenance + warnings
"""

from __future__ import annotations

import os
import re
from typing import Any

from fastapi import FastAPI, HTTPException, Query

from __version__ import __version__
from scripts.api.models import (
    QueryRequest,
    QueryResponse,
    VariableRecord,
    VariableSearchResponse,
)
from scripts.api.query_pipeline import execute_query
from scripts.utils import logging_system as log
from scripts.variables.variable_matcher import _compute_warnings, load_registry

logger = log.get_logger(__name__)

app = FastAPI(
    title="RePORTaLiN",
    version=__version__,
    description="Evidence-grounded Q&A for clinical research data.",
)

# ---------------------------------------------------------------------------
# Startup: resolve paths from config or environment
# ---------------------------------------------------------------------------


def _get_index_dir() -> str:
    try:
        import config

        return config.STUDY_INDEX_DIR
    except (ImportError, AttributeError):
        return os.environ.get("REPORTALIN_INDEX_DIR", "data/index")


def _get_registry_path() -> str:
    try:
        import config

        return config.STUDY_CLEAN_VARIABLES_DIR
    except (ImportError, AttributeError):
        return os.environ.get("REPORTALIN_REGISTRY_PATH", "data/clean/variables")


def _get_llm_generate() -> Any:
    """Build the LLM callable for query pipeline.

    Returns a function: (system_prompt, user_prompt) -> str.
    Uses the existing adapter factory from scripts.llm.
    """
    try:
        from scripts.llm import LLMMessage, get_sync_adapter_blocking

        adapter = get_sync_adapter_blocking()

        def _generate(sys_prompt: str, usr_prompt: str) -> str:
            messages = [
                LLMMessage(role="system", content=sys_prompt),
                LLMMessage(role="user", content=usr_prompt),
            ]
            response = adapter.generate_chat(messages)
            return response.content if hasattr(response, "content") else str(response)

        return _generate
    except Exception as exc:
        logger.warning("LLM adapter unavailable: %s — using echo fallback", exc)

        def _echo(sys_prompt: str, usr_prompt: str) -> str:
            return '{"answer": "LLM unavailable. Evidence was retrieved but no generation occurred.", "citations": [], "variables_used": [], "plot_table_suggestions": []}'

        return _echo


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.post("/query", response_model=QueryResponse)
def query_endpoint(req: QueryRequest) -> QueryResponse:
    """Execute Q&A pipeline: PHI gate → retrieve → PHI gate → LLM → validate."""
    index_dir = _get_index_dir()
    registry_path = _get_registry_path()
    llm_fn = _get_llm_generate()

    return execute_query(
        question=req.question,
        index_dir=index_dir,
        registry_path=registry_path,
        llm_generate=llm_fn,
    )


@app.get("/variables/search", response_model=VariableSearchResponse)
def variable_search(q: str = Query(min_length=1, max_length=200)) -> VariableSearchResponse:
    """Search variable registry by name (case-insensitive substring or regex)."""
    registry = load_registry(_get_registry_path())
    pattern = re.compile(re.escape(q), re.IGNORECASE)
    hits: list[VariableRecord] = []
    for rec in registry:
        if pattern.search(rec.get("variable", "")):
            warnings = list(_compute_warnings(rec))
            hits.append(
                VariableRecord(
                    variable=rec["variable"],
                    label=rec.get("label", ""),
                    type=rec.get("type", ""),
                    table=rec.get("table", ""),
                    in_dictionary=rec.get("in_dictionary", False),
                    in_dataset=rec.get("in_dataset", False),
                    in_pdf=rec.get("in_pdf", False),
                    warnings=warnings,
                )
            )
    return VariableSearchResponse(results=hits, total=len(hits))


@app.get("/variables/{var_name}", response_model=VariableRecord)
def variable_detail(var_name: str) -> VariableRecord:
    """Get variable detail + warnings."""
    registry = load_registry(_get_registry_path())
    for rec in registry:
        if rec.get("variable", "").upper() == var_name.upper():
            warnings = list(_compute_warnings(rec))
            return VariableRecord(
                variable=rec["variable"],
                label=rec.get("label", ""),
                type=rec.get("type", ""),
                table=rec.get("table", ""),
                in_dictionary=rec.get("in_dictionary", False),
                in_dataset=rec.get("in_dataset", False),
                in_pdf=rec.get("in_pdf", False),
                warnings=warnings,
            )
    raise HTTPException(status_code=404, detail=f"Variable '{var_name}' not found in registry")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
