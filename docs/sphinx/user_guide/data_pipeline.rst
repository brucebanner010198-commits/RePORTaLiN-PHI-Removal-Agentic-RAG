Data Pipeline
=============

RePORTaLiN processes clinical study data through a **3-phase pipeline**:

1. **Extract** — Dictionary, dataset, and PDF extraction
2. **Sanitize** — PHI de-identification with encrypted keyvault
3. **Answer** — ReAct agent with 9 structured-data tools for grounded Q&A

.. contents:: On this page
   :local:
   :depth: 2

Pipeline Architecture
---------------------

.. code-block:: text

   data/raw/{STUDY}/
   +-- data_dictionary/     --+
   +-- datasets/            --+-- Phase 1: Extract
   +-- pdfs/                --+
            |
            v
   output/{STUDY}/trio_bundle/
   +-- data_dictionary_mappings/  --+
   +-- datasets/                  --+-- Phase 2: Sanitize
   +-- pdf_variables/             --+
            |
            v
   output/{STUDY}/keyvault/         (AES-256-GCM encrypted)
            |
            v
   Agent: --chat / --web             Phase 3: ReAct agent + 9 tools

Running the Pipeline
--------------------

Full pipeline:

.. code-block:: bash

   make pipeline

Individual phases:

.. code-block:: bash

   make dictionary
   make extract-datasets
   make pdf-extract
   make sanitize

Quick start (sync + full pipeline):

.. code-block:: bash

   make quickstart

Phase 1: Extract
-----------------

Dictionary Extraction
~~~~~~~~~~~~~~~~~~~~~

Discovers and parses all data dictionary and mapping files.

- **Input:** ``data/raw/{STUDY}/data_dictionary/`` (``.xlsx``, ``.xls``, ``.csv``)
- **Output:** ``output/{STUDY}/trio_bundle/data_dictionary_mappings/``
- **Process:** Auto-discover files, read every sheet, detect multi-table
  boundaries, inject provenance metadata (``__sheet__``, ``__table__``,
  ``__source_file__``), write one JSONL per table
- **Command:** ``make extract-dictionary``

Dataset Extraction
~~~~~~~~~~~~~~~~~~

Extracts structured data from Excel/CSV datasets into JSONL.

- **Input:** ``data/raw/{STUDY}/datasets/``
- **Output:** ``output/{STUDY}/trio_bundle/datasets/``
- **Process:** Temporary extraction to OS-managed ``$TMPDIR`` (auto-cleaned),
  then sanitization moves clean output to trio_bundle
- **Command:** ``make extract-datasets``

See :doc:`../developer_guide/data_extraction_datasets` for details.

PDF Extraction
~~~~~~~~~~~~~~

Extracts variable definitions from annotated CRF PDF forms using
``pypdf`` / ``pdfplumber`` (no LLM involved).

- **Input:** ``data/raw/{STUDY}/pdfs/``
- **Output:** ``output/{STUDY}/trio_bundle/pdf_variables/``
- **Process:** Text extraction, form-field parsing, variable identification,
  deduplication, clean-PDF-variable normalization
- **Command:** ``make extract-pdf``

See :doc:`../developer_guide/data_extraction_pdfs` for details.

Phase 2: Sanitize
------------------

PHI de-identification is **mandatory** and runs automatically.

- **Input:** Raw extracted data from Phase 1
- **Output:** Clean data in ``output/{STUDY}/trio_bundle/``, encrypted
  mappings in ``output/{STUDY}/keyvault/``
- **Process:**

  1. Field-name-aware detection (authoritative for structured data)
  2. Regex + Presidio NER sweep (for free-text PHI)
  3. Apply field actions: ``drop``, ``pseudo``, ``tokenize``, ``cap``,
     ``generalize``
  4. Date drop: clinical date columns are removed entirely
  5. Age capping: ages > 89 become ``"90+"``
  6. Write encrypted keyvault (AES-256-GCM)

- **Command:** ``make sanitize``
- **Jurisdiction:** Controlled by ``PHI_JURISDICTION`` (``IN`` for DPDPA,
  ``US`` for HIPAA Safe Harbor)

See :doc:`../developer_guide/security` for the security architecture.

Phase 3: Agent (Query-Time)
----------------------------

At query time, the ReAct agent uses 9 structured-data tools to answer
questions directly from the trio bundle. No chunking, embedding, or
vector index is needed.

- **Tools:** search_variables, get_variable_details, list_forms, get_form_variables,
  query_dataset, get_dataset_stats, run_python_analysis, get_study_overview,
  get_phi_audit_summary
- **Code execution:** Sandboxed ``exec()`` with pandas, numpy, scipy, statsmodels,
  matplotlib
- **Interfaces:** CLI (``--chat``) and Streamlit web UI (``--web``)
- **PHI gate:** Scans user question before any LLM call

Security Invariants
-------------------

These hold at every pipeline boundary:

1. Raw data never reaches the LLM
2. Only clean evidence sent to LLM
3. Keyvault never readable at runtime
4. PHI gate fires before every LLM call
5. Logs never contain raw PHI
6. Agent tools enforce zone guards on all data access

Step Cache
----------

Each pipeline step is cached. Re-running a step with unchanged inputs
is a no-op. To force re-execution:

.. code-block:: bash

   make clean    # Remove all outputs
   make pipeline # Full re-run

Next Steps
----------

- :doc:`configuration` for environment and config settings
- :doc:`../developer_guide/security` for security architecture
- :doc:`../developer_guide/operations` for operational runbook
