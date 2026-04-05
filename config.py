# config.py
import logging
import os
from typing import overload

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

STUDY_AUDIT_DIR = os.path.join(STUDY_OUTPUT_DIR, "audit")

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
        DATA_DICTIONARY_DIR,
    ]

    for path in required_paths:
        if not os.path.exists(path):
            raise FileNotFoundError(f"Missing required path: {path}")

    # PDF source is optional — the pipeline handles its absence gracefully
    if not os.path.exists(ANNOTATED_PDFS_DIR):
        logger.warning(
            "Annotated PDFs directory not found: %s — PDF extraction will be skipped",
            ANNOTATED_PDFS_DIR,
        )

    # Ensure the dictionary directory contains at least one file
    if os.path.isdir(DATA_DICTIONARY_DIR) and not os.listdir(DATA_DICTIONARY_DIR):
        raise FileNotFoundError(
            f"Dictionary directory is empty: {DATA_DICTIONARY_DIR}"
        )

    # --- LOG FINAL STATE ---
    logger.info(
        "Config loaded | study=%s",
        STUDY_NAME,
    )
