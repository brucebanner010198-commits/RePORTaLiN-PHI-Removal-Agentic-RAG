Project Status
==============

Current implementation status of RePORTaLiN components.

.. note::

   This is a living document. Update it when components are added, verified,
   or deprecated.

.. contents:: On this page
   :local:
   :depth: 2

Implemented and Verified
------------------------

Phase 3 Agentic RAG PREP
------------------------
The foundational modules (`config.py`, `main.py`, `Makefile`, `dedup.py`, `logging_system.py`) and typing bounds have been hardened for strict boundaries.
* ``VECTOR_DB_DIR``, ``LLM_PROVIDER`` configs structured.
* CLI ``--build-index`` and Makefile targets added.
* Migration to `pathlib` strict enforcement.



Extraction, Sanitization, and Registry
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - Data dictionary loader
     - ``scripts/extraction/load_dictionary.py``
   * - Dataset extractor
     - ``scripts/extraction/dataset_pipeline.py``
   * - PDF extractor
     - ``scripts/extraction/extract_pdf_data.py``
   * - PHI sanitizer
     - ``scripts/security/phi_sanitizer.py``
   * - Query-time PHI gate
     - ``scripts/security/phi_gate.py``
   * - Zone guard
     - ``scripts/security/secure_env.py``
   * - Keyvault (AES-GCM)
     - ``scripts/security/vault.py``

Chunking, Embeddings, and Retrieval
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. note::

   The modules listed below are **planned for a future phase** and are not
   yet implemented.

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - Clean chunker
     - ``scripts/vector_db/clean_chunker.py`` *(planned)*
   * - PDF chunking
     - ``scripts/vector_db/pdf_chunking.py`` *(planned)*
   * - Embedder (sentence-transformers)
     - ``scripts/vector_db/embedder.py`` *(planned)*
   * - FAISS index builder
     - ``scripts/vector_db/embedder.py`` *(planned)*
   * - Evidence retriever
     - ``scripts/rag/evidence_retriever.py`` *(planned)*

Query Pipeline and API
~~~~~~~~~~~~~~~~~~~~~~

.. note::

   The modules listed below are **planned for a future phase** and are not
   yet implemented.

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - Query pipeline (9-step)
     - ``scripts/api/query_pipeline.py`` *(planned)*
   * - FastAPI endpoints
     - ``scripts/api/app.py`` *(planned)*
   * - Prompt pack
     - ``scripts/llm/prompt_pack.py`` *(planned)*

LLM Adapters
~~~~~~~~~~~~~

.. note::

   The LLM adapter modules listed below are **planned for a future phase**
   and are not yet implemented.

.. list-table::
   :header-rows: 1

   * - Provider
     - Location
   * - OpenAI
     - ``scripts/llm/openai_adapter.py`` *(planned)*
   * - Anthropic
     - ``scripts/llm/anthropic_adapter.py`` *(planned)*
   * - Google
     - ``scripts/llm/google_adapter.py`` *(planned)*
   * - Ollama
     - ``scripts/llm/ollama_adapter.py`` *(planned)*
   * - Adapter factory
     - ``scripts/llm/adapter_factory.py`` *(planned)*

Streamlit UI
~~~~~~~~~~~~

.. note::

   The Streamlit UI and ``app/`` directory are **planned for a future phase**
   and are not yet implemented.

.. list-table::
   :header-rows: 1

   * - Page
     - Location
   * - Login
     - ``app/pages/login.py`` *(planned)*
   * - Chat (API-backed)
     - ``app/pages/chat_page.py`` *(planned)*
   * - Variables browser
     - ``app/pages/variables_page.py`` *(planned)*
   * - Settings
     - ``app/pages/settings.py`` *(planned)*

Test Counts
-----------

- **680+ tests** passing (``make test``)
- Security-focused tests cover zone guards, PHI gate, keyvault, auth
- All LLM adapter tests use mocks
