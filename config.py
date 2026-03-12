# config.py
"""Centralized configuration management for RePORTaLiN with dynamic study detection.

This module serves as the single source of truth for all configuration settings,
file paths, and directory structures used throughout the RePORTaLiN pipeline. It
implements a fail-fast validation philosophy to catch configuration errors early,
before any data processing begins.

Architecture Philosophy:
    **Convention over Configuration**: The module auto-detects the active study
    from the directory structure (e.g., `data/raw/Indo-VAP/`) rather than requiring
    manual configuration. This reduces setup friction while maintaining flexibility
    for multi-study deployments.

    **Fail-Fast Validation**: The `validate_config()` function checks all critical
    paths at startup and raises descriptive errors immediately if anything is
    missing. This prevents silent failures deep in the pipeline.

    **Immutable Constants**: All paths are computed once at import time and should
    be treated as immutable. This ensures consistency across all modules.

Directory Structure:
    The expected project structure is::

        RePORTaLiN/
        ├── data/                          # RAW STUDY DATA ONLY — never write processed output here
        │   └── raw/
        │       └── {STUDY_NAME}/          # Raw Trio files (contains PHI)
        │           ├── datasets/          # Excel/CSV source files
        │           ├── annotated_pdfs/    # PDF forms with annotations
        │           └── data_dictionary/   # Field definitions and mappings
        ├── output/                        # ALL processed artifacts go here
        │   ├── clean/
        │   │   ├── jsonl/                 # De-identified JSONL (dataset, PDF, dict)
        │   │   ├── audit/                 # PHI audit reports
        │   │   └── variables/             # Variable registry + form schemas
        │   ├── index/
        │   │   └── {STUDY_NAME}/          # FAISS index (built from clean only)
        │   ├── keyvault/
        │   │   └── {STUDY_NAME}/          # Encrypted mappings (never in LLM path)
        │   ├── session_tmp/               # Ephemeral session data
        │   ├── data_dictionary_mappings/  # Parsed JSON dictionaries
        │   ├── {STUDY_NAME}/              # Extracted JSONL records
        │   │   ├── datasets/              # Dataset extraction output
        │   │   │   ├── original/          # Raw extraction output
        │   │   │   └── cleaned/           # Validated/cleaned records
        │   │   └── pdf_extractions/       # PDF-to-JSONL extraction output (flat)
        │   ├── deidentified/              # De-identified datasets (optional)
        │   └── vector_db/                 # FAISS + BM25 index storage
        ├── .logs/                         # Application logs
        └── tmp/                           # Temporary/scratch files

Study Detection Algorithm:
    1. Scan `data/raw/` directory for subdirectories
    2. Exclude system directories (`.backup`, `.DS_Store`, etc.)
    3. Check each candidate for a `datasets/` subdirectory
    4. Return first valid study name (alphabetically sorted)
    5. Fall back to `DEFAULT_DATASET_NAME` ("Indo-VAP") if none found

Vector Database Integration:
    Uses FAISS as the primary vector backend (file-based, portable to HPC).

Configuration Categories:
    - **Base Paths**: Project root, data, output, logs, temp directories
    - **Study Configuration**: Auto-detected study name and study-specific paths
    - **Study Data Directories**: Datasets, PDFs, data dictionary locations
    - **Output Directories**: Processed data and vector database storage
    - **Vector DB Settings**: Chunking, embeddings, collection names, search params
    - **Logging**: Log levels, logger names, file paths

Module Attributes:
    BASE_DIR (str): Absolute path to project root directory
    DATA_DIR (str): Path to `data/` directory (parent of raw/)
    OUTPUT_DIR (str): Base directory for all pipeline outputs
    STUDY_NAME (str): Auto-detected current study name (e.g., "Indo-VAP")
    DATASETS_DIR (str): Directory containing Excel/CSV dataset files
    FAISS_EMBEDDING_MODEL (str): Embedding model for FAISS dense retrieval (BAAI/bge-m3)

    See `__all__` for complete list of exported symbols.

Example:
    >>> # Import configuration (auto-detects study from directory structure)
    >>> import config
    >>> print(config.STUDY_NAME)  # doctest: +SKIP
    'Indo-VAP'
    >>> print(config.DATASETS_DIR)  # doctest: +SKIP
    '/path/to/RePORTaLiN/data/raw/Indo-VAP/datasets'

    >>> # Validate configuration before processing
    >>> try:
    ...     config.validate_config()
    ...     print("Configuration valid!")
    ... except FileNotFoundError as e:  # doctest: +SKIP
    ...     print(f"Configuration error: {e}")

    >>> # Ensure output directories exist
    >>> config.ensure_directories()  # Creates output/, .logs/, tmp/, etc.

Notes:
    - This module has zero external dependencies except stdlib
    - All paths use `os.path.join()` for cross-platform compatibility
    - Configuration is loaded at import time (eager evaluation)
    - Use `validate_config()` in main.py before starting any pipeline steps
    - Directory creation is idempotent (safe to call multiple times)

See Also:
    main.py: Calls `validate_config()` and `ensure_directories()` at startup
    __version__.py: Version information used in configuration
"""

import logging
import os

# Safe version import with fallback
try:
    from __version__ import __version__
except ImportError:
    __version__ = "0.3.0"

# Constants
DEFAULT_DATASET_NAME = "Indo-VAP"  # Default study name

# Explicitly define public API
__all__ = [
    # Base paths
    "BASE_DIR",
    "DATA_DIR",
    "RAW_DATA_DIR",
    "OUTPUT_DIR",
    "LOGS_DIR",
    "TMP_DIR",
    # Canonical data zones (Phase 2)
    "CLEAN_DIR",
    "CLEAN_JSONL_DIR",
    "CLEAN_AUDIT_DIR",
    "CLEAN_VARIABLES_DIR",
    "INDEX_DIR",
    "KEYVAULT_DIR",
    "SESSION_TMP_DIR",
    # Study-scoped zone paths
    "study_zone_path",
    "STUDY_CLEAN_JSONL_DIR",
    "STUDY_CLEAN_AUDIT_DIR",
    "STUDY_CLEAN_VARIABLES_DIR",
    "STUDY_INDEX_DIR",
    "STUDY_KEYVAULT_DIR",
    "STUDY_FORM_SCHEMAS_DIR",
    # Study configuration
    "STUDY_NAME",
    "STUDY_DATA_DIR",
    # Study data directories
    "DATASETS_DIR",
    "ANNOTATED_PDFS_DIR",
    "DATA_DICTIONARY_DIR",
    # Output directories
    "DICTIONARY_EXCEL_FILE",
    "DICTIONARY_JSON_OUTPUT_DIR",
    "DATASET_EXTRACTIONS_DIR",
    "PDF_EXTRACTIONS_DIR",
    # Vector database configuration
    "VECTOR_DB_DIR",
    "CHUNK_SIZE",
    "CHUNK_OVERLAP",
    "CHUNK_STRATEGY",
    "BATCH_SIZE",
    "PDF_COLLECTION",
    "JSONL_COLLECTION",
    "JSONL_COLLECTION_CLEANED",
    "JSONL_COLLECTION_ORIGINAL",
    "DEFAULT_SEARCH_LIMIT",
    # FAISS/BM25 Hybrid Search configuration (v2.0)
    "FAISS_INDEX_DIR",
    "FAISS_GLOBAL_INDEX",
    "FAISS_SESSION_INDEX_DIR",
    "FAISS_EMBEDDING_MODEL",
    "FAISS_EMBEDDING_DIM",
    "FAISS_USE_GPU",
    "BM25_INDEX_DIR",
    "BM25_GLOBAL_INDEX",
    "BM25_TOKENIZER",
    "RERANKER_MODEL",
    "RERANKER_TOP_K",
    "RRF_K",
    "DENSE_WEIGHT",
    "SPARSE_WEIGHT",
    "RETRIEVAL_TOP_K",
    "FINAL_TOP_K",
    # Local LLM configuration (v2.0)
    "MODELS_DIR",
    "GGUF_MODEL_PATH",
    "GGUF_MODEL_ALTERNATIVES",
    "LLM_CONTEXT_WINDOW",
    "LLM_MAX_TOKENS",
    "LLM_GPU_LAYERS",
    "LLM_CPU_THREADS",
    "LLM_TEMPERATURE",
    "LLM_TOP_P",
    "LLM_TOP_K",
    "LLM_REPEAT_PENALTY",
    "LLM_USE_MMAP",
    "LLM_USE_MLOCK",
    "LLM_BATCH_SIZE",
    # LLM Provider configuration (v2.0)
    "LLM_PROVIDER",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "OPENAI_BASE_URL",
    "OPENAI_ORGANIZATION",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_BASE_URL",
    "GOOGLE_API_KEY",
    "GOOGLE_MODEL",
    "OLLAMA_BASE_URL",
    "OLLAMA_MODEL",
    # RAG configuration (v2.0)
    "RAG_USE_ROUTER",
    "RAG_USE_QUERY_TRANSFORM",
    "RAG_USE_GRADING",
    "RAG_MAX_RETRIES",
    "RAG_MIN_RETRIEVAL_DOCS",
    "RAG_GRADING_STRICTNESS",
    # Configuration constants
    "LOG_LEVEL",
    "LOG_NAME",
    "DEFAULT_DATASET_NAME",
    # Public functions
    "ensure_directories",
    "validate_config",
    "detect_study_name",
]

# ============================================================================
# BASE PATHS
# ============================================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
"""Absolute path to the project root directory."""

DATA_DIR = os.path.join(BASE_DIR, "data")
"""Path to the top-level data directory."""

RAW_DATA_DIR = os.path.join(DATA_DIR, "raw")
"""Raw Vault: raw Trio files + raw JSONL. Contains PHI — never expose to LLM."""

OUTPUT_DIR = os.path.join(BASE_DIR, "output")
"""Base directory for all output files."""

LOGS_DIR = os.path.join(BASE_DIR, ".logs")
"""Directory for log files."""

TMP_DIR = os.path.join(BASE_DIR, "tmp")
"""Directory for temporary files."""

# ============================================================================
# CANONICAL DATA ZONES (Phase 2)
# ============================================================================
# ALL processed artifacts live under OUTPUT_DIR — never under DATA_DIR.
# DATA_DIR (data/) is reserved exclusively for raw study data.

CLEAN_DIR = os.path.join(OUTPUT_DIR, "clean")
"""Clean Zone root: de-identified JSONL + variable registry artifacts."""

CLEAN_JSONL_DIR = os.path.join(CLEAN_DIR, "jsonl")
"""De-identified JSONL outputs (dataset sanitized; PDF + dictionary forwarded)."""

CLEAN_AUDIT_DIR = os.path.join(CLEAN_DIR, "audit")
"""PHI audit reports."""

CLEAN_VARIABLES_DIR = os.path.join(CLEAN_DIR, "variables")
"""Variable registry artifacts."""

INDEX_DIR = os.path.join(OUTPUT_DIR, "index")
"""Index Zone root: FAISS indexes and metadata. Built from CLEAN only."""

KEYVAULT_DIR = os.path.join(OUTPUT_DIR, "keyvault")
"""Key Vault root: encrypted mapping artifacts. Never mount into LLM runtime."""

SESSION_TMP_DIR = os.path.join(OUTPUT_DIR, "session_tmp")
"""Ephemeral session data. Must be wipeable."""


def study_zone_path(zone_root: str, study: str | None = None) -> str:
    """Return ``zone_root/{study}/``, defaulting to the active STUDY_NAME.

    Every data zone is study-scoped so multiple studies coexist cleanly.
    """
    return os.path.join(zone_root, study or STUDY_NAME)


# ============================================================================
# STUDY DETECTION
# ============================================================================


def detect_study_name() -> str:
    """Detect and return the active study name from the data directory structure.

    This function implements automatic study detection by scanning the `data/raw/`
    directory for subdirectories that contain a valid study structure. A valid
    study must have a `datasets/` subdirectory containing Excel/CSV files.

    The detection algorithm prioritizes alphabetically-first valid studies and
    falls back to `DEFAULT_DATASET_NAME` if no valid study is found. This
    fail-safe behavior ensures the configuration never fails at import time.

    Detection Algorithm:
        1. Check if `DATA_DIR` exists; return default if not
        2. List all subdirectories in `DATA_DIR`
        3. Filter out system/hidden directories (`.backup`, `.DS_Store`, etc.)
        4. Sort candidates alphabetically for deterministic selection
        5. Check each candidate for a `datasets/` subdirectory
        6. Return first valid candidate, or default if none found

    Excluded Directories:
        - `.backup`: Backup directories
        - `.DS_Store`: macOS metadata
        - `output`: Pipeline output (not a study)
        - Any directory starting with `.` (hidden directories)

    Returns:
        str: The detected study name (e.g., "Indo-VAP"), or DEFAULT_DATASET_NAME
            ("Indo-VAP") if no valid study is found. Never returns None.

    Example:
        >>> # Assume data/raw/ contains: data/raw/Indo-VAP/datasets/, data/raw/Study-B/
        >>> import config
        >>> config.detect_study_name()  # doctest: +SKIP
        'Indo-VAP'

        >>> # If no valid study exists, falls back to default
        >>> # (Empty data/raw/ directory case)
        >>> config.DEFAULT_DATASET_NAME
        'Indo-VAP'

    Notes:
        - This function is called once at module import time
        - Silent fallback on OSError/PermissionError (returns default)
        - No exceptions raised - always returns a valid string
        - Uses sorted() for deterministic ordering across platforms
        - Changes to data/raw/ directory require module reload to take effect

    See Also:
        validate_config: Validates that the detected study actually exists
        STUDY_NAME: Module-level constant storing the detected study name
    """
    if not os.path.exists(RAW_DATA_DIR):
        return DEFAULT_DATASET_NAME

    try:
        # Exclude system/backup directories
        exclude_dirs = {".backup", ".DS_Store", "output"}

        # Get all potential study directories
        candidates = [
            d
            for d in os.listdir(RAW_DATA_DIR)
            if os.path.isdir(os.path.join(RAW_DATA_DIR, d))
            and not d.startswith(".")
            and d not in exclude_dirs
        ]

        # Find first directory with valid study structure
        for candidate in sorted(candidates):
            study_path = os.path.join(RAW_DATA_DIR, candidate)
            datasets_path = os.path.join(study_path, "datasets")

            # Valid study must have datasets/ directory
            if os.path.isdir(datasets_path):
                return candidate

        # No valid study found
        return DEFAULT_DATASET_NAME

    except (OSError, PermissionError):
        # Silent fallback on errors during initialization
        return DEFAULT_DATASET_NAME


# ============================================================================
# STUDY CONFIGURATION
# ============================================================================

STUDY_NAME = detect_study_name()
"""Name of the current study, automatically detected from data directory."""

STUDY_DATA_DIR = os.path.join(RAW_DATA_DIR, STUDY_NAME)
"""Base directory for the current study's raw data (e.g., data/raw/Indo-VAP/)."""

# Pre-computed study-scoped zone paths for the active study
STUDY_CLEAN_JSONL_DIR = study_zone_path(CLEAN_JSONL_DIR)
"""output/clean/jsonl/{STUDY_NAME}/ — sanitized JSONL for the active study."""

STUDY_CLEAN_AUDIT_DIR = study_zone_path(CLEAN_AUDIT_DIR)
"""output/clean/audit/{STUDY_NAME}/ — PHI audit reports for the active study."""

STUDY_CLEAN_VARIABLES_DIR = study_zone_path(CLEAN_VARIABLES_DIR)
"""output/clean/variables/{STUDY_NAME}/ — variable registry for the active study."""

STUDY_INDEX_DIR = study_zone_path(INDEX_DIR)
"""output/index/{STUDY_NAME}/ — FAISS artifacts for the active study."""

STUDY_KEYVAULT_DIR = study_zone_path(KEYVAULT_DIR)
"""output/keyvault/{STUDY_NAME}/ — encrypted mapping for the active study."""

STUDY_FORM_SCHEMAS_DIR = os.path.join(STUDY_CLEAN_VARIABLES_DIR, "form_schemas")
"""output/clean/variables/{STUDY_NAME}/form_schemas/ — per-form variable schemas."""


# ============================================================================
# STUDY DATA DIRECTORIES
# ============================================================================

DATASETS_DIR = os.path.join(STUDY_DATA_DIR, "datasets")
"""Directory containing study dataset files (Excel/CSV files)."""

ANNOTATED_PDFS_DIR = os.path.join(STUDY_DATA_DIR, "annotated_pdfs")
"""Directory containing annotated PDF files for the study."""

DATA_DICTIONARY_DIR = os.path.join(STUDY_DATA_DIR, "data_dictionary")
"""Directory containing data dictionary and mapping specification files."""


# ============================================================================
# FILE PATHS
# ============================================================================

DICTIONARY_EXCEL_FILE = os.path.join(DATA_DICTIONARY_DIR, "RePORT_DEB_to_Tables_mapping.xlsx")
"""Path to the data dictionary Excel file."""


# ============================================================================
# OUTPUT DIRECTORIES
# ============================================================================

DICTIONARY_JSON_OUTPUT_DIR = os.path.join(OUTPUT_DIR, "data_dictionary_mappings")
"""Output directory for processed data dictionary files."""

DATASET_EXTRACTIONS_DIR = os.path.join(OUTPUT_DIR, STUDY_NAME, "datasets")
"""Output directory for dataset JSONL extraction (original/ and cleaned/ inside)."""

PDF_EXTRACTIONS_DIR = os.path.join(OUTPUT_DIR, STUDY_NAME, "pdf_extractions")
"""Output directory for PDF-to-JSONL extraction results (flat, one per PDF)."""


# ============================================================================
# VECTOR DATABASE CONFIGURATION
# ============================================================================

VECTOR_DB_DIR = os.path.join(OUTPUT_DIR, "vector_db")
"""Base directory for vector database storage."""

# ============================================================================
# FAISS/BM25 HYBRID SEARCH CONFIGURATION (v2.0)
# ============================================================================
# Added: December 8, 2025
# Purpose: Phase 1 hybrid search infrastructure for RePORTaLiN v2.0

FAISS_INDEX_DIR = os.path.join(VECTOR_DB_DIR, "faiss")
"""Directory for FAISS index files."""

FAISS_GLOBAL_INDEX = os.path.join(FAISS_INDEX_DIR, "global_index")
"""Path to the global FAISS index (pre-computed, read-only)."""

FAISS_SESSION_INDEX_DIR = os.path.join(TMP_DIR, "session_indexes")
"""Directory for ephemeral session FAISS indexes."""

# BM25 Index Configuration
BM25_INDEX_DIR = os.path.join(VECTOR_DB_DIR, "bm25")
"""Directory for BM25 index files."""

BM25_GLOBAL_INDEX = os.path.join(BM25_INDEX_DIR, "global_bm25")
"""Path to the global BM25 index (pre-computed, read-only)."""

# Hybrid Search Embedding Model
FAISS_EMBEDDING_MODEL = "BAAI/bge-m3"
"""Embedding model for FAISS dense retrieval (1024 dimensions)."""

FAISS_EMBEDDING_DIM = 1024
"""Dimension of bge-m3 embeddings."""

FAISS_USE_GPU = False
"""Whether to use GPU for FAISS operations (requires faiss-gpu package)."""

# BM25 Tokenizer Configuration
BM25_TOKENIZER = "medical"
"""Tokenizer type for BM25: 'medical', 'word_punct', or 'simple'."""

# Cross-Encoder Reranker Configuration
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
"""Cross-Encoder model for re-ranking retrieved documents."""

RERANKER_TOP_K = 5
"""Number of documents to keep after re-ranking."""

# Reciprocal Rank Fusion Configuration
RRF_K = 60
"""RRF constant k (standard value for balanced fusion)."""

DENSE_WEIGHT = 0.5
"""Weight for dense (FAISS) retrieval in hybrid search."""

SPARSE_WEIGHT = 0.5
"""Weight for sparse (BM25) retrieval in hybrid search."""

# Retrieval Parameters
RETRIEVAL_TOP_K = 20
"""Number of candidates to retrieve before re-ranking."""

FINAL_TOP_K = 5
"""Number of final results to return after re-ranking."""

# Chunking parameters (based on Pinecone best practices for document chunking)
CHUNK_SIZE = 1024
"""Target chunk size in tokens (optimal for clinical data based on analysis)."""

CHUNK_OVERLAP = 150
"""Overlap between chunks in tokens (preserves context across boundaries)."""

CHUNK_STRATEGY = "document_structure"
"""Chunking strategy: 'document_structure' for structure-based chunking."""

# Legacy EMBEDDING_MODEL / EMBEDDING_DIM removed — use FAISS_EMBEDDING_MODEL
# and FAISS_EMBEDDING_DIM (BAAI/bge-m3, 1024d) for all embedding operations.

BATCH_SIZE = 32
"""Batch size for embedding generation."""

# Collection names for two-collection architecture
# Format: {STUDY_NAME}_{dataset_type} - preserves hierarchical study-based naming
PDF_COLLECTION = f"{STUDY_NAME}_pdf_forms"
"""Collection name for PDF form documents (study-based naming: {study_name}_pdf_forms)."""

# JSONL collection names support both 'cleaned' and 'original' datasets
JSONL_COLLECTION = f"{STUDY_NAME}_jsonl_records"
"""Collection name for JSONL patient records (study-based naming: {study_name}_jsonl_records)."""

JSONL_COLLECTION_CLEANED = f"{STUDY_NAME}_jsonl_records_cleaned"
"""Collection name for cleaned JSONL records (study-based naming: {study_name}_jsonl_records_cleaned)."""

JSONL_COLLECTION_ORIGINAL = f"{STUDY_NAME}_jsonl_records_original"
"""Collection name for original JSONL records (study-based naming: {study_name}_jsonl_records_original)."""

# Query parameters
DEFAULT_SEARCH_LIMIT = 10
"""Default number of results to return from vector search."""


# ============================================================================
# LOCAL LLM CONFIGURATION (llama-cpp-python)
# ============================================================================
# Added: December 8, 2025
# Purpose: Phase 3 local LLM inference for air-gapped HPC environments

MODELS_DIR = os.path.join(BASE_DIR, "models")
"""Directory containing GGUF model files."""

# GGUF Model Path - Default to Llama 3 8B if available
GGUF_MODEL_PATH = os.path.join(MODELS_DIR, "Meta-Llama-3-8B-Instruct.Q4_K_M.gguf")
"""Path to the default GGUF model file for local inference."""

# Alternative model paths (fallbacks)
GGUF_MODEL_ALTERNATIVES = [
    os.path.join(MODELS_DIR, "Meta-Llama-3-8B-Instruct.Q4_K_M.gguf"),
    os.path.join(MODELS_DIR, "llama-3-8b-instruct.Q4_K_M.gguf"),
    os.path.join(MODELS_DIR, "mistral-7b-instruct.Q4_K_M.gguf"),
]
"""List of alternative GGUF model paths to try if primary not found."""

# Context Window Configuration
LLM_CONTEXT_WINDOW = 4096
"""Maximum context window size in tokens (default: 4096)."""

LLM_MAX_TOKENS = 1024
"""Maximum tokens to generate per response."""

# GPU Configuration
LLM_GPU_LAYERS = 0
"""
Number of layers to offload to GPU:
  - 0: CPU only (safest for memory-constrained systems)
  - -1: All layers on GPU (fastest, requires sufficient VRAM)
  - N: Specific number of layers (partial offload)

Recommended settings by GPU VRAM:
  - 8GB VRAM: 20-25 layers for 8B model
  - 16GB VRAM: All layers (-1) for 8B model
  - 24GB+ VRAM: All layers (-1) for larger models
"""

LLM_CPU_THREADS = None
"""
Number of CPU threads for inference.
None = auto-detect (uses all available cores).
Set explicitly for HPC job scheduler compatibility.
"""

# Generation Parameters
LLM_TEMPERATURE = 0.7
"""Sampling temperature (0.0 = deterministic, 1.0 = creative)."""

LLM_TOP_P = 0.95
"""Top-p (nucleus) sampling parameter."""

LLM_TOP_K = 40
"""Top-k sampling parameter."""

LLM_REPEAT_PENALTY = 1.1
"""Repetition penalty to reduce redundant text."""

# Memory Management
LLM_USE_MMAP = True
"""Use memory mapping for model loading (recommended for large models)."""

LLM_USE_MLOCK = False
"""Lock model in RAM (prevents swapping, requires sufficient memory)."""

LLM_BATCH_SIZE = 512
"""Batch size for prompt processing (higher = faster, more memory)."""

# Provider Configuration
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "llamacpp")
"""
Default LLM provider. Supported providers:
  - 'openai': OpenAI API (GPT-4, GPT-3.5-turbo) - requires OPENAI_API_KEY
  - 'anthropic': Anthropic API (Claude 3) - requires ANTHROPIC_API_KEY
  - 'google': Google AI (Gemini) - requires GOOGLE_API_KEY
  - 'ollama': Local Ollama server - no API key required
  - 'llamacpp': Local GGUF model via llama-cpp-python - no API key required
  - 'custom': OpenAI-compatible custom endpoint
"""

# ============================================================================
# OPENAI CONFIGURATION
# ============================================================================
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
"""OpenAI API key for GPT model access."""

OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4")
"""Default OpenAI model (gpt-4, gpt-4-turbo, gpt-3.5-turbo)."""

OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL")
"""Custom OpenAI API endpoint (for Azure, proxies, etc.)."""

OPENAI_ORGANIZATION = os.environ.get("OPENAI_ORGANIZATION")
"""OpenAI organization ID (optional)."""

# ============================================================================
# ANTHROPIC CONFIGURATION
# ============================================================================
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
"""Anthropic API key for Claude model access."""

ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022")
"""Default Anthropic model (claude-3-opus, claude-3-sonnet, claude-3-haiku)."""

ANTHROPIC_BASE_URL = os.environ.get("ANTHROPIC_BASE_URL")
"""Custom Anthropic API endpoint (optional)."""

# ============================================================================
# GOOGLE AI CONFIGURATION
# ============================================================================
GOOGLE_API_KEY = os.environ.get("GOOGLE_API_KEY")
"""Google AI API key for Gemini model access."""

GOOGLE_MODEL = os.environ.get("GOOGLE_MODEL", "gemini-1.5-pro")
"""Default Google AI model (gemini-1.5-pro, gemini-pro)."""

# ============================================================================
# OLLAMA CONFIGURATION
# ============================================================================
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
"""Base URL for Ollama server."""

OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3:8b")
"""Default Ollama model."""


# ============================================================================
# RAG CONFIGURATION
# ============================================================================
# Added: December 8, 2025
# Purpose: Phase 2 RAG workflow configuration

RAG_USE_ROUTER = True
"""Enable intent router for query classification."""

RAG_USE_QUERY_TRANSFORM = True
"""Enable LLM-based query transformation."""

RAG_USE_GRADING = True
"""Enable hallucination grading with self-correction."""

RAG_MAX_RETRIES = 2
"""Maximum generation retries on grading failure."""

RAG_MIN_RETRIEVAL_DOCS = 1
"""Minimum documents required to attempt answer generation."""

RAG_GRADING_STRICTNESS = 0.7
"""Grading strictness (0.0 = lenient, 1.0 = strict)."""


# ============================================================================
# LOGGING CONFIGURATION
# ============================================================================

LOG_LEVEL = logging.INFO
"""Logging verbosity level (default: INFO)."""

LOG_NAME = "reportalin"
"""Logger instance name used throughout the application."""


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================


def ensure_directories() -> None:
    """Create all necessary output directories if they don't already exist.

    This function ensures the required directory structure exists before any
    pipeline operations begin. It creates directories idempotently (safe to
    call multiple times) and never raises errors if directories already exist.

    The function creates the following directories:
        - `output/`: Base directory for all pipeline outputs
        - `.logs/`: Application log files
        - `tmp/`: Temporary/scratch files
        - `output/data_dictionary_mappings/`: Parsed JSON dictionaries
        - `output/{STUDY_NAME}/datasets/`: Dataset extraction output (original/ + cleaned/)
        - `output/{STUDY_NAME}/pdf_extractions/`: PDF-to-JSONL extraction output
        - `output/vector_db/`: Vector database storage base
        - `output/clean/`: De-identified JSONL, audit reports, variable registry
        - `output/index/`: FAISS indexes per study
        - `output/keyvault/`: Encrypted mapping artifacts
        - `output/session_tmp/`: Ephemeral session data

    All directories are created with `exist_ok=True`, making this function
    safe to call at any point in the pipeline without side effects.

    Returns:
        None: This function has no return value. It performs directory creation
            as a side effect and never raises exceptions.

    Example:
        >>> import config
        >>> # Safe to call multiple times - idempotent operation
        >>> config.ensure_directories()
        >>> config.ensure_directories()  # No error, no duplicate creation

        >>> # Verify directories were created
        >>> import os
        >>> os.path.exists(config.OUTPUT_DIR)  # doctest: +SKIP
        True
        >>> os.path.exists(config.LOGS_DIR)  # doctest: +SKIP
        True

    Notes:
        - Uses `os.makedirs(exist_ok=True)` for idempotent creation
        - Never raises OSError even if directories already exist
        - Creates parent directories automatically (recursive creation)
        - Should be called early in main.py after configuration validation
        - Does NOT create study data directories (those must exist beforehand)

    See Also:
        validate_config: Validates that input directories exist
        main.py: Calls this function after validate_config() at startup
    """
    directories = [
        OUTPUT_DIR,
        LOGS_DIR,
        TMP_DIR,
        DICTIONARY_JSON_OUTPUT_DIR,
        PDF_EXTRACTIONS_DIR,
        DATASET_EXTRACTIONS_DIR,
        VECTOR_DB_DIR,
        # FAISS/BM25 directories (v2.0)
        FAISS_INDEX_DIR,
        FAISS_SESSION_INDEX_DIR,
        BM25_INDEX_DIR,
        # Canonical data zones (Phase 2)
        CLEAN_JSONL_DIR,
        CLEAN_AUDIT_DIR,
        CLEAN_VARIABLES_DIR,
        INDEX_DIR,
        KEYVAULT_DIR,
        SESSION_TMP_DIR,
        # Study-scoped zone directories
        STUDY_CLEAN_JSONL_DIR,
        STUDY_CLEAN_AUDIT_DIR,
        STUDY_CLEAN_VARIABLES_DIR,
        STUDY_INDEX_DIR,
        STUDY_KEYVAULT_DIR,
        STUDY_FORM_SCHEMAS_DIR,
    ]
    for directory in directories:
        os.makedirs(directory, exist_ok=True)


def validate_config() -> None:
    """Validate that all required directories and files exist before processing.

    This function implements fail-fast validation by checking that the expected
    directory structure and critical files are in place before any pipeline
    operations begin. It raises descriptive FileNotFoundError exceptions with
    helpful messages indicating exactly what's missing and where it should be.

    Validation Rules:
        The function checks the following in order:

        1. **DATA_DIR** (`data/`): Base data directory
        2. **STUDY_DATA_DIR** (`data/raw/{STUDY_NAME}/`): Detected study directory
        3. **DATASETS_DIR** (`data/raw/{STUDY_NAME}/datasets/`): Excel/CSV files
        4. **ANNOTATED_PDFS_DIR** (`data/raw/{STUDY_NAME}/annotated_pdfs/`): PDF forms
        5. **DATA_DICTIONARY_DIR** (`data/raw/{STUDY_NAME}/data_dictionary/`): Mappings
        6. **DICTIONARY_EXCEL_FILE**: The data dictionary Excel file itself

    Each check provides a detailed error message showing:
        - What is missing (path and purpose)
        - Where it should be located (expected structure)
        - How to fix it (create the directory or file)

    Returns:
        None: Returns nothing if validation passes. All checks are performed
            via side effects (raising exceptions on failure).

    Raises:
        FileNotFoundError: Raised immediately when any required directory or
            file is missing. The error message includes:
            - The missing path (absolute)
            - The expected directory structure
            - Guidance on how to resolve the issue

    Example:
        >>> import config
        >>> # Successful validation (requires actual data setup)
        >>> try:
        ...     config.validate_config()
        ...     print("Configuration is valid!")
        ... except FileNotFoundError as e:  # doctest: +SKIP
        ...     print(f"Missing: {e}")

        >>> # Example error message when data/raw/ is missing:
        >>> # FileNotFoundError: Raw data directory not found: /path/to/data/raw

        >>> # Example error message when datasets/ is missing:
        >>> # FileNotFoundError: Datasets directory not found: /path/to/data/raw/Indo-VAP/datasets
        >>> # Expected structure: data/raw/Indo-VAP/datasets/

    Notes:
        - Call this BEFORE `ensure_directories()` to validate inputs first
        - Does NOT create any directories (read-only validation)
        - Checks are ordered from general to specific (data/raw/ → study/ → subdirs)
        - Used in main.py to prevent silent failures during processing
        - Error messages are designed for end-user troubleshooting

    See Also:
        ensure_directories: Creates output directories (call after validation)
        main.py: Calls this at startup and handles FileNotFoundError
        detect_study_name: Auto-detects study name used in validation
    """
    if not os.path.exists(RAW_DATA_DIR):
        raise FileNotFoundError(f"Raw data directory not found: {RAW_DATA_DIR}")

    if not os.path.exists(STUDY_DATA_DIR):
        raise FileNotFoundError(
            f"Study directory not found: {STUDY_DATA_DIR}\n"
            f"Expected structure: data/raw/{STUDY_NAME}/"
        )

    if not os.path.exists(DATASETS_DIR):
        raise FileNotFoundError(
            f"Datasets directory not found: {DATASETS_DIR}\n"
            f"Expected structure: data/raw/{STUDY_NAME}/datasets/"
        )

    if not os.path.exists(ANNOTATED_PDFS_DIR):
        raise FileNotFoundError(
            f"Annotated PDFs directory not found: {ANNOTATED_PDFS_DIR}\n"
            f"Expected structure: data/raw/{STUDY_NAME}/annotated_pdfs/"
        )

    if not os.path.exists(DATA_DICTIONARY_DIR):
        raise FileNotFoundError(
            f"Data dictionary directory not found: {DATA_DICTIONARY_DIR}\n"
            f"Expected structure: data/raw/{STUDY_NAME}/data_dictionary/"
        )

    if not os.path.exists(DICTIONARY_EXCEL_FILE):
        raise FileNotFoundError(
            f"Data dictionary file not found: {DICTIONARY_EXCEL_FILE}\n"
            f"Expected file: data/raw/{STUDY_NAME}/data_dictionary/RePORT_DEB_to_Tables_mapping.xlsx"
        )
