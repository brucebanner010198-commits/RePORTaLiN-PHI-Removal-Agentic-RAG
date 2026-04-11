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

Chunking, Indexing, and Retrieval
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - Clean chunker (contextual prefix)
     - ``scripts/vector_db/clean_chunker.py``
   * - FAISS + BM25 index builder
     - ``scripts/vector_db/indexer.py``
   * - Hybrid retriever (ensemble)
     - ``scripts/rag/retriever.py``

Agentic RAG
~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - 5-node LangGraph agent
     - ``scripts/rag/agent_graph.py``
   * - Agent prompts & schemas
     - ``scripts/rag/agent_prompts.py``
   * - Agent state (TypedDict)
     - ``scripts/rag/agent_state.py``
   * - Agent tools (study reference, PHI coverage)
     - ``scripts/rag/agent_tools.py``
   * - Interactive REPL CLI
     - ``scripts/rag/cli.py``
   * - Tiered disclosure (availability/integrity/confidentiality)
     - ``scripts/rag/disclosure.py``
   * - Self-improvement telemetry
     - ``scripts/utils/telemetry.py``

LLM Provider Integration
~~~~~~~~~~~~~~~~~~~~~~~~~~

LLM providers are configured via LangChain's ``init_chat_model()`` and
the ``LLM_PROVIDER`` / ``LLM_MODEL`` settings in ``config.py``.
No bespoke adapter modules are required.

Supported providers: OpenAI, Anthropic, Google, Ollama, vLLM.

Planned (Not Yet Implemented)
-----------------------------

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

- **13 smoke tests** passing (``make test``)
- Full test suite expansion planned for next hardening phase
