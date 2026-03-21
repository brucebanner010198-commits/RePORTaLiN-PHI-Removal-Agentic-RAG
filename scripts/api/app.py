"""FastAPI application for the RePORTaLiN API.

This module exposes the active single-study, privacy-first, local-first API
surface:
  - ``POST /query`` for grounded question answering
  - ``GET /variables/search`` for registry-backed variable lookup
  - ``GET /variables/{name}`` for exact variable detail lookup
  - ``GET /health`` for liveness checks

Authentication:
  All endpoints except ``/health`` require ``Authorization: Bearer <token>``.
  The token payload is expected to be ``base64(username:password)`` and is
  verified against ``config/users.json``.

Design rules:
  - The API never reads raw study data directly.
  - Query execution flows through the canonical retrieval-backed pipeline.
  - Variable responses are registry-backed and warnings are computed in code.
  - Authentication failures must return clear 401 responses.
"""

from __future__ import annotations

import base64
import binascii
import hmac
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


def _unauthorized(detail: str) -> HTTPException:
    """Return a 401 HTTPException with a Bearer authenticate header."""
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _load_api_users() -> dict[str, dict[str, Any]]:
    """Load user records indexed by username."""
    if not _USERS_FILE.is_file():
        logger.warning("users.json not found at %s", _USERS_FILE)
        return {}

    try:
        data = json.loads(_USERS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("Failed to load users.json: %s", exc)
        return {}

    users: dict[str, dict[str, Any]] = {}
    for item in data.get("users", []):
        if not isinstance(item, dict):
            continue
        username = item.get("username")
        if isinstance(username, str) and username:
            users[username] = item
    return users


def _verify_token(creds: HTTPAuthorizationCredentials) -> dict[str, Any]:
    """Decode ``base64(username:password)`` and verify against user store."""
    if creds.scheme.lower() != "bearer":
        raise _unauthorized("Unsupported authorization scheme")

    try:
        decoded = base64.b64decode(creds.credentials, validate=True).decode("utf-8")
        username, password = decoded.split(":", 1)
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise _unauthorized("Malformed authorization token") from exc

    if not username or not password:
        raise _unauthorized("Malformed authorization token")

    users = _load_api_users()
    user = users.get(username)
    if not user:
        raise _unauthorized("Invalid credentials")

    expected_hash = user.get("password_hash", "")
    provided_hash = __import__("hashlib").sha256(password.encode("utf-8")).hexdigest()
    if not isinstance(expected_hash, str) or not hmac.compare_digest(provided_hash, expected_hash):
        raise _unauthorized("Invalid credentials")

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
        return os.environ.get("REPORTALIN_REGISTRY_PATH", "output/Indo-VAP/variables")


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
            return '{"answer": "⚠️ LLM unavailable — provider init failed or credentials are missing. Evidence retrieval may still be available, but answer generation did not run.", "citations": [], "variables_used": [], "plot_table_suggestions": []}'

        return _echo


def _get_rag_config() -> dict[str, Any]:
    """Load RAG section from config.yaml."""
    config_path = _PROJECT_ROOT / "config" / "config.yaml"
    if config_path.is_file():
        try:
            import yaml

            with open(config_path) as f:
                full = yaml.safe_load(f) or {}
            return dict(full.get("rag", {}))
        except Exception:
            pass
    return {}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.post("/query", response_model=QueryResponse)
def query_endpoint(
    req: QueryRequest,
    user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> QueryResponse:
    """Execute the canonical retrieval-backed query pipeline."""
    logger.info("query from user=%s role=%s", user.get("username"), user.get("role"))
    index_dir = _get_index_dir()
    registry_path = _get_registry_path()
    llm_fn = _get_llm_generate()
    rag_cfg = _get_rag_config()

    return execute_query(
        question=req.question,
        index_dir=index_dir,
        registry_path=registry_path,
        llm_generate=llm_fn,
        top_k=int(rag_cfg.get("top_k", 15)),
        prompt_mode=str(rag_cfg.get("prompt_mode", "natural")),
    )


@app.get("/variables/search", response_model=VariableSearchResponse)
def variable_search(
    q: str = Query(min_length=1, max_length=200),
    user: dict[str, Any] = Depends(get_current_user),
) -> VariableSearchResponse:
    """Search the variable registry by case-insensitive substring match."""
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
    hits.sort(key=lambda item: item.variable.casefold())
    return VariableSearchResponse(results=hits, total=len(hits))


@app.get("/variables/{var_name}", response_model=VariableRecord)
def variable_detail(
    var_name: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> VariableRecord:
    """Get variable detail + warnings."""
    registry = load_registry(_get_registry_path())
    for rec in registry:
        if rec.get("variable", "").casefold() == var_name.casefold():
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
    return {"status": "ok", "version": __version__}
