Configuration
=============

RePORTaLiN configuration is managed through ``config.py`` (centralized path
and environment config), ``config/config.yaml`` (runtime LLM settings), and
environment variables.

.. contents:: On this page
   :local:
   :depth: 2

Configuration Files
-------------------

config.py
~~~~~~~~~

The centralized configuration module. All paths, constants, and environment
variable access are defined here. Modules import from ``config`` — never
read env vars directly.

config/config.yaml
~~~~~~~~~~~~~~~~~~

Runtime LLM and embedding settings. The LLM provider defaults to ``null`` and
must be set explicitly (no silent fallback).

.. code-block:: yaml

   llm:
     provider: null  # openai | anthropic | google | ollama

Environment Variables
~~~~~~~~~~~~~~~~~~~~~

Environment variables override config.py defaults:

.. code-block:: bash

   export LLM_PROVIDER=openai
   export OPENAI_API_KEY=sk-...
   export STUDY_NAME=Indo-VAP
   export PHI_JURISDICTION=IN

Path Configuration
------------------

All paths are derived from ``BASE_DIR`` in ``config.py``:

.. list-table::
   :header-rows: 1

   * - Variable
     - Default
     - Description
   * - ``DATA_DIR``
     - ``data/``
     - Root data directory
   * - ``RAW_DATA_DIR``
     - ``data/raw/``
     - Raw study data (PHI zone)
   * - ``OUTPUT_DIR``
     - ``output/``
     - Pipeline outputs
   * - ``TRIO_BUNDLE_DIR``
     - ``output/{STUDY}/trio_bundle/``
     - Clean evidence (clean zone)
   * - ``STUDY_KEYVAULT_DIR``
     - ``output/{STUDY}/keyvault/``
     - Encrypted mappings
   * - ``STUDY_INDEX_DIR``
     - ``output/{STUDY}/index/``
     - FAISS index
   * - ``STUDY_CHUNKS_DIR``
     - ``output/{STUDY}/chunks/``
     - Chunked evidence

LLM Configuration
-----------------

.. list-table::
   :header-rows: 1

   * - Variable
     - Default
     - Description
   * - ``LLM_PROVIDER``
     - (empty)
     - Required: openai, anthropic, google, ollama
   * - ``OPENAI_API_KEY``
     - (none)
     - OpenAI API key
   * - ``ANTHROPIC_API_KEY``
     - (none)
     - Anthropic API key
   * - ``GOOGLE_API_KEY``
     - (none)
     - Google API key
   * - ``OLLAMA_BASE_URL``
     - ``http://localhost:11434``
     - Ollama server URL

Embedding Configuration
-----------------------

.. list-table::
   :header-rows: 1

   * - Variable
     - Default
     - Description
   * - ``EMBEDDING_MODEL``
     - ``sentence-transformers/all-MiniLM-L6-v2``
     - Sentence transformer model
   * - ``EMBEDDING_BATCH_SIZE``
     - ``64``
     - Batch size for embedding
   * - ``CHUNK_SIZE``
     - ``1024``
     - Chunk size in characters
   * - ``CHUNK_OVERLAP``
     - ``150``
     - Overlap between chunks
   * - ``DEFAULT_SEARCH_LIMIT``
     - ``10``
     - Top-k retrieval limit

Security Configuration
----------------------

.. list-table::
   :header-rows: 1

   * - Variable
     - Default
     - Description
   * - ``PHI_JURISDICTION``
     - ``IN``
     - Jurisdiction code (IN or US)
   * - ``PHI_PRESIDIO_ENABLED``
     - ``True``
     - Enable Presidio NER scanning
   * - ``PHI_PRESIDIO_THRESHOLD``
     - ``0.6``
     - Presidio confidence threshold

See :doc:`../developer_guide/security_jurisdictions` for jurisdiction details.

Study Detection
---------------

``config.py`` auto-detects the study name by scanning ``data/raw/`` for
directories containing a ``datasets/`` subdirectory. Override with:

.. code-block:: bash

   export STUDY_NAME=Indo-VAP

Best Practices
--------------

1. **Never commit API keys** — use environment variables
2. **LLM provider must be explicit** — no default provider
3. **Use** ``config.py`` **for all path references** — never hardcode paths
4. **Security updates:** ``uv lock --upgrade && uv sync --all-groups``
