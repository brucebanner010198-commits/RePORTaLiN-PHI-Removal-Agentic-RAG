Operations
==========

Operational runbook for running, rebuilding, and verifying the RePORTaLiN
pipeline.

.. contents:: On this page
   :local:
   :depth: 2

Prerequisites
-------------

.. list-table::
   :header-rows: 1

   * - Requirement
     - Check
   * - Python 3.13+
     - ``python --version``
   * - uv package manager
     - ``uv --version``
   * - Dependencies synced
     - ``uv sync --all-groups``
   * - LLM provider configured
     - ``echo $LLM_PROVIDER`` (or set in ``config/config.yaml``)
   * - Study data in place
     - ``data/raw/{STUDY}/`` with ``datasets/``, ``annotated_pdfs/``,
       ``data_dictionary/``

Pipeline Run
------------

Full Pipeline (Recommended)
~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   make pipeline

Runs all steps in order: dictionary → PDF extraction → dataset extraction →
sanitization → registry → chunking → index build.

Individual Steps
~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - Command
     - What it does
   * - ``make dictionary``
     - Load data dictionary
   * - ``make extract-pdfs``
     - PDF extraction to JSONL
   * - ``make extract-datasets``
     - Dataset extraction to secure temp
   * - ``make sanitize``
     - PHI de-identification
   * - ``make registry``
     - Variable registry build
   * - ``make chunk``
     - Chunking for retrieval
   * - ``make build-index``
     - Build FAISS vector index

Serve
~~~~~

.. code-block:: bash

   make local       # FastAPI :8000 + Streamlit :8501
   make serve       # FastAPI only → http://localhost:8000
   make app         # Streamlit only → http://localhost:8501

Quickstart
~~~~~~~~~~

.. code-block:: bash

   make quickstart  # sync → pipeline → local

Artifact Rebuild
----------------

When schemas or chunking strategy change:

.. code-block:: bash

   # Full rebuild
   make nuke && make quickstart

   # Re-chunk only (after chunking strategy change)
   make build-index

After every ``make build-index``, inspect ``output/{STUDY}/index/version_manifest.json``
for artifact provenance.

Cleanup
-------

.. code-block:: bash

   make clean       # Caches, sessions, stale logs (safe)
   make nuke        # Full reset: venv, output, indexes (confirmation required)

**Retention rules:**

- ``tests/fixtures/`` — never touched by cleanup
- ``output/{STUDY}/keyvault/`` — never touched by cleanup (encrypted mappings)
- ``data/raw/`` — manual cleanup only (source of truth)

Security Verification
---------------------

PHI Verification Protocol
~~~~~~~~~~~~~~~~~~~~~~~~~

After ``make pipeline`` produces clean JSONL:

1. Manually inspect ``output/{STUDY}/trio_bundle/`` for PHI leakage
2. Check audit report: ``cat output/{STUDY}/audit/phi_report.json``
3. Spot-check dataset records:
   ``head -20 output/{STUDY}/trio_bundle/datasets/*.jsonl``
4. If PHI found: fix ``phi_sanitizer.py``, re-run ``make pipeline``
5. Repeat until satisfied — user approval is final and authoritative

Zone Enforcement
~~~~~~~~~~~~~~~~

Verify zone guards are active:

.. code-block:: bash

   uv run pytest tests/security/test_zone_guard.py -v

PHI Gate
~~~~~~~~

Verify query-time blocking:

.. code-block:: bash

   uv run pytest tests/security/ -v

Quality Checks
--------------

.. code-block:: bash

   make test        # pytest (680+ tests)
   make lint        # ruff
   make typecheck   # mypy
   make ci          # All quality checks
   uv run pip-audit # Dependency security audit

Debug and Troubleshooting
-------------------------

.. code-block:: bash

   make debug       # Pipeline + serve with DEBUG logging

Common issues:

- **No LLM configured:** Set ``LLM_PROVIDER`` env var or ``config/config.yaml``
- **Missing study data:** Ensure ``data/raw/{STUDY}/`` has the required
  subdirectories
- **Dependency issues:** ``uv lock --upgrade && uv sync --all-groups``
- **Stale artifacts:** ``make nuke && make quickstart``

Known Limitations
-----------------

- Single-study mode only — one study directory under ``data/raw/``
- LLM provider must be explicitly configured (no default)


Agentic RAG & UI (Phase 3)
--------------------------

.. code-block:: bash

    make index   # Build the FAISS vector database from the Trio Bundle using main.py --build-index
    make api     # Start the FastAPI backend on 0.0.0.0:8000
    make chat    # Start the Streamlit Research Assistant UI on :8501

