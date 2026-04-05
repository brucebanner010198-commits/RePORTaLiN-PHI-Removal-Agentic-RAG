Dataset Extraction
==================

Extracts tabular clinical data from Excel and CSV files into JSONL format
within a secure temporary workspace.

.. contents:: On this page
   :local:
   :depth: 2

Overview
--------

Dataset extraction reads study data files from
``data/raw/{STUDY_NAME}/datasets/`` and writes JSONL records to an
OS-managed temporary directory. This temp workspace is **security-sensitive** —
it contains raw PHI and must not persist after the pipeline completes.

Data Flow
---------

.. code-block:: text

   data/raw/{STUDY}/datasets/*.xlsx
                 │
                 ▼
   dataset_pipeline.py  →  OS tempdir (raw JSONL, sensitive)
                                    │
                                    ▼
                        phi_sanitizer.py  →  output/{STUDY}/trio_bundle/datasets/

Source
------

- **Path:** ``data/raw/{STUDY_NAME}/datasets/``
- **Formats:** ``.xlsx``, ``.xls``, ``.csv``
- Auto-discovered — no manual file list needed

Output
------

- **Location:** OS-managed ``tempfile.TemporaryDirectory`` (not project dir)
- **Format:** One JSONL file per source file/sheet
- **Deterministic:** ``sort_keys=True, ensure_ascii=False``
- **Provenance:** Every record includes ``__source_file__``, ``__sheet__``,
  ``__row_index__`` metadata

JSONL Record Schema
-------------------

Each line is a JSON object:

.. code-block:: json

   {
     "FIELD_A": "value",
     "FIELD_B": 42,
     "__source_file__": "enrollment.xlsx",
     "__sheet__": "Sheet1",
     "__row_index__": 0
   }

Sensitivity Enforcement
-----------------------

- Raw extractions go to OS temp dir, **never** to ``output/`` or project tree
- **Strict prohibition:** extraction code must never write raw data to
  ``output/``, ``data/``, or any persistent location
- Temp dir is cleaned up automatically when the pipeline step completes
- ``secure_env.assert_output_not_in_data()`` prevents accidental writes

CLI Usage
---------

.. code-block:: bash

   # Via Makefile (recommended)
   make extract-datasets

   # Via Python
   uv run python -c "from scripts.extraction.dataset_pipeline import extract_datasets_to_session_tmp; extract_datasets_to_session_tmp()"

Downstream Handoff
------------------

The temporary JSONL files are consumed by ``phi_sanitizer.py`` (pipeline
phase 3), which reads from the temp dir, applies de-identification, and
writes clean output to ``output/{STUDY}/trio_bundle/datasets/``.

Key Files
---------

- ``scripts/extraction/dataset_pipeline.py`` — main extraction logic
- ``scripts/extraction/io/`` — atomic write helpers, file discovery
- ``config.py`` — ``DATASETS_DIR``, ``DATASET_EXTRACTIONS_DIR``,
  ``SECURE_TEMP_PREFIX``
