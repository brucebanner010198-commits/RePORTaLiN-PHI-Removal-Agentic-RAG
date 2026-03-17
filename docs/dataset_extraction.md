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
  clean outputs in `output/{STUDY}/clean/jsonl/datasets/cleaned/`, then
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
3. Write clean outputs to `output/{STUDY}/clean/jsonl/datasets/cleaned/`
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
| `scripts/extract_dataset.py`      | Phase 5 extraction module                   |
| `scripts/extract_data.py`         | Legacy extractor (reused helpers only)       |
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
