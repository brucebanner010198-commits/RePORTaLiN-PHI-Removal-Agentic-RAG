"""FastAPI application for RePORTaLiN Q&A service.

Phase 7.1 (main.instructions.md §7.1):
  POST /query          — Q&A with citations, variables, warnings
  GET  /variables/search — Search registry with presence flags
  GET  /variables/{name} — Variable detail + provenance + warnings

Authentication:
  All endpoints except /health require a valid ``Authorization: Bearer <token>``
  header where *token* is ``base64(username:password)``.  Credentials are
  validated against ``config/users.json``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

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
# Auth dependency — validates credentials from config/users.json
# ---------------------------------------------------------------------------

_bearer = HTTPBearer(auto_error=True)

_PROJECT_ROOT = Path(__file__).parent.parent.parent
_USERS_FILE = _PROJECT_ROOT / "config" / "users.json"


def _load_api_users() -> dict[str, dict[str, Any]]:
    """Load user records indexed by username."""
    if not _USERS_FILE.is_file():
        return {}
    data = json.loads(_USERS_FILE.read_text())
    return {u["username"]: u for u in data.get("users", [])}


def _verify_token(creds: HTTPAuthorizationCredentials) -> dict[str, Any]:
    """Decode ``base64(username:password)`` and verify against user store.

    Returns the user record on success, raises 401 on failure.
    """
    try:
        decoded = base64.b64decode(creds.credentials).decode()
        username, password = decoded.split(":", 1)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Malformed authorization token") from exc

    users = _load_api_users()
    user = users.get(username)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    expected_hash = user.get("password_hash", "")
    if hashlib.sha256(password.encode()).hexdigest() != expected_hash:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    return user


def get_current_user(
    creds: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)],
) -> dict[str, Any]:
    """FastAPI dependency: extract and verify the authenticated user."""
    return _verify_token(creds)


# ---------------------------------------------------------------------------
# Startup: resolve paths from config or environment
# ---------------------------------------------------------------------------


def _get_index_dir() -> str:
    try:
        import config

        return config.STUDY_INDEX_DIR
    except (ImportError, AttributeError):
        return os.environ.get("REPORTALIN_INDEX_DIR", "output/Indo-VAP/index")


def _get_registry_path() -> str:
    try:
        import config

        return config.STUDY_CLEAN_VARIABLES_DIR
    except (ImportError, AttributeError):
        return os.environ.get("REPORTALIN_REGISTRY_PATH", "output/Indo-VAP/clean/variables")


def _get_llm_generate() -> Any:
    """Build the LLM callable for query pipeline.

    Returns a function: (system_prompt, user_prompt) -> str.
    Uses ``scripts.llm.llm_client.get_llm_callable`` which reads
    ``config/config.yaml`` + env vars to build a thin synchronous client.
    """
    try:
        from scripts.llm.llm_client import get_llm_callable

        return get_llm_callable()
    except Exception as exc:
        logger.error(
            "LLM client init FAILED: %s — ensure llama-cpp-python is installed "
            "or set LLM_PROVIDER + API key for a cloud provider",
            exc,
        )

        def _echo(sys_prompt: str, usr_prompt: str) -> str:
            return '{"answer": "⚠️ LLM unavailable — API key not set or provider init failed. Evidence was retrieved but no generation occurred.", "citations": [], "variables_used": [], "plot_table_suggestions": []}'

        return _echo


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.post("/query", response_model=QueryResponse)
def query_endpoint(
    req: QueryRequest,
    user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> QueryResponse:
    """Execute Q&A pipeline: PHI gate → retrieve → PHI gate → LLM → validate."""
    logger.info("query from user=%s role=%s", user.get("username"), user.get("role"))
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
def variable_search(
    q: str = Query(min_length=1, max_length=200),
    user: dict[str, Any] = Depends(get_current_user),
) -> VariableSearchResponse:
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
def variable_detail(
    var_name: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> VariableRecord:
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
