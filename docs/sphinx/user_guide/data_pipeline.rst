Data Pipeline
=============

RePORTaLiN processes clinical study data through a **6-phase pipeline**:

1. **Extract** — Dictionary, dataset, and PDF extraction
2. **Sanitize** — PHI de-identification with encrypted keyvault
3. **Chunk** — Text chunking for retrieval
4. **Index** — FAISS vector indexing
5. **Retrieve** — Evidence retrieval from vector store
6. **Answer** — LLM-grounded response generation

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
   output/{STUDY}/chunks/           Phase 3: Chunk
            |
            v
   output/{STUDY}/index/            Phase 4: Index (FAISS)
            |
            v
   API: POST /query                 Phase 5 + 6: Retrieve -> Answer

Running the Pipeline
--------------------

Full pipeline:

.. code-block:: bash

   make pipeline

Individual phases:

.. code-block:: bash

   make extract-dictionary
   make extract-datasets
   make extract-pdf
   make sanitize
   make chunk
   make index

Quick start (first 3 phases only):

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
  3. Apply field actions: ``drop``, ``pseudo``, ``tokenize``, ``jitter``,
     ``mask_year``, ``cap``, ``generalize``
  4. Date jitter: +/-15 days on event dates
  5. Age capping: ages > 89 become ``"90+"``
  6. Write encrypted keyvault (AES-256-GCM)

- **Command:** ``make sanitize``
- **Jurisdiction:** Controlled by ``PHI_JURISDICTION`` (``IN`` for DPDPA,
  ``US`` for HIPAA Safe Harbor)

See :doc:`../developer_guide/security` for the security architecture.

Phase 3: Chunk
---------------

Splits clean evidence into retrieval-sized chunks.

- **Input:** Clean trio_bundle data
- **Output:** ``output/{STUDY}/chunks/``
- **Config:** ``CHUNK_SIZE=1024``, ``CHUNK_OVERLAP=150``
- **Zone guard:** ``assert_not_raw()`` enforced — raw data hard-fails
- **Command:** ``make chunk``

Phase 4: Index
---------------

Builds a FAISS vector index from chunks using sentence-transformer embeddings.

- **Input:** Chunked evidence
- **Output:** ``output/{STUDY}/index/``
- **Config:** ``EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2``,
  ``EMBEDDING_BATCH_SIZE=64``
- **Zone guard:** ``assert_not_raw()`` + ``assert_output_zone()``
- **Command:** ``make index``

Phase 5 + 6: Retrieve and Answer
----------------------------------

These phases run at query time via the API, not as batch pipeline steps.

1. **PHI gate** — scan user question for PHI
2. **Retrieve** — FAISS similarity search (top-k = ``DEFAULT_SEARCH_LIMIT``)
3. **PHI gate** — scan retrieved evidence for PHI
4. **LLM answer** — grounded response with variable attribution
5. **Validate** — check answer for grounding

See :doc:`../developer_guide/api_reference` for API documentation.

Security Invariants
-------------------

These hold at every pipeline boundary:

1. Raw data never reaches the LLM
2. Only clean evidence sent to LLM
3. Keyvault never readable at runtime
4. Two PHI gates fire before every LLM call
5. Logs never contain raw PHI
6. Indexer/retriever hard-fail on raw data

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
