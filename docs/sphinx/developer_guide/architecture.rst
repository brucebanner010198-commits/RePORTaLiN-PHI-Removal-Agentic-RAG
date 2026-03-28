Architecture
============

This document describes the active technical architecture of the RePORTaLiN
runtime.

System Overview
---------------

RePORTaLiN is a **single-study, privacy-first, local-first RAG system**. It
processes one fixed study under ``data/raw/{STUDY_NAME}/`` and is built as a
modular pipeline with clear separation of concerns. The user provides the LLM;
the system provides study-specific extraction, sanitization, chunking,
retrieval, and grounded citations.

.. code-block:: text

   ┌────────────────────────────────────────────────────────────────────┐
   │                         RePORTaLiN Runtime                        │
   ├────────────────────────────────────────────────────────────────────┤
   │                                                                    │
   │   Config / Paths / Logging / Version                               │
   │                                                                    │
   │   data/raw/{STUDY_NAME}/                                           │
   │        │                                                           │
   │        ├── data_dictionary/ ──→ extraction.load_dictionary         │
   │        ├── datasets/        ──→ extraction.extract_dataset         │
   │        └── annotated_pdfs/  ──→ extraction.extract_pdf_data        │
   │                                   │                                │
   │                                   ▼                                │
   │                        security.phi_sanitizer                      │
   │                                   │                                │
   │                                   ▼                                │
   │                    variables.registry_builder                      │
   │                    (produces JSONL + rich JSON)                    │
   │                                   │                                │
   │                                   ▼                                │
   │                      vector_db.clean_chunker                       │
   │                      vector_db.pdf_chunking                        │
   │                                   │                                │
   │                                   ▼                                │
   │                         vector_db.embedder                         │
   │                                   │                                │
   │                                   ▼                                │
   │                       rag.evidence_retriever                       │
   │                                   │                                │
   │                                   ▼                                │
   │                        api.query_pipeline                          │
   │                     ┌──────────────┴──────────────┐                │
   │                     ▼                             ▼                │
   │               FastAPI surface                Streamlit UI          │
   │                                                                    │
   │   output/{STUDY_NAME}/                                             │
   │      clean/   chunks/   index/   keyvault/                         │
   │                                                                    │
   └────────────────────────────────────────────────────────────────────┘

Core Components
---------------

Configuration System
~~~~~~~~~~~~~~~~~~~~

**Primary locations:** ``config.py``, ``config/config.yaml``, environment variables

**Responsibilities:**

* define canonical study, raw-zone, clean-zone, chunk, index, and keyvault paths
* provide runtime defaults for providers, PHI jurisdiction, and logging
* support environment-variable overrides for secrets and deployment-local settings
* keep path construction centralized so the pipeline, API, and app use the same runtime contract

Logging System
~~~~~~~~~~~~~~

**Location:** ``scripts/utils/logging_system.py``

**Responsibilities:**

* initialize repository logging
* keep operational logs structured and timestamped
* support security-oriented PHI audit logging
* avoid logging raw sensitive values in normal runtime flows

Pipeline Modules
----------------

Dictionary Loader
~~~~~~~~~~~~~~~~~

**Location:** ``scripts/extraction/load_dictionary.py``

**Purpose:** Discover, parse, and normalize study data dictionary or mapping files
into JSONL artifacts for downstream schema and registry generation.

**Supported formats:** ``.xlsx``, ``.xls``, ``.csv``

**Primary responsibilities:**

* discover supported dictionary files in ``data/raw/{STUDY_NAME}/data_dictionary/``
* parse workbook sheets or CSV content
* detect table boundaries where possible
* inject provenance metadata
* write deterministic JSONL outputs into the clean study tree

**Output location:** ``output/{STUDY_NAME}/trio_bundle/data_dictionary_mappings/``

Dataset Extraction
~~~~~~~~~~~~~~~~~~

**Location:** ``scripts/extraction/extract_dataset.py``

**Purpose:** Extract structured row data from tabular study source files into a
sensitive temporary JSONL workspace for downstream sanitization.

**Supported formats:** ``.xlsx``, ``.xls``, ``.csv``

**Primary responsibilities:**

* discover supported dataset files in ``data/raw/{STUDY_NAME}/datasets/``
* read rows and preserve source provenance
* emit ``original/`` and duplicate-column-cleaned ``cleaned/`` JSONL views
* mark the workspace as sensitive with explicit provenance and marker files
* hand off extracted output to the PHI sanitizer

**Important boundary rule:** dataset extraction output is still sensitive and is
not part of the permanent clean retrieval/indexing surface.

PDF Extraction
~~~~~~~~~~~~~~

**Location:** ``scripts/extraction/extract_pdf_data.py``

**Purpose:** Extract structured content from annotated study PDFs into JSONL with
provenance suitable for schema generation, chunking, retrieval, and citation.

**Primary responsibilities:**

* read PDFs from ``data/raw/{STUDY_NAME}/annotated_pdfs/``
* extract page text and metadata
* detect form codes, form titles, and section headers where possible
* extract tables or form-field-like structures when available
* write flat JSONL outputs to ``output/{STUDY_NAME}/trio_bundle/pdf_extractions/``

**Backend intent:**

* ``pdfplumber`` is the preferred detailed extraction backend
* ``pypdf`` remains the lightweight fallback path for text and metadata

PHI Sanitization
~~~~~~~~~~~~~~~~

**Location:** ``scripts/security/phi_sanitizer.py``

**Purpose:** Remove or pseudonymize PHI from dataset-derived JSONL before any
retrieval, indexing, or LLM-facing use.

**Architecture:**

* **Phase 1–2** — File exclusion and column drops for high-risk data
* **Phase 3** — Sequential tokenization (subject IDs → ``SUBJ-0001``)
* **Phase 4** — Field-name-aware pseudonymization for structured fields
* **Phase 5** — Date jittering, age capping, DOB/mortality masking
* **Phase 6** — Regex + optional Presidio sweep for remaining free-text
* **Keyvault** for encrypted mapping storage
* **Audit output** for counts, hashes, and run metadata

**Primary responsibilities:**

* consume sensitive extracted dataset JSONL
* apply jurisdiction-aware PHI rules
* write clean dataset outputs into the study clean zone
* write encrypted mappings to ``output/{STUDY_NAME}/keyvault/``
* write audit reports to ``output/{STUDY_NAME}/clean/audit/``

Variable and Schema Layer
-------------------------

Registry Builder
~~~~~~~~~~~~~~~~

**Location:** ``scripts/variables/registry_builder.py``

**Purpose:** Build a deterministic variable registry from dictionary, dataset,
and PDF-derived evidence.

**Responsibilities:**

* merge evidence across sources
* mark presence across dictionary/dataset/PDF surfaces
* support downstream variable validation and warning generation

Variable Matcher
~~~~~~~~~~~~~~~~

**Location:** ``scripts/variables/variable_matcher.py``

**Purpose:** Match user-requested variables against the registry and return
validated variable usage information.

Form Schema Builder
~~~~~~~~~~~~~~~~~~~

**Location:** ``scripts/variables/form_schema_builder.py``

**Purpose:** Legacy per-form schema builder. Its output is now fully subsumed
by the unified ``variables.json`` produced by the registry builder. Retained
for backward compatibility with any callers referencing form-level schemas.

Supporting Services
-------------------

Vector Database Layer
~~~~~~~~~~~~~~~~~~~~~

**Primary location:** ``scripts/vector_db/``

**Purpose:** Convert clean JSONL into retrieval-ready chunks, embeddings, and
FAISS indexes.

**Key modules:**

* ``clean_chunker.py``: chunk clean JSONL for indexing
* ``pdf_chunking.py``: chunk PDF-derived text with structure-aware behavior
* ``embedder.py``: build embeddings and FAISS indexes

**Architecture:**

.. code-block:: text

   clean JSONL
        │
        ▼
   chunkers
        │
        ▼
   chunk JSONL
        │
        ▼
   embedder / FAISS index build
        │
        ▼
   output/{STUDY_NAME}/index/

**Purpose of FAISS:** FAISS is a library for efficient similarity search over
dense vectors and supports exact and approximate index structures for vector
retrieval. citeturn259945search2

RAG Retrieval Layer
~~~~~~~~~~~~~~~~~~~

**Location:** ``scripts/rag/evidence_retriever.py``

**Purpose:** Retrieve relevant clean evidence chunks from the FAISS-backed index
for use in grounded question answering.

**Responsibilities:**

* search embedded chunk space
* return chunk text plus provenance
* support answer citation and evidence display

LLM Layer
~~~~~~~~~

**Primary location:** ``scripts/llm/``

**Purpose:** Abstract LLM provider interactions behind a unified adapter surface.

**Key modules:**

* ``base_adapter.py``: adapter interface and shared behavior
* ``prompt_pack.py``: system and user prompt assembly
* provider-specific adapter implementations: runtime-provider surface

**Design intent:** strategy-style provider swapping without rewriting the query pipeline.

Application Surfaces
--------------------

FastAPI Surface
~~~~~~~~~~~~~~~

**Primary location:** ``scripts/api/``

**Key modules:**

* ``app.py``: FastAPI application surface
* ``query_pipeline.py``: query orchestration

**Responsibilities:**

* accept study-scoped questions
* run question-time PHI gating
* retrieve clean evidence
* run evidence-time PHI gating
* invoke the selected LLM adapter
* validate returned variables and suggestions
* return grounded answer payloads

Streamlit Surface
~~~~~~~~~~~~~~~~~

**Primary location:** ``app/``

**Key modules:**

* ``app/main.py``: entrypoint and page routing
* ``app/pages/chat_page.py``: API-backed chat surface
* ``app/pages/variables_page.py``: API-backed variable search/detail surface
* ``app/pages/settings.py``: session-scoped provider settings
* ``app/pages/login.py``: login page
* ``app/components/auth.py``: centralized local auth/session logic
* ``app/components/session_state.py``: session-state management
* ``app/components/export.py``: session export helpers

**Important boundary rule:** Streamlit pages do not read raw study files directly;
they interact through the API or centralized session helpers.

Data Flow
---------

End-to-End Runtime Flow
~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   data/raw/{STUDY_NAME}/data_dictionary/ ──┐
                                            ├──→ load_dictionary ───────┐
   data/raw/{STUDY_NAME}/datasets/ ─────────┼──→ extract_dataset ───────┤
                                            │                           │
   data/raw/{STUDY_NAME}/annotated_pdfs/ ───┴──→ extract_pdf_data ──────┤
                                                                        │
                                                  dataset-only          │
                                                  sanitization          │
                                                                        ▼
                                       output/{STUDY_NAME}/trio_bundle/...
                                                                        │
                                       registry / schema / chunking / index
                                                                        │
                                                                        ▼
                                                 FAISS-backed retrieval layer
                                                                        │
                                                                        ▼
                                                      query_pipeline / LLM
                                                                        │
                                       ┌────────────────────────────────┴───────┐
                                       ▼                                        ▼
                                  FastAPI response                         Streamlit UI

Security Boundaries
-------------------

Zone Enforcement
~~~~~~~~~~~~~~~~

**Primary location:** ``scripts/security/zone_guard.py``

The zone guard enforces the runtime boundary model:

* raw study data is not allowed into retrieval/indexing paths
* keyvault artifacts are not allowed into the LLM runtime path
* processed output must remain inside the output-zone contract
* clean-zone requirements are enforced where needed

PHI Gate
~~~~~~~~

**Primary location:** ``scripts/security/phi_gate.py``

The query pipeline applies PHI checks to:

1. the user question, and
2. the retrieved evidence,

before any LLM call is made.

Keyvault
~~~~~~~~

**Primary location:** ``scripts/security/keyvault.py``

Sensitive mappings are encrypted in the keyvault. The canonical keyvault path
uses AES-GCM authenticated encryption for mapping storage.

Design Principles
-----------------

Modularity
~~~~~~~~~~

Each component has a narrow, explicit responsibility and a clear runtime role.

Determinism where possible
~~~~~~~~~~~~~~~~~~~~~~~~~~

Variable validation, warnings, sanitization rules, and zone enforcement are code-driven
rather than delegated to the LLM.

Security-first boundaries
~~~~~~~~~~~~~~~~~~~~~~~~~

Raw study data, sensitive extracted dataset output, clean study artifacts, and
keyvault mappings are treated as distinct runtime zones.

Testability
~~~~~~~~~~~

Core modules are structured so extraction, sanitization, retrieval, query
orchestration, and UI-adjacent helpers can be tested independently.

Technology Stack
----------------

Core Libraries
~~~~~~~~~~~~~~

* **Python 3.11+**: runtime language
* **pandas**: tabular parsing and transformation
* **openpyxl**: Excel workbook handling
* **xlrd**: legacy ``.xls`` handling
* **pypdf**: lightweight PDF text/metadata path
* **pdfplumber**: detailed PDF text/table extraction

Retrieval / Indexing
~~~~~~~~~~~~~~~~~~~~

* **FAISS**: dense-vector similarity search and indexing citeturn259945search2
* embedding model/runtime: configured through the active vector DB layer

Documentation / Developer Tooling
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* **Sphinx**: documentation generation
* **pytest**: test execution
* **ruff**: linting and formatting
* **mypy**: static type checking

Deployment Considerations
-------------------------

Local Runtime Contract
~~~~~~~~~~~~~~~~~~~~~~

The active documented runtime is local-first and single-study only.

Expected source tree:

.. code-block:: text

   data/raw/{STUDY_NAME}/
   ├── datasets/
   ├── annotated_pdfs/
   └── data_dictionary/

Expected processed tree:

.. code-block:: text

   output/{STUDY_NAME}/
   ├── clean/
   ├── chunks/
   ├── index/
   └── keyvault/

Resource Notes
~~~~~~~~~~~~~~

* CPU, memory, and disk requirements depend mostly on study size, PDF volume,
  chunk count, embedding model choice, and provider selection.
* Hosted-provider workflows require working provider credentials and network access.
* Local ``llamacpp`` workflows require a valid GGUF model path and suitable host resources.

Out-of-Scope / Deferred Areas
-----------------------------

These are not part of the active local architecture contract described here:

* upload-driven multi-study workflows
* HPC / Slurm deployment surfaces
* distributed processing claims
* historical phase-based roadmap promises
