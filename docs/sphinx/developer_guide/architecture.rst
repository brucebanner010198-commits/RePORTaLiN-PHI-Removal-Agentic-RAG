Architecture
============

This document describes the technical architecture of the RePORTaLiN data pipeline.

System Overview
---------------

RePORTaLiN is a **single-study, privacy-first, local-first RAG system**. It
processes one fixed study under ``data/raw/{STUDY_NAME}/`` and is built as a
modular pipeline with clear separation of concerns. The user provides the LLM;
the system provides study-specific extraction, sanitization, chunking, retrieval,
and grounded citations.

.. code-block:: text

   ┌─────────────────────────────────────────────────────────────┐
   │                     RePORTaLiN System                       │
   ├─────────────────────────────────────────────────────────────┤
   │                                                             │
   │  ┌─────────────┐  ┌─────────────┐  ┌──────────────┐       │
   │  │   Config    │  │   Logging   │  │   Utilities  │       │
   │  │   System    │  │   System    │  │   (Utils)    │       │
   │  └─────────────┘  └─────────────┘  └──────────────┘       │
   │                                                             │
   │  ┌──────────────────────────────────────────────────────┐  │
   │  │              Core Pipeline Modules                   │  │
   │  ├──────────────────────────────────────────────────────┤  │
   │  │  ┌──────────────┐  ┌──────────────┐  ┌───────────┐  │  │
   │  │  │   Dictionary │→ │    Extract   │→ │  Deidentify│ │  │
   │  │  │    Loader    │  │     Data     │  │            │  │  │
   │  │  └──────────────┘  └──────────────┘  └───────────┘  │  │
   │  └──────────────────────────────────────────────────────┘  │
   │                                                             │
   │  ┌──────────────────────────────────────────────────────┐  │
   │  │             Supporting Services                      │  │
   │  ├──────────────────────────────────────────────────────┤  │
   │  │  ┌──────────────┐  ┌──────────────┐  ┌───────────┐  │  │
   │  │  │  Vector DB   │  │     LLM      │  │   Cache   │  │  │
   │  │  │   Service    │  │   Adapters   │  │  Service  │  │  │
   │  │  └──────────────┘  └──────────────┘  └───────────┘  │  │
   │  └──────────────────────────────────────────────────────┘  │
   │                                                             │
   └─────────────────────────────────────────────────────────────┘

Core Components
---------------

Configuration System (config.py)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Centralized configuration management using dataclasses and environment variables.

**Responsibilities:**

* Load configuration from `config.py` and `.env`
* Provide type-safe access to settings
* Validate configuration on startup
* Support environment-specific overrides

**Key Classes:**

* ``Config``: Main configuration dataclass

Logging System
~~~~~~~~~~~~~~

Comprehensive logging with file rotation and structured output.

**Location:** ``scripts/utils/logging_system.py``

**Features:**

* Automatic log rotation
* Configurable log levels
* Structured logging with timestamps
* Error tracking and reporting

**Key Functions:**

* ``get_logger(name)``: Get a configured logger
* ``setup_logging()``: Initialize logging system

Pipeline Modules
----------------

Dictionary Loader (Phase 2)
~~~~~~~~~~~~~~~~~~~~~~~~~~

**Location:** ``scripts/load_dictionary.py``

**Purpose:** Discover, parse, and normalize study data dictionary/mapping files
into structured JSONL artifacts for downstream schema and registry generation.

**Supported Formats:** ``.xlsx``, ``.xls``, ``.csv``

**Key Functions:**

* ``load_study_dictionary(dictionary_dir, json_output_dir)``: Primary API —
  discovers all supported dictionary files and processes each one.
* ``discover_dictionary_files(dictionary_dir)``: Scans the study's
  ``data_dictionary/`` directory for supported files; raises on missing/empty.
* ``process_excel_file(excel_path, output_dir)``: Parses an Excel workbook,
  detects multi-table boundaries within sheets, and writes per-table JSONL.
* ``process_csv_file(csv_path, output_dir)``: Parses a single CSV file and
  writes a single JSONL output with provenance metadata.

**Source:** ``data/raw/{STUDY_NAME}/data_dictionary/``

**Output:** ``output/{STUDY_NAME}/clean/jsonl/data_dictionary_mappings/``

Each output record includes provenance metadata (``__sheet__``, ``__table__``,
``__source_file__``) for data lineage.

**Data Flow:**

1. Discover all supported dictionary files in the study directory
2. For each file, read sheets/tables (Excel) or rows (CSV)
3. Detect multi-table boundaries within Excel sheets
4. Normalise column names, inject provenance metadata
5. Write deterministic JSONL output per table
6. Fail clearly on missing directory or unsupported-only content

Data Extraction
~~~~~~~~~~~~~~~

**Location:** ``scripts/extract_data.py``

**Purpose:** Extract structured data from PDFs and Excel files

**Key Components:**

* **PDF Parser**: Extract text from PDFs
* **LLM Extractor**: Use LLM to identify and extract fields
* **Excel Reader**: Direct column mapping for Excel data
* **Validator**: Validate against data dictionary

**Data Flow:**

1. Read source files (PDF/Excel)
2. Chunk content for processing
3. Extract fields using LLM or direct mapping
4. Validate against dictionary
5. Merge data from multiple sources
6. Generate extraction report

**Extraction Strategies:**

* **Template-based**: For structured forms
* **LLM-based**: For variable layouts
* **Hybrid**: Combine both approaches

De-identification (PHI Sanitization)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

**Location:** ``scripts/security/phi_sanitizer.py``

**Purpose:** Remove or pseudonymize PHI from dataset JSONL

**Key Components:**

* **Layer 1 — Field-name-aware**: Authoritative for structured data
* **Layer 2 — Regex + Presidio**: Sweep for remaining free-text PHI
* **Keyvault**: Encrypted mapping storage (AES-256-GCM)
* **Audit**: Generate PHI audit trail

**Data Flow:**

1. Identify PHI fields from field names (Layer 1)
2. Sweep free text for remaining PHI patterns (Layer 2)
3. Pseudonymize or sanitize as required
4. Store encrypted mappings in keyvault
5. Generate audit report
6. Output clean dataset JSONL

Supporting Services
-------------------

Vector Database Service
~~~~~~~~~~~~~~~~~~~~~~~~

**Location:** ``scripts/vector_db/``

**Purpose:** Document chunking for retrieval

.. note::
   FAISS ``IndexFlatIP`` and sentence-transformers were re-added in v0.13
   (Phase 10). The embedder lives in ``scripts/vector_db/embedder.py``.

**Key Modules:**

* ``clean_chunker.py``: Clean JSONL chunking for indexing
* ``pdf_chunking.py``: PDF text chunking with structure awareness
* ``jsonl_chunking_nl.py``: NL text extraction and chunking (used by pdf_chunking)

**Architecture:**

.. code-block:: text

   ┌─────────────┐
   │  Clean JSONL │
   └──────┬──────┘
          │
          ▼
   ┌─────────────┐
   │   Chunker   │
   └──────┬──────┘
          │
          ▼
   ┌─────────────┐
   │   Chunks    │
   │  (output)   │
   └─────────────┘

LLM Adapters
~~~~~~~~~~~~

**Location:** ``scripts/llm/``

**Purpose:** Abstract LLM provider interactions

**Key Modules:**

* ``base_adapter.py``: Base adapter interface
* Provider-specific adapters (future)

**Design Pattern:** Strategy pattern for swappable LLM providers

**Key Features:**

* Unified interface for multiple providers
* Streaming support
* JSON mode for structured output
* Error handling and retries
* Token counting and cost tracking

Cache Service
~~~~~~~~~~~~~

(Removed — not part of Phase 1–8 pipeline.)

Utilities
---------

Logging System
~~~~~~~~~~~~~~

**Location:** ``scripts/utils/logging_system.py``

**Purpose:** Centralized logging with dual output, color-coded severity, configurable verbosity

* ``migrate_to_version(data, target_version)``: Version migration
* ``validate_schema(data, schema)``: Schema validation

Data Flow
---------

End-to-End Data Flow
~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   Input Files                 Processing Stages              Output
   ───────────                 ─────────────────              ──────

   Data Dict ──┐
               ├──→ Dictionary Loader ──→ Dict Object ──┐
   Config ─────┘                                         │
                                                         │
   PDFs ───────┐                                         │
               ├──→ Data Extraction ──→ Raw Data ───────┤
   Excel ──────┘         ▲                               │
                         │                               │
                         │                               │
                    Vector DB                            │
                    (Context)                            │
                                                         │
                                                         ▼
   De-ID Rules ─────→ De-identification ──→ Clean Data ──→ Output Files

Error Handling Strategy
~~~~~~~~~~~~~~~~~~~~~~~~

**Levels:**

1. **Validation**: Catch errors early during validation
2. **Graceful Degradation**: Continue processing on non-critical errors
3. **Recovery**: Save partial results before exit
4. **Logging**: Comprehensive error logging for debugging

**Example:**

.. code-block:: python

   try:
       data = extract_from_pdf(pdf_path)
   except ExtractionError as e:
       logger.error(f"Failed to extract from {pdf_path}: {e}")
       # Save partial results
       save_partial_results(partial_data)
       # Continue with next file
       continue

Design Principles
-----------------

Modularity
~~~~~~~~~~

Each component has a single, well-defined responsibility. Components communicate through clear interfaces.

Extensibility
~~~~~~~~~~~~~

New features can be added without modifying existing code:

* Plugin architecture for LLM providers
* Configurable de-identification rules
* Custom validators

Testability
~~~~~~~~~~~

All components are unit-testable:

* Dependency injection for external services
* Mock-friendly interfaces
* Isolated test fixtures

Performance
~~~~~~~~~~~

Optimized for large-scale processing:

* Batch processing
* Parallel execution
* Result caching
* Efficient data structures

Technology Stack
----------------

Core Libraries
~~~~~~~~~~~~~~

* **Python 3.11+**: Programming language
* **pandas**: Data manipulation
* **openpyxl**: Excel file handling
* **PyPDF2/pypdf**: PDF processing

LLM Integration
~~~~~~~~~~~~~~~

* **OpenAI API**: GPT models
* **Anthropic API**: Claude models (future)
* **Langchain**: LLM orchestration (future)

Document Chunking
~~~~~~~~~~~~~~~~~

* **NLTK/tiktoken**: Tokenization and text processing
* **langchain-text-splitters**: Document splitting

.. note::
   FAISS and sentence-transformers were re-added in v0.13 (Phase 10).

Development Tools
~~~~~~~~~~~~~~~~~

* **pytest**: Testing framework
* **ruff**: Linting and formatting
* **mypy**: Type checking
* **sphinx**: Documentation generation

Deployment Considerations
--------------------------

Environment Setup
~~~~~~~~~~~~~~~~~

1. Python virtual environment
2. Environment variables in `.env`
3. Configuration in `config.py`
4. Data directories structure

Resource Requirements
~~~~~~~~~~~~~~~~~~~~~

* **CPU**: Multi-core for parallel processing
* **RAM**: 8GB minimum, 16GB recommended
* **Disk**: 2GB for app, varies for data
* **Network**: For LLM API calls

Scalability
~~~~~~~~~~~

* Vertical: Increase batch size and worker count
* Caching: Reduce redundant LLM calls
* Multi-study: Future work (Phase 14) — not part of current single-study architecture

Security
~~~~~~~~

* API keys in environment variables (not in code)
* Secure storage of de-identification mappings
* Encrypted data at rest (when required)
* Audit logging for compliance

Future Enhancements (Phase 14)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

These features are **out of current scope** and deferred to Phase 14:

* Upload flow and multi-study support
* HPC deployment (Singularity, SLURM, vLLM)
* Real-time processing dashboard
* Advanced validation rules engine
* Multi-language support
* Distributed processing for large-scale studies

See :doc:`contributing` for information on contributing to these features.
