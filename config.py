# config.py
import logging
import os
from pathlib import Path
from typing import Any, overload

import yaml

# ----------------------------------------------------------------------------
# ENV HELPERS (centralized, validated access)
# ----------------------------------------------------------------------------


@overload
def _get_env(key: str, default: str) -> str: ...
@overload
def _get_env(key: str, default: None = None) -> str | None: ...
def _get_env(key: str, default: str | None = None) -> str | None:
    value = os.getenv(key)
    return default if value is None or value == "" else value


def _get_env_int(key: str, default: int) -> int:
    raw = _get_env(key)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{key} must be an integer") from exc


def _get_env_bool(key: str, default: bool) -> bool:
    value = str(_get_env(key, str(default))).lower()
    return value in {"1", "true", "yes", "on"}


# ----------------------------------------------------------------------------
# YAML CONFIG (config/config.yaml — optional overlay)
# ----------------------------------------------------------------------------

CONFIG_YAML_PATH = Path(__file__).resolve().parent / "config" / "config.yaml"


def _load_yaml_config() -> dict[str, Any]:
    """Load config.yaml if it exists; return empty dict otherwise."""
    if CONFIG_YAML_PATH.is_file():
        with CONFIG_YAML_PATH.open() as fh:
            data = yaml.safe_load(fh)
            return data if isinstance(data, dict) else {}
    return {}


_YAML_CFG: dict[str, Any] = _load_yaml_config()


def yaml_get(*keys: str, default: Any = None) -> Any:
    """Retrieve a nested key from the loaded YAML config.

    >>> yaml_get("app", "log_level", default="INFO")
    'INFO'
    """
    node: Any = _YAML_CFG
    for k in keys:
        if isinstance(node, dict):
            node = node.get(k)
        else:
            return default
    return node if node is not None else default


# ----------------------------------------------------------------------------
# VERSION
# ----------------------------------------------------------------------------

try:
    from __version__ import __version__
except ImportError:
    __version__ = "0.14.0"

DEFAULT_DATASET_NAME = "Indo-VAP"
DEFAULT_LOG_LEVEL = "INFO"

LOG_NAME = "reportalin"
LOG_LEVEL = _get_env("LOG_LEVEL", yaml_get("app", "log_level", default=DEFAULT_LOG_LEVEL))
logger = logging.getLogger(LOG_NAME)


# ----------------------------------------------------------------------------
# BASE PATHS
# ----------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
DATA_DIR = BASE_DIR / "data"
RAW_DATA_DIR = DATA_DIR / "raw"

OUTPUT_DIR = BASE_DIR / "output"
LOGS_DIR = BASE_DIR / ".logs"
TMP_DIR = BASE_DIR / "tmp"

# Fallback path for dataset extractions (legacy / manual sanitize path)
# Used only when no secure temp workspace was created in the current session.
DATASET_EXTRACTIONS_DIR = TMP_DIR / "dataset_extractions"


# ----------------------------------------------------------------------------
# STUDY DETECTION
# ----------------------------------------------------------------------------


def detect_study_name() -> str:
    if not RAW_DATA_DIR.exists():
        logger.warning("RAW_DATA_DIR missing → using default: %s", DEFAULT_DATASET_NAME)
        return DEFAULT_DATASET_NAME

    try:
        exclude = {".backup", ".DS_Store", "output"}

        candidates = [
            p.name
            for p in RAW_DATA_DIR.iterdir()
            if p.is_dir() and not p.name.startswith(".") and p.name not in exclude
        ]

        for candidate in sorted(candidates):
            if (RAW_DATA_DIR / candidate / "datasets").is_dir():
                return candidate

        logger.warning("No valid study found → using default: %s", DEFAULT_DATASET_NAME)
        return DEFAULT_DATASET_NAME

    except Exception:
        logger.warning("Study detection failed → fallback to default")
        return DEFAULT_DATASET_NAME


# ENV override ALWAYS wins
STUDY_NAME = _get_env("STUDY_NAME", detect_study_name())


# ----------------------------------------------------------------------------
# STUDY PATHS
# ----------------------------------------------------------------------------

STUDY_DATA_DIR = RAW_DATA_DIR / STUDY_NAME
STUDY_OUTPUT_DIR = OUTPUT_DIR / STUDY_NAME

# Raw study subdirectories (under data/raw/<study>/)
DATASETS_DIR = STUDY_DATA_DIR / "datasets"
ANNOTATED_PDFS_DIR = STUDY_DATA_DIR / "annotated_pdfs"
DATA_DICTIONARY_DIR = STUDY_DATA_DIR / "data_dictionary"

# Trio bundle is the single consolidated clean-output tree.
# Everything that was formerly split across clean/jsonl/* now lives here.
TRIO_BUNDLE_DIR = STUDY_OUTPUT_DIR / "trio_bundle"
TRIO_DATASETS_DIR = TRIO_BUNDLE_DIR / "datasets"

# Convenience aliases (point into the trio bundle)
DICTIONARY_JSON_OUTPUT_DIR = TRIO_BUNDLE_DIR / "data_dictionary_mappings"
PDF_EXTRACTIONS_DIR = TRIO_BUNDLE_DIR / "pdf_extractions"

STUDY_AUDIT_DIR = STUDY_OUTPUT_DIR / "audit"

STUDY_KEYVAULT_DIR = STUDY_OUTPUT_DIR / "keyvault"
VECTOR_DB_DIR = STUDY_OUTPUT_DIR / "vector_db"


# ----------------------------------------------------------------------------
# EXTRACTION CONFIG (centralized — used by all extraction modules)
# ----------------------------------------------------------------------------

# Temporary-file prefixes for atomic writes.  Each module uses its own prefix
# so crash-leftover temp files can be attributed to their source.
TEMP_PREFIX_DATASET: str = "reportalin_dataset_"
TEMP_PREFIX_PDF: str = "reportalin_pdf_extract_"
TEMP_PREFIX_DICT: str = "reportalin_dict_"
TEMP_PREFIX_CLEAN_PDF: str = "reportalin_clean_pdf_"
TEMP_PREFIX_TRIO_BUNDLE: str = "reportalin_trio_bundle_"
TEMP_PREFIX_DEDUP: str = "reportalin_dedup_"
TEMP_PREFIX_KEYVAULT: str = "reportalin_keyvault_"

# Secure temp workspace — the prefix is intentionally generic+randomised so
# the directory name leaks no information about what pipeline stage created it.
SECURE_TEMP_PREFIX: str = "rpln_"

# PDF extraction — rate-limit settings
PDF_EXTRACTION_INTER_DELAY: float = float(_get_env("PDF_INTER_DELAY", "10.0"))
PDF_EXTRACTION_MAX_TOKENS: int = _get_env_int("PDF_MAX_TOKENS", 64000)

# Duplicate-column detection regex for dataset extraction
DUPLICATE_COLUMN_PATTERN: str = r"^(.+?)_?(\d+)$"

# Dataset extraction subdirectory name (temp workspace holds originals only)
DATASET_EXTRACTION_SUBDIR: str = "original"


# ----------------------------------------------------------------------------
# SECURITY
# ----------------------------------------------------------------------------

PHI_JURISDICTION = _get_env("PHI_JURISDICTION", "IN").upper()
PHI_PRESIDIO_ENABLED = _get_env_bool("PHI_PRESIDIO_ENABLED", True)
PHI_PRESIDIO_THRESHOLD = float(_get_env("PHI_PRESIDIO_THRESHOLD", "0.6"))
LLM_PROVIDER = _get_env("LLM_PROVIDER", None)
LLM_MODEL = _get_env("LLM_MODEL", yaml_get("rag", "llm_model", default="gpt-4o-mini"))

# ----------------------------------------------------------------------------
# RAG / VECTOR DB
# ----------------------------------------------------------------------------

TELEMETRY_DIR = STUDY_OUTPUT_DIR / "telemetry"
TELEMETRY_SINK = TELEMETRY_DIR / "events.jsonl"

# Retrieval weights — FAISS (dense) + BM25 (sparse)
FAISS_WEIGHT: float = float(yaml_get("rag", "faiss_weight", default=0.6))
BM25_WEIGHT: float = float(yaml_get("rag", "bm25_weight", default=0.4))
BM25_K: int = _get_env_int("BM25_K", int(yaml_get("rag", "bm25_k", default=15)))

# Embedding model
EMBEDDING_MODEL: str = _get_env(
    "EMBEDDING_MODEL",
    yaml_get("rag", "embedding_model", default="sentence-transformers/all-MiniLM-L6-v2"),
)

# Chat / agent
AGENT_MAX_TOKENS: int = _get_env_int("AGENT_MAX_TOKENS", 8192)
AGENT_TIMEOUT: int = _get_env_int("AGENT_TIMEOUT", 90)
AGENT_EVIDENCE_CHUNKS: int = _get_env_int("AGENT_EVIDENCE_CHUNKS", 16)

# Enforce LangChain tracing OFF by default (privacy-first)
os.environ.setdefault("LANGCHAIN_TRACING_V2", "false")


# ----------------------------------------------------------------------------
# DIRECTORY CREATION
# ----------------------------------------------------------------------------


def ensure_directories():
    for path in [
        OUTPUT_DIR,
        LOGS_DIR,
        TMP_DIR,
        TRIO_BUNDLE_DIR,
        DICTIONARY_JSON_OUTPUT_DIR,
        PDF_EXTRACTIONS_DIR,
        TRIO_DATASETS_DIR,
        STUDY_AUDIT_DIR,
        VECTOR_DB_DIR,
        TELEMETRY_DIR,
    ]:
        path.mkdir(parents=True, exist_ok=True)


# ----------------------------------------------------------------------------
# VALIDATION
# ----------------------------------------------------------------------------


def validate_config():
    # --- PATH VALIDATION ---
    required_paths = [
        RAW_DATA_DIR,
        STUDY_DATA_DIR,
        DATASETS_DIR,
        DATA_DICTIONARY_DIR,
    ]

    for path in required_paths:
        if not path.exists():
            raise FileNotFoundError(f"Missing required path: {path}")

    # PDF source is optional — the pipeline handles its absence gracefully
    if not ANNOTATED_PDFS_DIR.exists():
        logger.warning(
            "Annotated PDFs directory not found: %s — PDF extraction will be skipped",
            ANNOTATED_PDFS_DIR,
        )

    # Ensure the dictionary directory contains at least one file
    if DATA_DICTIONARY_DIR.is_dir() and not any(DATA_DICTIONARY_DIR.iterdir()):
        raise FileNotFoundError(f"Dictionary directory is empty: {DATA_DICTIONARY_DIR}")

    # --- LOG FINAL STATE ---
    logger.info(
        "Config loaded | study=%s",
        STUDY_NAME,
    )
