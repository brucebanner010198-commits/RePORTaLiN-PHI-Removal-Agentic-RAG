Quick Start
===========

This guide walks you through your first RePORTaLiN pipeline run.

Prerequisites
-------------

1. **Install uv** (if not already):

   .. code-block:: bash

      curl -LsSf https://astral.sh/uv/install.sh | sh

2. **Install dependencies:**

   .. code-block:: bash

      uv sync --all-groups

3. **Place study data** in ``data/raw/{STUDY_NAME}/`` with subdirectories:
   ``datasets/``, ``annotated_pdfs/``, ``data_dictionary/``

4. **Set LLM provider** (required — no default):

   .. code-block:: bash

      export LLM_PROVIDER=ollama  # or openai, anthropic, google

Running the Full Pipeline
-------------------------

.. code-block:: bash

   make pipeline

This runs all steps in order:

1. Dictionary loading
2. PDF extraction
3. Dataset extraction (to secure temp dir)
4. PHI de-identification
5. Variable registry build
6. Chunking for retrieval
7. FAISS index build

One-Command Quickstart
~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   make quickstart  # sync → pipeline → serve

Step-by-Step Execution
----------------------

Run individual steps when needed:

.. code-block:: bash

   make dictionary         # Load data dictionary
   make extract-pdfs       # PDF extraction to JSONL
   make extract-datasets   # Dataset extraction to secure temp
   make sanitize           # PHI de-identification
   make registry           # Variable registry build
   make chunk              # Chunking for retrieval
   make build-index        # Build FAISS vector index

Serving
-------

.. code-block:: bash

   make local   # FastAPI :8000 + Streamlit :8501
   make serve   # FastAPI only → http://localhost:8000
   make app     # Streamlit only → http://localhost:8501

Querying via API
~~~~~~~~~~~~~~~~

.. code-block:: python

   from scripts.api.query_pipeline import execute_query

   result = execute_query("tuberculosis screening criteria")

Verification
------------

After the pipeline completes:

1. Check the audit report: ``cat output/{STUDY}/audit/phi_report.json``
2. Spot-check clean data: ``head -20 output/{STUDY}/trio_bundle/datasets/*.jsonl``
3. Run the test suite: ``make test``

Next Steps
----------

- :doc:`configuration` — customize pipeline settings
- :doc:`data_pipeline` — understand pipeline stages in detail
- :doc:`../developer_guide/operations` — operational runbook
- :doc:`../developer_guide/security` — security architecture

.. code-block:: bash

   # Full pipeline: extract → sanitize → registry → chunk
   make pipeline

   # Chunk existing clean JSONL only
   make build-index

   # Run tests
   make test

   # Launch local stack (FastAPI + Streamlit)
   make local

   # Run any target with DEBUG logging
   VERBOSE=1 make pipeline

   # Shortcut: full quickstart with DEBUG logging
   make debug

Next Steps
----------

* Explore :doc:`configuration` for detailed configuration options
* Read :doc:`data_pipeline` for in-depth pipeline documentation
* See :doc:`../developer_guide/api_reference` for API details
