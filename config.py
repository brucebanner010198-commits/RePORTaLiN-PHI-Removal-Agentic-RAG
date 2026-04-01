# config.py
import logging
import os

# ----------------------------------------------------------------------------
# ENV HELPERS (centralized, validated access)
# ----------------------------------------------------------------------------


def _get_env(key: str, default=None):
    value = os.getenv(key)
    return default if value is None or value == "" else value


def _get_env_int(key: str, default: int) -> int:
    value = _get_env(key, default)
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{key} must be an integer") from exc


def _get_env_bool(key: str, default: bool) -> bool:
    value = str(_get_env(key, str(default))).lower()
    return value in {"1", "true", "yes", "on"}


# ----------------------------------------------------------------------------
# VERSION
# ----------------------------------------------------------------------------

try:
    from __version__ import __version__
except ImportError:
    __version__ = "0.14.0-dev"

DEFAULT_DATASET_NAME = "Indo-VAP"

LOG_NAME = "reportalin"
logger = logging.getLogger(LOG_NAME)


# ----------------------------------------------------------------------------
# BASE PATHS
# ----------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
DATA_DIR = os.path.join(BASE_DIR, "data")
RAW_DATA_DIR = os.path.join(DATA_DIR, "raw")

OUTPUT_DIR = os.path.join(BASE_DIR, "output")
LOGS_DIR = os.path.join(BASE_DIR, ".logs")
TMP_DIR = os.path.join(BASE_DIR, "tmp")

SESSION_TMP_DIR = os.path.join(OUTPUT_DIR, "session_tmp")

# Fallback path for dataset extractions (legacy / manual sanitize path)
# Used only when no secure temp workspace was created in the current session.
DATASET_EXTRACTIONS_DIR = os.path.join(TMP_DIR, "dataset_extractions")


# ----------------------------------------------------------------------------
# STUDY DETECTION
# ----------------------------------------------------------------------------


def detect_study_name() -> str:
    if not os.path.exists(RAW_DATA_DIR):
        logger.warning("RAW_DATA_DIR missing → using default: %s", DEFAULT_DATASET_NAME)
        return DEFAULT_DATASET_NAME

    try:
        exclude = {".backup", ".DS_Store", "output"}

        candidates = [
            d
            for d in os.listdir(RAW_DATA_DIR)
            if os.path.isdir(os.path.join(RAW_DATA_DIR, d))
            and not d.startswith(".")
            and d not in exclude
        ]

        for candidate in sorted(candidates):
            if os.path.isdir(os.path.join(RAW_DATA_DIR, candidate, "datasets")):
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

STUDY_DATA_DIR = os.path.join(RAW_DATA_DIR, STUDY_NAME)
STUDY_OUTPUT_DIR = os.path.join(OUTPUT_DIR, STUDY_NAME)

# Raw study subdirectories (under data/raw/<study>/)
DATASETS_DIR = os.path.join(STUDY_DATA_DIR, "datasets")
ANNOTATED_PDFS_DIR = os.path.join(STUDY_DATA_DIR, "annotated_pdfs")
DATA_DICTIONARY_DIR = os.path.join(STUDY_DATA_DIR, "data_dictionary")

# Trio bundle is the single consolidated clean-output tree.
# Everything that was formerly split across clean/jsonl/* now lives here.
TRIO_BUNDLE_DIR = os.path.join(STUDY_OUTPUT_DIR, "trio_bundle")
TRIO_DATASETS_DIR = os.path.join(TRIO_BUNDLE_DIR, "datasets")

# Convenience aliases (point into the trio bundle)
DICTIONARY_JSON_OUTPUT_DIR = os.path.join(TRIO_BUNDLE_DIR, "data_dictionary_mappings")
PDF_EXTRACTIONS_DIR = os.path.join(TRIO_BUNDLE_DIR, "pdf_extractions")

# Legacy aliases — kept temporarily so external code that references the old
# names continues to work.  All paths now resolve into trio_bundle/.
STUDY_CLEAN_DIR = TRIO_BUNDLE_DIR
STUDY_CLEAN_JSONL_DIR = TRIO_BUNDLE_DIR
STUDY_CLEAN_DATASETS_DIR = TRIO_DATASETS_DIR

STUDY_AUDIT_DIR = os.path.join(STUDY_OUTPUT_DIR, "audit")
STUDY_CLEAN_AUDIT_DIR = STUDY_AUDIT_DIR  # legacy alias

STUDY_VARIABLES_DIR = os.path.join(STUDY_OUTPUT_DIR, "variables")
STUDY_VARIABLES_JSON = os.path.join(STUDY_VARIABLES_DIR, "variables.json")
STUDY_CLEAN_VARIABLES_DIR = STUDY_VARIABLES_DIR  # legacy alias

STUDY_INDEX_DIR = os.path.join(STUDY_OUTPUT_DIR, "index")
STUDY_CHUNKS_DIR = os.path.join(STUDY_OUTPUT_DIR, "chunks")
STUDY_KEYVAULT_DIR = os.path.join(STUDY_OUTPUT_DIR, "keyvault")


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
TEMP_PREFIX_REGISTRY: str = "reportalin_registry_"
TEMP_PREFIX_FORM_SCHEMA: str = "reportalin_form_schema_"
TEMP_PREFIX_CHUNKS: str = "reportalin_chunks_"
TEMP_PREFIX_DEDUP: str = "reportalin_dedup_"
TEMP_PREFIX_INDEX: str = "reportalin_index_"
TEMP_PREFIX_KEYVAULT: str = "reportalin_keyvault_"

# Secure temp workspace — the prefix is intentionally generic+randomised so
# the directory name leaks no information about what pipeline stage created it.
SECURE_TEMP_PREFIX: str = "rpln_"

# PDF extraction — model and rate-limit settings
# Override via env var ANTHROPIC_PDF_MODEL or config.yaml anthropic.model.
PDF_EXTRACTION_MODEL: str = _get_env("ANTHROPIC_PDF_MODEL", "claude-sonnet-4-20250514")
PDF_EXTRACTION_INTER_DELAY: float = float(_get_env("PDF_INTER_DELAY", "10.0"))
PDF_EXTRACTION_MAX_TOKENS: int = _get_env_int("PDF_MAX_TOKENS", 64000)

# Duplicate-column detection regex for dataset extraction
DUPLICATE_COLUMN_PATTERN: str = r"^(.+?)_?(\d+)$"

# Dataset extraction subdirectory name (temp workspace holds originals only)
DATASET_EXTRACTION_SUBDIR: str = "original"


# ----------------------------------------------------------------------------
# EMBEDDING CONFIG
# ----------------------------------------------------------------------------

EMBEDDING_MODEL = _get_env("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_BATCH_SIZE = _get_env_int("EMBEDDING_BATCH_SIZE", 64)

CHUNK_SIZE = 1024
CHUNK_OVERLAP = 150
DEFAULT_SEARCH_LIMIT = 10


# ----------------------------------------------------------------------------
# LLM CONFIG
# ----------------------------------------------------------------------------

MODELS_DIR = os.path.join(BASE_DIR, "models")
GGUF_MODEL_PATH = _get_env("GGUF_MODEL_PATH", "")

LLM_PROVIDER = _get_env("LLM_PROVIDER", "")

SUPPORTED_LLM_PROVIDERS = ["openai", "anthropic", "google", "ollama", "llamacpp"]

OPENAI_API_KEY = _get_env("OPENAI_API_KEY")
ANTHROPIC_API_KEY = _get_env("ANTHROPIC_API_KEY")
GOOGLE_API_KEY = _get_env("GOOGLE_API_KEY")

OLLAMA_BASE_URL = _get_env("OLLAMA_BASE_URL", "http://localhost:11434")


# ----------------------------------------------------------------------------
# SECURITY
# ----------------------------------------------------------------------------

PHI_JURISDICTION = _get_env("PHI_JURISDICTION", "IN").upper()
PHI_PRESIDIO_ENABLED = _get_env_bool("PHI_PRESIDIO_ENABLED", True)
PHI_PRESIDIO_THRESHOLD = float(_get_env("PHI_PRESIDIO_THRESHOLD", "0.6"))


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
        STUDY_VARIABLES_DIR,
    ]:
        os.makedirs(path, exist_ok=True)


# ----------------------------------------------------------------------------
# VALIDATION
# ----------------------------------------------------------------------------


def validate_config():
    # --- PATH VALIDATION ---
    required_paths = [
        RAW_DATA_DIR,
        STUDY_DATA_DIR,
        DATASETS_DIR,
        ANNOTATED_PDFS_DIR,
        DATA_DICTIONARY_DIR,
    ]

    for path in required_paths:
        if not os.path.exists(path):
            raise FileNotFoundError(f"Missing required path: {path}")

    # Ensure the dictionary directory contains at least one file
    if os.path.isdir(DATA_DICTIONARY_DIR) and not os.listdir(DATA_DICTIONARY_DIR):
        raise FileNotFoundError(
            f"Dictionary directory is empty: {DATA_DICTIONARY_DIR}"
        )

    # --- RUNTIME VALIDATION ---
    if LLM_PROVIDER and LLM_PROVIDER not in SUPPORTED_LLM_PROVIDERS:
        raise ValueError(f"Invalid LLM_PROVIDER: {LLM_PROVIDER}")

    if LLM_PROVIDER == "openai" and not OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY required")

    if LLM_PROVIDER == "anthropic" and not ANTHROPIC_API_KEY:
        raise ValueError("ANTHROPIC_API_KEY required")

    if LLM_PROVIDER == "google" and not GOOGLE_API_KEY:
        raise ValueError("GOOGLE_API_KEY required")

    if LLM_PROVIDER == "llamacpp" and not GGUF_MODEL_PATH:
        raise ValueError("GGUF_MODEL_PATH required for llamacpp")

    if not EMBEDDING_MODEL:
        raise ValueError("EMBEDDING_MODEL must be set")

    # --- LOG FINAL STATE ---
    logger.info(
        "Config loaded | study=%s | provider=%s | embedding=%s",
        STUDY_NAME,
        LLM_PROVIDER or "unset",
        EMBEDDING_MODEL,
    )
