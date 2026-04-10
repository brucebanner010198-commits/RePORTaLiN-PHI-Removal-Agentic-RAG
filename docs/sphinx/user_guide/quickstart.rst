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

.. note::

   Steps 5–7 below are **planned for a future phase** and are not yet
   implemented in the pipeline.

5. Variable registry build *(planned)*
6. Chunking for retrieval *(planned)*
7. FAISS index build *(planned)*

One-Command Quickstart
~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   make quickstart  # sync → pipeline

Step-by-Step Execution
----------------------

Run individual steps when needed:

.. code-block:: bash

   make dictionary         # Load data dictionary
   make extract-pdfs       # PDF extraction to JSONL
   make extract-datasets   # Dataset extraction to secure temp
   make sanitize           # PHI de-identification
   make registry           # Variable registry build (planned)
   make chunk              # Chunking for retrieval (planned)
   make build-index        # Build FAISS vector index (planned)

Serving
-------

.. note::

   The serve commands below are **planned for a future phase** and are not
   yet implemented. See the Phase 3 section of the Operations guide.

.. code-block:: bash

   make local   # FastAPI :8000 + Streamlit :8501  (planned)
   make serve   # FastAPI only → http://localhost:8000  (planned)
   make app     # Streamlit only → http://localhost:8501  (planned)

Querying via API
~~~~~~~~~~~~~~~~

.. note::

   The ``scripts.api`` package is **planned for a future phase** and is not
   yet implemented. The example below shows the intended interface.

.. code-block:: python

   from scripts.api.query_pipeline import execute_query  # planned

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

   # Chunk existing clean JSONL only (planned — not yet implemented)
   # make build-index

   # Run tests
   make test

   # Launch local stack — planned, not yet implemented
   # make local

   # Run any target with DEBUG logging
   VERBOSE=1 make pipeline

   # Shortcut: full quickstart with DEBUG logging
   make debug

Next Steps
----------

* Explore :doc:`configuration` for detailed configuration options
* Read :doc:`data_pipeline` for in-depth pipeline documentation
* See :doc:`../developer_guide/api_reference` for API details
