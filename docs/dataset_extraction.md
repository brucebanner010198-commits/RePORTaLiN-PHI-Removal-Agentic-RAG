# Phase 5: Dataset Extraction into a Secure Temporary Processing Workspace

> **Status:** Complete — ready for Phase 6 sanitization.
> **Date:** 2026-03-17

---

## Overview

Phase 5 extracts the validated study's raw tabular dataset files into
structured JSONL.  All extraction artifacts are written **exclusively** to
an OS-managed `tempfile.TemporaryDirectory` — **not** to any permanent
path under `output/`.

The extracted JSONL is **still sensitive** — it may contain PHI and must
not be treated as clean.  Phase 6 sanitization consumes these transient
artifacts before any data can be promoted to the clean Trio.

---

## Dataset source

Inputs come from:

```
data/raw/{STUDY_NAME}/datasets/
```

Only files with these extensions are processed:

| Format | Engine         |
|--------|----------------|
| `.xlsx` | openpyxl      |
| `.xls`  | xlrd          |
| `.csv`  | pandas CSV    |

Hidden files (`.*`), OS junk (`Thumbs.db`, `.DS_Store`, `__MACOSX`), and
Excel temp lock files (`~$*`) are silently ignored.

If the directory is missing or contains no supported files the extraction
**fails explicitly** — it does not silently continue.

---

## Output location

All extraction output lives inside a **true OS-managed temporary directory**
created via `tempfile.TemporaryDirectory(prefix="reportalin_phase5_")`.

```
/tmp/reportalin_phase5_XXXXXXXX/       # OS temp dir (auto-created)
├── _SENSITIVE.marker                   # machine-readable sensitivity flag
├── original/                           # unmodified row-level JSONL
│   ├── 1A_ICScreening.jsonl
│   └── ...
└── cleaned/                            # duplicate columns removed
    ├── 1A_ICScreening.jsonl
    └── ...
```

### Why an OS temp dir?

Raw extracted data is **not clean**.  Writing it into the study-scoped
`output/{STUDY}/datasets/` or any `clean/` subtree would violate the
security contract that only de-identified artifacts belong there.

The OS temp dir is:
- outside the permanent study-owned artifact tree
- automatically garbage-collected when `.cleanup()` is called or the process exits
- not a long-lived storage location

### Caller-supplied output_dir

Tests and advanced callers may pass an explicit `output_dir` parameter.
In that case the caller owns the directory lifetime and no auto-created
`TemporaryDirectory` is used.

---

## JSONL record structure

Each line in a JSONL file is a single JSON object with:

| Field           | Description                                      |
|-----------------|--------------------------------------------------|
| *(columns)*     | Original field/value pairs from the source row   |
| `source_file`   | Originating filename (e.g. `1A_ICScreening.xlsx`)|
| `_provenance`   | Dict with traceability metadata (see below)      |

### `_provenance` fields

Provenance is kept intentionally minimal — only the fields needed for
Phase 6 sanitization and later traceability:

| Key              | Type   | Description                                |
|------------------|--------|--------------------------------------------|
| `source_file`    | str    | Same as top-level `source_file`            |
| `sheet_name`     | str    | Excel sheet name or `"sheet1"` for CSV     |
| `row_index`      | int    | Zero-based row number in the source sheet  |
| `study_name`     | str    | Active study identifier                    |
| `extraction_utc` | str    | ISO-8601 extraction timestamp              |
| `sensitive`      | bool   | Always `true` — output is not clean        |

---

## Sensitivity enforcement

1. **`_SENSITIVE.marker`** — A sentinel file is written into the extraction
   root directory.  Its presence is machine-verifiable via
   `verify_sensitivity_marker()`.

2. **Per-record flag** — Every `_provenance` block includes
   `"sensitive": true`.

3. **Result dict** — The orchestrator returns `{"sensitive": true, ...}` so
   callers can programmatically verify the classification.

---

## Cleanup behavior

The temporary workspace is designed to be short-lived:

- **Success path:** Phase 6 sanitization reads from the temp dir, produces
  clean outputs in `output/{STUDY}/trio_bundle/datasets/`, then
  the temp dir is cleaned up via `_tmpdir.cleanup()`.
- **Pipeline exit:** `main.py` calls `_tmpdir.cleanup()` at the end of the
  pipeline run, whether or not Phase 6 ran.
- **Failure / abort:** If the process crashes, the OS reclaims the temp dir
  during normal temp-file garbage collection.
- **Standalone CLI:** When run via `python -m scripts.extract_dataset`, the
  temp dir is held alive until the user presses Ctrl-C, then cleaned up.

No sensitive extraction artifacts are left behind unnecessarily.

---

## How this feeds into Phase 6

Phase 6 (PHI sanitization) will:

1. Read from the OS temp dir's `cleaned/` subdirectory
2. Apply two-layer sanitization (field-name-aware + regex/Presidio)
3. Write clean outputs to `output/{STUDY}/trio_bundle/datasets/`
4. On success, the temp dir is cleaned up

Until Phase 6 succeeds, no dataset content appears in the clean Trio.

---

## CLI usage

```bash
# Extract datasets only (Phase 5)
python main.py --skip-dictionary --skip-extraction --extract-datasets

# Or as part of the full pipeline
python main.py --pipeline
```

Standalone:
```bash
python -m scripts.extract_dataset
```

---

## Key files

| File                              | Role                                        |
|-----------------------------------|---------------------------------------------|
| `scripts/extraction/extract_dataset.py` | Canonical extraction module (Phase 5)       |
| `config.py`                       | `DATASETS_DIR`, `STUDY_NAME` constants       |
| `main.py`                         | `--extract-datasets` CLI flag               |
| `tests/test_dataset_extraction.py`| Phase 5 test suite                          |
| `docs/dataset_extraction.md`      | This document                               |

---

## Strict prohibitions (Phase 5)

- ❌ Do NOT write extracted JSONL to `output/{STUDY}/clean/...`
- ❌ Do NOT write extracted JSONL to `output/{STUDY}/datasets/...`
- ❌ Do NOT write extracted JSONL to `output/session_tmp/...`
- ❌ Do NOT backfill dataset content into the Trio bundle
- ❌ Do NOT begin sanitization, registry, chunking, or HPC work

# Dataset Extraction

> Active runtime reference for sensitive dataset extraction as of 2026-03-20.
>
> This document describes the current RePORTaLiN dataset-extraction flow,
> temporary-workspace contract, JSONL record shape, sensitivity markers, and
> cleanup behavior. It replaces older phase-based wording.

---

## Overview

RePORTaLiN extracts the active study's tabular source files from:

```text
data/raw/{STUDY_NAME}/datasets/
```

into structured JSONL for downstream PHI sanitization.

This extraction output is **still sensitive**. It may contain PHI and must not
be treated as clean, indexed, retrieved, or sent into any LLM-facing path.
The sanitizer owns promotion into permanent clean study outputs.

---

## Input contract

### Source directory

```text
data/raw/{STUDY_NAME}/datasets/
```

### Supported formats

| Format | Reader |
|---|---|
| `.xlsx` | `openpyxl` |
| `.xls` | `xlrd` |
| `.csv` | `pandas.read_csv` |

### Discovery rules

- Only files directly under `data/raw/{STUDY_NAME}/datasets/` are considered.
- Hidden files are ignored.
- OS junk such as `.DS_Store`, `Thumbs.db`, `desktop.ini`, and `__MACOSX` is ignored.
- Excel lock files beginning with `~$` are ignored.
- If the dataset directory is missing, extraction fails explicitly.
- If no supported files are found, extraction fails explicitly.

---

## Output contract

### Default runtime destination

By default, extraction output is written into an OS-managed temporary directory
created with `tempfile.TemporaryDirectory(...)`.

Illustrative layout:

```text
/tmp/reportalin_phase5_xxxxxxxx/
├── _SENSITIVE.marker
├── original/
│   ├── file_a.jsonl
│   └── ...
└── cleaned/
    ├── file_a.jsonl
    └── ...
```

### Directory meanings

| Path | Meaning |
|---|---|
| `_SENSITIVE.marker` | Sentinel proving the workspace contains sensitive extraction output |
| `original/` | Row-level JSONL from the source file without duplicate-column cleanup |
| `cleaned/` | Row-level JSONL after duplicate-column cleanup only |

### Important boundary rule

The extracted JSONL is **not** written into the permanent clean study tree by
this step.

Prohibited destinations for raw extracted dataset JSONL:

- `output/{STUDY_NAME}/clean/...`
- `output/{STUDY_NAME}/datasets/...`
- `output/session_tmp/...`
- any retrieval, indexing, or LLM-facing artifact path

### Caller-supplied output directory

Tests and advanced callers may pass an explicit `output_dir`. In that case,
the caller owns directory lifetime and cleanup.

---

## Why a temporary workspace exists

Dataset extraction happens before sanitization. The temporary workspace exists
so the sanitizer can consume the extracted records without violating the rule
that only de-identified artifacts belong in the permanent clean output tree.

This workspace is therefore:

- sensitive,
- short-lived,
- outside the permanent clean study tree, and
- owned either by `tempfile.TemporaryDirectory(...)` or by an explicit caller.

---

## JSONL record structure

Each line in the output is one JSON object.

### Standard row record

| Field | Description |
|---|---|
| source columns | Original field/value pairs from the row |
| `source_file` | Originating filename |
| `_provenance` | Minimal traceability metadata |

### `_provenance` fields

| Key | Type | Description |
|---|---|---|
| `source_file` | `str` | Same originating filename as the top-level field |
| `sheet_name` | `str` | Excel sheet name or `"sheet1"` for CSV |
| `row_index` | `int` | Zero-based row number in the source sheet |
| `study_name` | `str` | Active study identifier |
| `extraction_utc` | `str` | ISO-8601 UTC extraction timestamp |
| `sensitive` | `bool` | Always `true` |

### Empty-sheet metadata record

If a sheet has column headers but no data rows, the extractor writes one
metadata-only record instead of silently dropping the file.

Additional metadata fields:

| Field | Description |
|---|---|
| `_metadata.type` | `"column_structure"` |
| `_metadata.columns` | Column names from the source sheet |
| `_metadata.note` | Human-readable note that the file has headers but no data rows |

---

## Duplicate-column cleanup

The `cleaned/` view removes duplicate columns only when the duplicate column:

- matches a numeric-suffix duplicate pattern such as `SUBJID2` or `NAME_3`, and
- is either entirely null, or
- is 100% identical to the base column.

If a duplicate-suffixed column differs in any row, it is retained.

Important:

- duplicate-column cleanup does **not** mean PHI sanitization,
- the `cleaned/` view is still sensitive output.

---

## Sensitivity enforcement

Three layers of sensitivity signaling are preserved.

### 1. Workspace sentinel

A `_SENSITIVE.marker` file is always written at the extraction root.

### 2. Per-record provenance flag

Every `_provenance` object includes:

```json
{"sensitive": true}
```

### 3. Result summary flag

The extraction orchestrator returns a summary dictionary that includes:

```python
{"sensitive": True, ...}
```

---

## Cleanup behavior

### Success path

The sanitization step reads from the temporary extraction workspace, writes
clean outputs into the study clean zone, and then the temporary directory is
cleaned up.

### Explicit cleanup

When the extractor created a `TemporaryDirectory`, its handle is returned so the
caller can invoke cleanup explicitly after downstream use.

### Standalone CLI behavior

When run directly, the temporary workspace is kept alive until the user exits,
then cleaned up.

### Failure behavior

If extraction setup fails before processing begins, any auto-created temporary
workspace is cleaned up before returning the error result.

---

## Downstream handoff to sanitization

The next step reads from the extraction workspace and is responsible for:

1. consuming the dataset JSONL from the temporary workspace,
2. applying field-name-aware and regex/NER sanitization logic,
3. writing de-identified outputs to the permanent clean study tree, and
4. allowing the temporary sensitive extraction workspace to be cleaned up.

Until sanitization succeeds, dataset content must not appear in the clean trio,
retrieval artifacts, or index.

---

## Running dataset extraction

### Through the main entrypoint

```bash
python main.py --pipeline
python main.py --extract-datasets
```

### Standalone module execution

```bash
python -m scripts.extraction.extract_dataset
```

### Tests

```bash
pytest tests/test_dataset_extraction.py -v
pytest tests/test_extractor_regression.py::TestDatasetExtractor -v
```

---

## Key files

| File | Role |
|---|---|
| `scripts/extraction/extract_dataset.py` | Canonical dataset extraction module |
| `config.py` | Runtime dataset and study path defaults |
| `main.py` | Pipeline and extraction CLI entrypoints |
| `tests/test_dataset_extraction.py` | Dataset extraction test coverage |
| `docs/dataset_extraction.md` | This document |
