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
The foundational modules (``config.py``, ``main.py``, ``Makefile``, ``dedup.py``, ``logging_system.py``) and typing bounds have been hardened for strict boundaries.
* ``LLM_PROVIDER`` config structured.
* CLI ``--chat`` and ``--web`` Makefile targets added.
* Migration to ``pathlib`` strict enforcement.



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

Agentic RAG
~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - ReAct agent (create_react_agent + 9 tools)
     - ``scripts/rag/agent_graph.py``
   * - Agent prompts (system prompt with disclosure rules)
     - ``scripts/rag/agent_prompts.py``
   * - Agent state (TypedDict)
     - ``scripts/rag/agent_state.py``
   * - Agent tools (9 structured-data tools)
     - ``scripts/rag/agent_tools.py``
   * - Per-session LRU tool cache
     - ``scripts/rag/tool_cache.py``
   * - Interactive REPL CLI
     - ``scripts/rag/cli.py``
   * - Streamlit web UI
     - ``scripts/rag/web_ui.py``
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

*No major planned features at this time. All core components are implemented.*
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
