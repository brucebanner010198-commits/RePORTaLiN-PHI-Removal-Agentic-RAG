# Phase 3 — PDF Extraction

> Annotated-PDF → structured JSONL with provenance

---

## Overview

Phase 3 extracts structured content from the selected study's annotated
clinical-research-form PDFs and writes one flat JSONL file per PDF to the
study-scoped output directory.

The extraction preserves:

| Provenance field    | Description                                     |
|---------------------|-------------------------------------------------|
| `source`            | Original PDF filename                           |
| `page_number`       | 1-indexed page within the PDF                   |
| `form_code`         | Auto-detected form identifier (e.g. `1A`, `12B`)|
| `form_title`        | Human-readable form name                        |
| `section_title`     | Detected section header (Roman, alpha, numeric) |
| `chunk_strategy`    | `document_structure` or `fixed`                 |
| `folder_path`       | Relative path from study base                   |
| `metadata.source_type` | Always `"pdf"`                               |

Additional metadata (tables, form fields, PDF properties) is included
where the extraction stack can produce it.

---

## Data flow

```
data/raw/{STUDY}/annotated_pdfs/*.pdf
        │
        ▼
  PDFChunker (pdfplumber preferred, pypdf fallback)
    ├── text extraction (page-by-page)
    ├── structure detection (form codes, section headers)
    ├── table extraction (pdfplumber)
    ├── AcroForm field extraction (pdfplumber)
    └── metadata enrichment (PDF properties)
        │
        ▼
  serialize_chunks_to_jsonl()
        │
        ▼
output/{STUDY}/trio_bundle/pdf_extractions/{stem}.jsonl
```

### Source (input)

```
data/raw/{STUDY_NAME}/annotated_pdfs/
```

Only `.pdf` files are processed.  Hidden files (`.foo.pdf`) and temp files
(`~bar.pdf`) are silently excluded.

### Destination (output)

```
output/{STUDY_NAME}/trio_bundle/pdf_extractions/
```

One JSONL file per PDF.  Filename = PDF stem + `.jsonl`.

No other output location is used.  The legacy path
`output/{STUDY}/pdf_extractions/` is **not** written to.

---

## JSONL record schema

Each line in a JSONL output file is a JSON object:

```json
{
  "source": "1A Index Case Screening v1.0.pdf",
  "form_code": "1A",
  "form_title": "Index Case Screening",
  "chunk_index": 0,
  "page_number": 1,
  "section_title": "I. Demographics",
  "text": "...",
  "token_count": 234,
  "chunk_strategy": "document_structure",
  "folder_path": "annotated_pdfs",
  "metadata": {
    "source_type": "pdf",
    "filename": "1A Index Case Screening v1.0.pdf",
    "folder_path": "annotated_pdfs",
    "form_code": "1A",
    "form_title": "Index Case Screening",
    "has_tables": true,
    "table_count": 2,
    "has_form_fields": false,
    "form_field_count": 0,
    "page_number": 1
  }
}
```

---

## Extraction capabilities

| Feature                     | Backend       | Status |
|-----------------------------|---------------|--------|
| Page-by-page text           | pypdf / pdfplumber | ✅ |
| Section header detection    | regex          | ✅ |
| Form code / title detection | regex (text + filename) | ✅ |
| Table extraction            | pdfplumber     | ✅ |
| AcroForm field extraction   | pdfplumber     | ✅ |
| PDF metadata enrichment     | pdfplumber     | ✅ |
| Annotation-aware extraction | pdfplumber (AcroForm) | ✅ (form fields) |

Structure detection is fully automatic — no hardcoded form profiles.

---

## How this phase fits into later phases

| Downstream phase          | How PDF outputs are used |
|---------------------------|--------------------------|
| Variable registry (Phase 4) | Scan PDF JSONL for variable names; fuse rich metadata from `_variables.json` files into the unified `variables.json` registry |
| PHI sanitization (Phase 3-security) | Sweep PDF JSONL for PHI tokens |
| Chunking (Phase 5)        | Chunk PDF JSONL into retrieval units |
| RAG retrieval              | Ground answers with PDF provenance |

> **Note**: Per-form `.schema.json` files are no longer persisted as
> separate outputs — their content is fully subsumed by the unified
> `variables.json` registry (see `scripts/variables/registry_builder.py`).

---

## Running PDF extraction

### Full pipeline
```bash
python main.py --pipeline          # runs all steps including PDFs
python main.py --extract-pdfs      # run only PDF extraction step
```

### Standalone
```bash
python -m scripts.extract_pdf_data
python -m scripts.extract_pdf_data --force          # reprocess all
python -m scripts.extract_pdf_data --pdf-dir /path  # custom source
```

### Tests
```bash
pytest tests/test_pdf_extraction.py -v
pytest tests/test_extractor_regression.py::TestPDFExtractor -v
```

---

## Licensing

PDF extraction uses **pypdf** (BSD) and **pdfplumber** (MIT).  Both are
compatible with the project's MIT license.  No GPL or copyleft dependencies
are introduced.

# PDF Extraction

> Active runtime reference for annotated-PDF extraction as of 2026-03-20.
>
> This document describes the current RePORTaLiN PDF extraction flow, output
> location, record shape, and downstream usage. It replaces older phase-based
> wording.

---

## Overview

RePORTaLiN extracts structured content from the active study's annotated PDF
forms under:

```text
data/raw/{STUDY_NAME}/annotated_pdfs/
```

The extractor writes one flat JSONL file per source PDF under the clean JSONL
output tree:

```text
output/{STUDY_NAME}/trio_bundle/pdf_extractions/
```

The current runtime preserves provenance for every extracted chunk so later
chunking, retrieval, and answer citation can trace each record back to the
source PDF and page.

---

## Input and output contract

### Source (input)

```text
data/raw/{STUDY_NAME}/annotated_pdfs/
```

Processing rules:

- Only `.pdf` files are considered.
- Hidden files and temporary files are ignored.
- The extractor operates study-by-study in single-study mode.

### Destination (output)

```text
output/{STUDY_NAME}/trio_bundle/pdf_extractions/
```

Rules:

- One JSONL file is written per PDF.
- Output filename is the PDF stem plus `.jsonl`.
- The legacy path `output/{STUDY}/pdf_extractions/` is not part of the active runtime contract.

---

## Data flow

```text
data/raw/{STUDY}/annotated_pdfs/*.pdf
        │
        ▼
  scripts.extraction.extract_pdf_data
        │
        ├── page text extraction
        ├── form code / title detection
        ├── section header detection
        ├── table extraction (when available)
        ├── form-field extraction (when available)
        └── metadata enrichment
        │
        ▼
  serialize_chunks_to_jsonl()
        │
        ▼
output/{STUDY}/trio_bundle/pdf_extractions/{stem}.jsonl
```

Backend intent:

- `pdfplumber` is the preferred extraction backend for detailed page objects,
  text, and tables.
- `pypdf` remains the lightweight fallback path for PDF text and metadata.

---

## Provenance fields

The extractor preserves these core fields in each output record:

| Field | Description |
|---|---|
| `source` | Original PDF filename |
| `page_number` | 1-indexed page number inside the PDF |
| `form_code` | Detected form identifier such as `1A` or `12B` |
| `form_title` | Human-readable form name when detected |
| `section_title` | Detected section header |
| `chunk_index` | Sequential chunk number within the PDF output |
| `chunk_strategy` | Strategy label such as `document_structure` or `fixed` |
| `folder_path` | Relative source folder path from the study base |
| `metadata.source_type` | Always `"pdf"` |

Additional metadata may be present when the extraction backend can provide it,
including table flags, form-field flags, and PDF-level metadata.

---

## JSONL record shape

Each line in the output JSONL file is one JSON object.

Example:

```json
{
  "source": "1A Index Case Screening v1.0.pdf",
  "form_code": "1A",
  "form_title": "Index Case Screening",
  "chunk_index": 0,
  "page_number": 1,
  "section_title": "I. Demographics",
  "text": "...",
  "token_count": 234,
  "chunk_strategy": "document_structure",
  "folder_path": "annotated_pdfs",
  "metadata": {
    "source_type": "pdf",
    "filename": "1A Index Case Screening v1.0.pdf",
    "folder_path": "annotated_pdfs",
    "form_code": "1A",
    "form_title": "Index Case Screening",
    "has_tables": true,
    "table_count": 2,
    "has_form_fields": false,
    "form_field_count": 0,
    "page_number": 1
  }
}
```

JSONL notes:

- Output is newline-delimited JSON.
- UTF-8 encoding is expected.
- Each line is independently parseable as one JSON object.

---

## Extraction capabilities

| Capability | Primary backend | Runtime status |
|---|---|---|
| Page-by-page text extraction | `pdfplumber` / `pypdf` | ✅ Active |
| Form code detection | Regex over filename and extracted text | ✅ Active |
| Form title detection | Regex / text heuristics | ✅ Active |
| Section header detection | Regex heuristics | ✅ Active |
| Table extraction | `pdfplumber` | ✅ Active when tables are machine-readable |
| Form-field extraction | `pdfplumber` | ✅ Active when form fields exist |
| PDF metadata enrichment | `pdfplumber` / fallback metadata path | ✅ Active |

Important behavior:

- Structure detection is automatic. The runtime does not depend on hardcoded
  per-form profiles.
- Machine-generated PDFs are the primary target. Scanned/image PDFs are not the
  strong path for this extractor.

---

## Downstream usage

| Downstream area | How PDF JSONL is used |
|---|---|
| Variable registry | Detect variable names; fuse rich metadata from `_variables.json` into unified `variables.json` |
| PHI review / sanitization flow | Review extracted content in the broader security pipeline |
| Chunking | Split PDF JSONL into retrieval-ready evidence chunks |
| Retrieval / RAG | Ground answers with PDF citations and provenance |

---

## Running PDF extraction

### Through the main entrypoint

```bash
python main.py --pipeline
python main.py --extract-pdfs
```

### Standalone module execution

```bash
python -m scripts.extraction.extract_pdf_data
python -m scripts.extraction.extract_pdf_data --force
python -m scripts.extraction.extract_pdf_data --pdf-dir /path/to/pdfs
```

### Tests

```bash
pytest tests/test_pdf_extraction.py -v
pytest tests/test_extractor_regression.py::TestPDFExtractor -v
```

---

## Backend and licensing notes

The active extraction stack uses:

- **pypdf** — BSD-licensed PDF library used for lightweight PDF operations and fallback extraction paths.
- **pdfplumber** — MIT-licensed PDF extraction library used for detailed text, object, and table extraction.

Both are compatible with the repository's MIT license.
