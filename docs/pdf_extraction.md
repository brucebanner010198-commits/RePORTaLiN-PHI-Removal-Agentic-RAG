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
output/{STUDY}/clean/jsonl/pdf_extractions/{stem}.jsonl
```

### Source (input)

```
data/raw/{STUDY_NAME}/annotated_pdfs/
```

Only `.pdf` files are processed.  Hidden files (`.foo.pdf`) and temp files
(`~bar.pdf`) are silently excluded.

### Destination (output)

```
output/{STUDY_NAME}/clean/jsonl/pdf_extractions/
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
| Variable registry (Phase 4) | Scan PDF JSONL for variable names |
| Form schemas (Phase 4b)   | Fuse dictionary + PDF form structure |
| PHI sanitization (Phase 3-security) | Sweep PDF JSONL for PHI tokens |
| Chunking (Phase 5)        | Chunk PDF JSONL into retrieval units |
| RAG retrieval              | Ground answers with PDF provenance |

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
