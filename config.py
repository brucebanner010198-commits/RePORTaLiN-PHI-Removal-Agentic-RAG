# config.py
"""Centralized configuration management for RePORTaLiN (single-study mode).

This module serves as the single source of truth for all configuration settings,
file paths, and directory structures used throughout the RePORTaLiN pipeline. It
implements a fail-fast validation philosophy to catch configuration errors early,
before any data processing begins.

Architecture Philosophy:
    **Single-Study Mode**: The module auto-detects the one active study
    from the directory structure (e.g., `data/raw/Indo-VAP/`). There is only
    one active study at a time. The user provides the LLM; the system provides
    study-specific RAG, chunking, vector DB, retrieval, grounding, and
    deterministic warnings.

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
        │   ├── {STUDY_NAME}/              # Study-scoped processed artifacts
        │   │   ├── datasets/              # Raw extraction output (original/ + cleaned/)
        │   │   ├── clean/
        │   │   │   ├── jsonl/             # De-identified JSONL
        │   │   │   │   ├── data_dictionary_mappings/  # Parsed JSON dictionaries
        │   │   │   │   ├── datasets/cleaned/          # Sanitized dataset JSONL
        │   │   │   │   └── pdf_extractions/           # PDF-to-JSONL extraction output (flat)
        │   │   │   ├── audit/             # PHI audit reports
        │   │   │   └── variables/         # Variable registry + form schemas
        │   │   │       └── form_schemas/
        │   │   ├── chunks/                # Chunked JSONL for indexing
        │   │   ├── index/                 # Search index (reserved)
        │   │   └── keyvault/              # Encrypted mappings (never in LLM path)
        │   ├── session_tmp/               # Ephemeral session data (shared)
        │   └── vector_db/                 # Shared vector DB backend (reserved)
        ├── .logs/                         # Application logs
        └── tmp/                           # Temporary/scratch files

Study Detection Algorithm:
    1. Scan `data/raw/` directory for subdirectories
    2. Exclude system directories (`.backup`, `.DS_Store`, etc.)
    3. Check each candidate for a `datasets/` subdirectory
    4. Return the single valid study name (alphabetically sorted, first match)
    5. Fall back to `DEFAULT_DATASET_NAME` ("Indo-VAP") if none found
    6. Only one study is active at a time (single-study mode)

Vector Database Integration:
    Chunking utilities produce study-specific JSONL chunks.
    FAISS ``IndexFlatIP`` and ``sentence-transformers`` embeddings were
    re-added in v0.13 (Phase 10).  ``make build-index`` builds the index;
    the evidence retriever (Phase 11) queries it at runtime.

Configuration Categories:
    - **Base Paths**: Project root, data, output, logs, temp directories
    - **Study Configuration**: Auto-detected study name and study-specific paths
    - **Study Data Directories**: Datasets, PDFs, data dictionary locations
    - **Output Directories**: Processed data and vector database storage
    - **Vector DB Settings**: Chunking, collection names, search params
    - **Logging**: Log levels, logger names, file paths

Module Attributes:
    BASE_DIR (str): Absolute path to project root directory
    DATA_DIR (str): Path to `data/` directory (parent of raw/)
    OUTPUT_DIR (str): Base directory for all pipeline outputs
    STUDY_NAME (str): Auto-detected current study name (e.g., "Indo-VAP")
    DATASETS_DIR (str): Directory containing Excel/CSV dataset files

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
    # Canonical data zones — study-scoped (all under output/{STUDY}/)
    "STUDY_CLEAN_DIR",
    "STUDY_CLEAN_JSONL_DIR",
    "STUDY_CLEAN_AUDIT_DIR",
    "STUDY_CLEAN_VARIABLES_DIR",
    "STUDY_CHUNKS_DIR",
    "STUDY_INDEX_DIR",
    "STUDY_KEYVAULT_DIR",
    "SESSION_TMP_DIR",
    "STUDY_CLEAN_DATASETS_DIR",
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
    "TRIO_BUNDLE_DIR",
    # Vector database configuration (legacy — retained for directory layout)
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
    "SUPPORTED_LLM_PROVIDERS",
    "LLM_PROVIDER_LABELS",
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
    # Security / PHI configuration
    "PHI_JURISDICTION",
    "PHI_PRESIDIO_ENABLED",
    "PHI_PRESIDIO_THRESHOLD",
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
# CANONICAL DATA ZONES — study-scoped layout
# ============================================================================
# ALL processed artifacts live under OUTPUT_DIR/{STUDY_NAME}/ — never under DATA_DIR.
# DATA_DIR (data/) is reserved exclusively for raw study data.
#
# Study-scoped layout:
#   output/{STUDY}/clean/jsonl/data_dictionary_mappings/ — parsed dict JSONL
#   output/{STUDY}/clean/jsonl/datasets/cleaned/         — sanitized dataset JSONL (Phase 6 only)
#   output/{STUDY}/clean/jsonl/pdf_extractions/          — PDF-to-JSONL extraction output (flat)
#   output/{STUDY}/clean/audit/                          — PHI audit reports
#   output/{STUDY}/clean/variables/                      — variable registry
#   output/{STUDY}/clean/variables/form_schemas/         — per-form schemas
#   output/{STUDY}/datasets/                             — raw extraction (original/ + cleaned/)
#   output/{STUDY}/chunks/                               — deterministic chunk JSONL
#   output/{STUDY}/index/                                — search indexes
#   output/{STUDY}/keyvault/                             — encrypted PHI mappings
#   output/session_tmp/                                  — ephemeral session data (shared)
#   output/vector_db/                                    — shared vector DB backend

SESSION_TMP_DIR = os.path.join(OUTPUT_DIR, "session_tmp")
"""Ephemeral session data. Must be wipeable."""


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

# ── Study-scoped output paths (all under output/{STUDY_NAME}/) ──

STUDY_OUTPUT_DIR = os.path.join(OUTPUT_DIR, STUDY_NAME)
"""output/{STUDY_NAME}/ — root for all study-specific processed artifacts."""

STUDY_CLEAN_DIR = os.path.join(STUDY_OUTPUT_DIR, "clean")
"""output/{STUDY_NAME}/clean/ — de-identified artifacts root."""

STUDY_CLEAN_JSONL_DIR = os.path.join(STUDY_CLEAN_DIR, "jsonl")
"""output/{STUDY_NAME}/clean/jsonl/ — sanitized JSONL for the active study."""

STUDY_CLEAN_DATASETS_DIR = os.path.join(STUDY_CLEAN_JSONL_DIR, "datasets", "cleaned")
"""output/{STUDY_NAME}/clean/jsonl/datasets/cleaned/ — permanent home for sanitized dataset JSONL.

**Phase 6 only.**  Phase 5 extraction writes to an OS-managed temporary
directory; Phase 6 sanitization promotes clean outputs here.  This path must
NOT be written to during Phase 5.
"""

STUDY_CLEAN_AUDIT_DIR = os.path.join(STUDY_CLEAN_DIR, "audit")
"""output/{STUDY_NAME}/clean/audit/ — PHI audit reports for the active study."""

STUDY_CLEAN_VARIABLES_DIR = os.path.join(STUDY_CLEAN_DIR, "variables")
"""output/{STUDY_NAME}/clean/variables/ — variable registry for the active study."""

STUDY_FORM_SCHEMAS_DIR = os.path.join(STUDY_CLEAN_VARIABLES_DIR, "form_schemas")
"""output/{STUDY_NAME}/clean/variables/form_schemas/ — per-form variable schemas."""

STUDY_INDEX_DIR = os.path.join(STUDY_OUTPUT_DIR, "index")
"""output/{STUDY_NAME}/index/ — index artifacts for the active study."""

STUDY_CHUNKS_DIR = os.path.join(STUDY_OUTPUT_DIR, "chunks")
"""output/{STUDY_NAME}/chunks/ — chunked JSONL for the active study."""

STUDY_KEYVAULT_DIR = os.path.join(STUDY_OUTPUT_DIR, "keyvault")
"""output/{STUDY_NAME}/keyvault/ — encrypted mapping for the active study."""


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

DICTIONARY_JSON_OUTPUT_DIR = os.path.join(STUDY_CLEAN_JSONL_DIR, "data_dictionary_mappings")
"""Output directory for processed data dictionary files (study-scoped)."""

DATASET_EXTRACTIONS_DIR = os.path.join(STUDY_OUTPUT_DIR, "datasets")
"""Output directory for dataset JSONL extraction (original/ and cleaned/ inside)."""

PDF_EXTRACTIONS_DIR = os.path.join(STUDY_CLEAN_JSONL_DIR, "pdf_extractions")
"""Output directory for PDF-to-JSONL extraction results (flat, one per PDF).

Canonical path: ``output/{STUDY}/clean/jsonl/pdf_extractions/``
"""

TRIO_BUNDLE_DIR = os.path.join(STUDY_CLEAN_JSONL_DIR, "trio_bundle")
"""Output directory for the initial Trio bundle skeleton (Phase 4).

Canonical path: ``output/{STUDY}/clean/jsonl/trio_bundle/``
Contains ``manifest.jsonl`` — the pre-dataset semantic/context bundle
assembled from dictionary and PDF extraction legs only.
"""


# ============================================================================
# VECTOR DATABASE CONFIGURATION
# ============================================================================

VECTOR_DB_DIR = os.path.join(OUTPUT_DIR, "vector_db")
"""Base directory for vector database storage."""

# ============================================================================
# Embedding & FAISS Configuration (Phase 10)
# ============================================================================

EMBEDDING_MODEL = os.environ.get(
    "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
)
"""Sentence-transformers model for chunk embeddings (384-dim, local, no API key)."""

EMBEDDING_BATCH_SIZE = int(os.environ.get("EMBEDDING_BATCH_SIZE", "64"))
"""Batch size for embedding generation."""

# Chunking parameters (based on Pinecone best practices for document chunking)
CHUNK_SIZE = 1024
"""Target chunk size in tokens (optimal for clinical data based on analysis)."""

CHUNK_OVERLAP = 150
"""Overlap between chunks in tokens (preserves context across boundaries)."""

CHUNK_STRATEGY = "document_structure"
"""Chunking strategy: 'document_structure' for structure-based chunking."""

BATCH_SIZE = 32
"""Batch size for chunking operations."""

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
# Purpose: Local LLM inference via llama-cpp-python (user-provided model)

MODELS_DIR = os.path.join(BASE_DIR, "models")
"""Directory containing GGUF model files."""

# GGUF Model Path — auto-detect from models/ directory.
# This is a **local dev convenience default**, NOT the universal project default.
# When using the LlamaCpp provider, the user must explicitly configure a valid
# model path via the Setup Wizard, config.yaml, or the GGUF_MODEL_PATH env var.
GGUF_MODEL_PATH = os.environ.get("GGUF_MODEL_PATH", "")
"""Path to a GGUF model file for local LlamaCpp inference.

Set via:
  - ``GGUF_MODEL_PATH`` environment variable
  - Setup Wizard → LlamaCpp provider → Model Path
  - ``config/config.yaml`` → ``llm.llamacpp.model_path``

If empty, the LlamaCpp provider will fail-fast at initialization.
"""

# Auto-detect: if env var was empty, try to find a .gguf in models/
if not GGUF_MODEL_PATH:
    _models_dir = os.path.join(BASE_DIR, "models")
    if os.path.isdir(_models_dir):
        _gguf_candidates = sorted(f for f in os.listdir(_models_dir) if f.endswith(".gguf"))
        if _gguf_candidates:
            GGUF_MODEL_PATH = os.path.join(_models_dir, _gguf_candidates[0])

# Alternative model paths (fallbacks) — kept for backward compatibility
GGUF_MODEL_ALTERNATIVES = [
    os.path.join(MODELS_DIR, name)
    for name in [
        "Meta-Llama-3-8B-Instruct.Q4_K_M.gguf",
        "llama-3-8b-instruct.Q4_K_M.gguf",
        "mistral-7b-instruct.Q4_K_M.gguf",
        "qwen2-0_5b-instruct-q4_k_m.gguf",
    ]
    if os.path.isfile(os.path.join(MODELS_DIR, name))
]
"""List of discovered GGUF model paths available in models/."""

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
Set explicitly if needed for resource-constrained environments.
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
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "")
"""
Active LLM provider.  Empty string means "not yet configured"

Set via:
  - ``LLM_PROVIDER`` environment variable
  - Setup Wizard provider selector
  - ``config/config.yaml`` → ``llm.provider``

Supported providers:
  - 'openai': OpenAI API (GPT-4, GPT-3.5-turbo) — requires OPENAI_API_KEY
  - 'anthropic': Anthropic API (Claude 3) — requires ANTHROPIC_API_KEY
  - 'google': Google AI (Gemini) — requires GOOGLE_API_KEY
  - 'ollama': Local Ollama server — no API key required
  - 'llamacpp': Local GGUF model via llama-cpp-python — no API key required

If empty at runtime, the adapter factory will raise an explicit error
rather than silently falling back to any single provider.
"""

# Canonical list of user-facing provider choices (order matters for UI)
SUPPORTED_LLM_PROVIDERS: list[str] = [
    "openai",
    "anthropic",
    "google",
    "ollama",
    "llamacpp",
]
"""All provider identifiers that the Setup Wizard and runtime support."""

# Human-readable labels for the UI
LLM_PROVIDER_LABELS: dict[str, str] = {
    "openai": "OpenAI (GPT-4, GPT-3.5)",
    "anthropic": "Anthropic (Claude 3.5 Sonnet)",
    "google": "Google (Gemini 1.5)",
    "ollama": "Ollama (Local Server)",
    "llamacpp": "LlamaCpp (Local GGUF)",
}
"""Display names for each supported provider."""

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
# SECURITY / PHI CONFIGURATION
# ============================================================================

PHI_JURISDICTION = os.environ.get("PHI_JURISDICTION", "IN").upper()
"""ISO 3166-1 alpha-2 jurisdiction code for PHI pattern selection.

Supported values: 'IN' (India / DPDPA 2023), 'US' (United States / HIPAA).
Override via ``PHI_JURISDICTION`` environment variable or ``config.yaml``
``security.phi.jurisdiction``.
"""

PHI_PRESIDIO_ENABLED = os.environ.get("PHI_PRESIDIO_ENABLED", "true").lower() == "true"
"""Whether to use Presidio NER as a supporting PHI detection layer."""

PHI_PRESIDIO_THRESHOLD = float(os.environ.get("PHI_PRESIDIO_THRESHOLD", "0.6"))
"""Minimum Presidio confidence score to accept a finding (0.0–1.0)."""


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
        - `output/{STUDY_NAME}/clean/jsonl/`: Base JSONL output directory
        - `output/{STUDY_NAME}/clean/jsonl/data_dictionary_mappings/`: Parsed JSON dictionaries
        - `output/{STUDY_NAME}/clean/jsonl/pdf_extractions/`: PDF-to-JSONL extraction output
        - `output/{STUDY_NAME}/clean/jsonl/trio_bundle/`: Trio bundle manifest

    Later-phase directories (datasets, audit, variables, chunks, index, keyvault,
    session_tmp, vector_db) are created on-demand by their respective pipeline
    steps, not eagerly by this function.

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
    # Core directories needed by all phases
    directories = [
        OUTPUT_DIR,
        LOGS_DIR,
        TMP_DIR,
        # Study-scoped processed output (always needed)
        STUDY_CLEAN_JSONL_DIR,
        DICTIONARY_JSON_OUTPUT_DIR,
        PDF_EXTRACTIONS_DIR,
        TRIO_BUNDLE_DIR,
        # NOTE: STUDY_CLEAN_DATASETS_DIR is NOT created here — Phase 6 only.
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
