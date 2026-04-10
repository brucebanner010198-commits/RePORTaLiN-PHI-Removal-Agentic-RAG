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
   │   Config / Paths / Logging / Version / Telemetry                   │
   │                                                                    │
   │   data/raw/{STUDY_NAME}/                                           │
   │        │                                                           │
   │        ├── data_dictionary/ ──→ extraction.load_dictionary         │
   │        ├── datasets/        ──→ extraction.dataset_pipeline         │
   │        └── annotated_pdfs/  ──→ extraction.extract_pdf_data        │
   │                                   │                                │
   │                                   ▼                                │
   │                        security.phi_sanitizer                      │
   │                                   │                                │
   │                                   ▼                                │
   │                    intake.trio_bundle (consolidate)                 │
   │                                   │                                │
   │                                   ▼                                │
   │                      vector_db.clean_chunker                       │
   │                      vector_db.indexer (FAISS + BM25)              │
   │                                   │                                │
   │                                   ▼                                │
   │                       rag.retriever (hybrid)                       │
   │                                   │                                │
   │                                   ▼                                │
   │               rag.agent_graph (LangGraph 5-node)                   │
   │    understand → retrieve → evaluate → answer → self_check          │
   │                                   │                                │
   │                                   ▼                                │
   │                       rag.cli (interactive REPL)                   │
   │                                                                    │
   │   output/{STUDY_NAME}/                                             │
   │      trio_bundle/  vector_db/  telemetry/  audit/  keyvault/       │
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

**Location:** ``scripts/extraction/dataset_pipeline.py``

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
* **Phase 5** — Date drop, age capping (90+), DOB/mortality masking
* **Phase 6** — Regex + optional Presidio sweep for remaining free-text
* **Keyvault** for encrypted mapping storage
* **Audit output** for counts, hashes, and run metadata

**Primary responsibilities:**

* consume sensitive extracted dataset JSONL
* apply jurisdiction-aware PHI rules
* write clean dataset outputs into the study clean zone
* write encrypted mappings to ``output/{STUDY_NAME}/keyvault/``
* write audit reports to ``output/{STUDY_NAME}/clean/audit/``

Supporting Services
-------------------

Vector Database Layer
~~~~~~~~~~~~~~~~~~~~~

**Primary location:** ``scripts/vector_db/``

**Purpose:** Convert trio bundle JSONL into retrieval-ready chunks and hybrid
indices (FAISS dense + BM25 sparse).

**Key modules:**

* ``clean_chunker.py``: trio bundle → LangChain Document objects with contextual prefixes
* ``indexer.py``: build, persist, and load FAISS + BM25 indices with atomic directory swap

**Architecture:**

.. code-block:: text

   trio_bundle JSONL + JSON + dictionary
        │
        ▼
   clean_chunker (RecursiveCharacterTextSplitter)
        │
        ▼
   LangChain Documents with contextual prefixes
        │
        ▼
   indexer (HuggingFaceEmbeddings → FAISS + BM25)
        │
        ▼
   output/{STUDY_NAME}/vector_db/

RAG Agent Layer
~~~~~~~~~~~~~~~

**Primary location:** ``scripts/rag/``

**Purpose:** 5-node LangGraph agent for grounded question answering with
hallucination detection and tiered privacy disclosure.

**Key modules:**

* ``agent_graph.py``: LangGraph state graph (understand → retrieve → evaluate → answer → self_check)
* ``agent_prompts.py``: system and node prompt templates
* ``agent_state.py``: TypedDict state definitions
* ``agent_tools.py``: zone-guarded tool registry
* ``retriever.py``: hybrid FAISS (MMR) + BM25 ensemble retriever
* ``disclosure.py``: 3-tier privacy disclosure (availability, age-cap, PHI methodology)
* ``cli.py``: interactive REPL with feedback commands

**LLM provider:** configured via ``config.LLM_PROVIDER`` and ``config.LLM_MODEL``,
using ``langchain.chat_models.init_chat_model()`` for provider-agnostic initialization.
Supports OpenAI, Anthropic, Google Generative AI, and Ollama.

Telemetry
~~~~~~~~~

**Primary location:** ``scripts/utils/telemetry.py``

**Purpose:** PHI-masked event logging for agent observability. Implements
``BaseCallbackHandler`` for LangChain/LangGraph integration. Events are
appended atomically in JSONL format.

Data Flow
---------

End-to-End Runtime Flow
~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   data/raw/{STUDY_NAME}/data_dictionary/ ──┐
                                            ├──→ load_dictionary ───────┐
   data/raw/{STUDY_NAME}/datasets/ ─────────┼──→ dataset_pipeline ───────┤
                                            │                           │
   data/raw/{STUDY_NAME}/annotated_pdfs/ ───┴──→ extract_pdf_data ──────┤
                                                                        │
                                                  dataset-only          │
                                                  sanitization          │
                                                                        ▼
                                       output/{STUDY_NAME}/trio_bundle/...
                                                                        │
                                         vector_db.clean_chunker        │
                                         vector_db.indexer (FAISS+BM25) │
                                                                        ▼
                                              rag.retriever (hybrid)
                                                        │
                                                        ▼
                                         rag.agent_graph (LangGraph)
                                  understand → retrieve → evaluate
                                          → answer → self_check
                                                        │
                                                        ▼
                                              rag.cli (REPL)

Security Boundaries
-------------------

Zone Enforcement
~~~~~~~~~~~~~~~~

**Primary location:** ``scripts/security/secure_env.py``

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

**Primary location:** ``scripts/security/vault.py``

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

* **FAISS** (faiss-cpu): dense-vector similarity search with MMR diversity
* **rank-bm25**: sparse keyword retrieval
* **sentence-transformers**: HuggingFace embedding models
* **LangChain**: orchestration framework (core, community, provider packages)
* **LangGraph**: stateful agent graph with 5 nodes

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
   ├── trio_bundle/
   ├── vector_db/
   ├── telemetry/
   ├── audit/
   └── keyvault/

Resource Notes
~~~~~~~~~~~~~~

* CPU, memory, and disk requirements depend mostly on study size, PDF volume,
  chunk count, embedding model choice, and provider selection.
* Hosted-provider workflows require working provider credentials and network access.
* Local ``ollama`` workflows require a running Ollama server and suitable host resources.

Out-of-Scope / Deferred Areas
-----------------------------

These are not part of the active local architecture contract described here:

* upload-driven multi-study workflows
* HPC / Slurm deployment surfaces
* distributed processing claims
* historical phase-based roadmap promises
