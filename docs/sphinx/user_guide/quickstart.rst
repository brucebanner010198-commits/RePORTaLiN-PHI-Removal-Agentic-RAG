Quick Start
===========

This guide will walk you through your first data extraction with RePORTaLiN.

Basic Usage
-----------

Running the Full Pipeline
~~~~~~~~~~~~~~~~~~~~~~~~~~

The simplest way to run the complete pipeline:

.. code-block:: bash

   python main.py

This executes all three stages:

1. Dictionary loading
2. Data extraction
3. De-identification

Pipeline Configuration
~~~~~~~~~~~~~~~~~~~~~~

Configure the pipeline by editing `config.py` or using environment variables:

.. code-block:: python

   from config import Config

   # View current configuration
   config = Config()
   print(f"Input path: {config.INPUT_PATH}")
   print(f"Output path: {config.OUTPUT_PATH}")

Step-by-Step Execution
----------------------

Load Data Dictionary
~~~~~~~~~~~~~~~~~~~~

Extract data dictionary definitions from Excel files:

.. code-block:: bash

   python scripts/load_dictionary.py

This will:

* Read Excel files from the configured dictionary path
* Parse field definitions, validation rules, and mappings
* Save structured dictionary data for downstream processing

Extract Data from PDFs
~~~~~~~~~~~~~~~~~~~~~~~

Extract data from annotated PDF case report forms:

.. code-block:: bash

   python main.py --extract-datasets

The extraction process:

* Reads PDF forms from the input directory
* Uses LLM to extract structured data
* Validates against the data dictionary
* Saves extracted data in the specified format

Sanitize Extracted Data (PHI Removal)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Remove PHI from dataset JSONL using the canonical two-layer sanitizer:

.. code-block:: bash

   python main.py --pipeline

PHI sanitization includes:

* Field-name-aware detection (Layer 1)
* Regex + Presidio sweep (Layer 2)
* Encrypted keyvault mapping storage
* Audit report generation

Working with Chunked Output
-----------------------------

Chunk Clean JSONL
~~~~~~~~~~~~~~~~~

The pipeline produces chunked JSONL from clean data:

.. code-block:: bash

   # Build the full pipeline (extract → sanitize → chunk)
   make pipeline STUDY=Indo-VAP

   # Or chunk existing clean JSONL only
   make build-index STUDY=Indo-VAP

.. note::

   FAISS and sentence-transformers were re-added in v0.13 (Phase 10).
   ``make build-index`` chunks the clean JSONL, embeds it with
   ``sentence-transformers``, and writes a FAISS ``IndexFlatIP`` to
   ``output/{STUDY}/index/``.

Use the API (Retrieval)
~~~~~~~~~~~~~~~~~~~~~~~

The evidence retriever in ``scripts/rag/evidence_retriever.py`` performs
FAISS-backed similarity search over the index built above.
Query the pipeline via the API:

.. code-block:: python

   from scripts.api.query_pipeline import run_query

   result = run_query("tuberculosis screening criteria")

Common Tasks
------------

Viewing Logs
~~~~~~~~~~~~

All pipeline operations are logged to `logs/` directory:

.. code-block:: bash

   # View recent log entries
   tail -f logs/reportalin_YYYYMMDD.log

Handling Errors
~~~~~~~~~~~~~~~

If the pipeline encounters errors:

1. Check the log files for detailed error messages
2. Verify your configuration in `config.py`
3. Ensure all required input files are present
4. Check that dependencies are correctly installed

Advanced Options
~~~~~~~~~~~~~~~~

Use the Makefile for common tasks:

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
