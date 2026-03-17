# Phase 4 — Initial Trio Bundle Skeleton

## What is the initial Trio bundle skeleton?

The initial Trio bundle skeleton is the study's **pre-dataset semantic/context
layer**. It assembles the two already-completed extraction legs — **data
dictionary** and **PDF** — into a single, deterministic, study-scoped JSONL
manifest. The dataset leg is intentionally excluded at this stage.

## What it contains

| Source leg   | Source location                                                     | Content                                      |
|-------------|----------------------------------------------------------------------|----------------------------------------------|
| `dictionary` | `output/{STUDY}/clean/jsonl/data_dictionary_mappings/**/*.jsonl`     | Parsed data dictionary records (per-table)   |
| `pdf`        | `output/{STUDY}/clean/jsonl/pdf_extractions/*.jsonl`                 | PDF-to-JSONL extraction chunks (per-form)    |

Each record in the manifest carries:

- **`source_leg`** — `"dictionary"` or `"pdf"`
- **`source_file`** — relative path within the leg directory
- **`record_index`** — zero-based index within the source file
- **`record_hash`** — deterministic SHA-256 (first 16 hex chars) of the record
- **`content`** — the original JSONL record, stored verbatim

The first line of the manifest is a **header** with aggregate metadata:

```json
{
  "study_name": "Indo-VAP",
  "dictionary_record_count": 1050,
  "pdf_record_count": 300,
  "dataset_included": false,
  "total_records": 1350
}
```

## What it does NOT contain

- Raw dataset content
- Extracted dataset JSONL
- Sanitized dataset JSONL
- Keyvault/encryption artifacts
- Placeholder dataset entries

The `dataset_included` field in the header is always `false` in Phase 4.

## Where it is stored

```
output/{STUDY_NAME}/clean/jsonl/trio_bundle/manifest.jsonl
```

This location fits naturally within the existing study-scoped `clean/jsonl/`
architecture alongside `data_dictionary_mappings/` and `pdf_extractions/`.

No duplicate bundle paths exist — there is no `output/trio/` or
`output/{STUDY}/trio/` directory.

## Determinism

Repeated runs with identical dictionary and PDF inputs produce **byte-identical**
manifest output:

- Files are discovered via `sorted(rglob("*.jsonl"))` — stable ordering
- Records within each file are numbered sequentially (0-based)
- Dictionary records appear first, then PDF records
- JSON serialization uses `sort_keys=True` — stable key ordering
- No random identifiers or timestamps in the artifact

## How to build it

### CLI

```bash
# Build bundle (includes dictionary loading + PDF extraction, skips dataset extraction)
python main.py --build-bundle

# As part of the full pipeline
python main.py --pipeline
```

When `--build-bundle` is used, the pipeline automatically:
- Enables dictionary loading (Step 0)
- Enables PDF extraction (Step 1b)
- **Skips** dataset extraction (Step 1) — no dataset files are produced
- Builds the initial Trio bundle (Step 2)

### Python API

```python
from scripts.intake.trio_bundle import build_initial_trio_bundle

manifest_path = build_initial_trio_bundle(
    study_name="Indo-VAP",
    dictionary_dir="output/Indo-VAP/clean/jsonl/data_dictionary_mappings",
    pdf_dir="output/Indo-VAP/clean/jsonl/pdf_extractions",
    output_dir="output/Indo-VAP/clean/jsonl/trio_bundle",
)
```

## Fail-fast behavior

The builder raises `TrioBundleError` immediately if:

- The dictionary output directory does not exist
- The PDF output directory does not exist
- Either directory exists but contains zero JSONL records

## How it feeds into later phases

| Phase | Relationship |
|-------|-------------|
| **Phase 5 — Dataset extraction** | Dataset JSONL will be produced independently; the bundle does not block this |
| **Phase 6 — PHI sanitization** | Sanitized dataset JSONL will eventually join the bundle to form the full Trio |
| **Phases 7+ — Registry, chunking, retrieval** | Downstream consumers can reference the bundle to understand the study's non-dataset context |

The initial bundle establishes what belongs to the study **before** the dataset
is introduced, reducing ambiguity in later phases.

## Configuration

The bundle output directory is configured in `config.py`:

```python
TRIO_BUNDLE_DIR = os.path.join(STUDY_CLEAN_JSONL_DIR, "trio_bundle")
```

This directory is created automatically by `config.ensure_directories()`.
