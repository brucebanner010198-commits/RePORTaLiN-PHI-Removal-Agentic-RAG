---
applyTo: '**'
---

# Cleanup and Consolidation Directive (Single-Study Focus)

This instruction enforces the removal of all code and documentation related to multi-study upload flows and redundant modules, and consolidates extraction logic into a single `scripts/extraction` package. The intent is to simplify the project to a single-study, local-first architecture.

## Remove obsolete files and folders

Delete the following items entirely from the repository:

- `app/pages/study_intake.py`
- `app/components/file_upload.py`
- `scripts/study_validator.py`
- `scripts/extract_data.py`
- `scripts/vector_db/jsonl_chunking_nl.py` (merge logic into `clean_chunker.py`)
- All tests targeting deleted modules (e.g. `tests/app/test_file_upload.py`, `tests/app/test_study_intake.py`).
- Upload‐specific CSS in `app/static/styles.css` (e.g. `.stFileUploader` styles).
- Any Makefile tasks or CLI flags referencing upload (`--ingest-pdfs`, `--ingest-records`, etc.).
- Obsolete HPC or vLLM entries from the active `config.yaml`; mark these only as future work.

## Consolidate extraction logic

Reorganize extraction modules into a unified `scripts/extraction/` package:

- Move `load_dictionary.py`, `extract_dataset.py`, and `extract_pdf_data.py` into `scripts/extraction/`.
- Export a single API per file; remove duplicated functions in other modules.
- Ensure all imports reflect the new package paths.

## Consolidate chunking logic

Use only one chunking mechanism:

- Keep `scripts/vector_db/clean_chunker.py` as the single entry point for chunking clean JSONL.
- Remove or archive `jsonl_chunking_nl.py` if it is no longer required. Update imports accordingly.

## Simplify the UI

Preserve only these pages under `app/pages`:

- `login.py`
- `chat_page.py` (ensure it uses `config.STUDY_NAME` as the default study identifier)
- `settings.py` (LLM provider selection)
- `variables_page.py`

Remove or archive any page associated with analyst dashboards or multi-study dashboards, unless they remain necessary in the single-study scope.

## Update `main.py` orchestration

Make `main.py` the orchestrator of the single-study pipeline:

1. Extract dictionary, PDF, and dataset in sequence.
2. Run PHI sanitization and produce clean JSONL.
3. Build the final clean Trio.
4. Generate variable registry and study schema.
5. Chunk the clean Trio.
6. Embed chunks and build a FAISS index.
7. Optionally launch the API and Streamlit UI.

## Update documentation

- Remove any references to upload or multi-study workflows in `README.md`, `operations.md`, and `local_run_guide.md`.
- Move mentions of HPC and multi-study operation to a clearly marked “Future Work” section.
- Update examples, paths, and instructions to reflect the single-study pipeline and the new module structure.

Ensure that the docs, code, and configuration consistently reflect this single-study, local-first pipeline. Validate by running the full test suite and adjust tests to match the new project structure.
