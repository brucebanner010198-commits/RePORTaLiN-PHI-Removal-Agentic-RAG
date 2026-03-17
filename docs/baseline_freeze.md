# Baseline Freeze — RePORTaLiN v0.11.0

> Post-Implementation Step 1. Generated 2026-03-06.
> **Purpose:** Lock the known-good state before any cleanup, deletion, or refactoring.

---

## 1. Known-Good Git State

| Item | Value |
|---|---|
| **Branch** | `localRAG_system` |
| **Commit** | `8f878ec` |
| **Remote** | `reportalin-rag/localRAG_system` (synced) |
| **Working tree** | Clean (no uncommitted changes) |
| **Version** | `0.11.0` (`__version__.py:81`) |

---

## 2. Current Local Run Flow

### Full pipeline (extract + sanitize + registry + index)

```bash
uv run python main.py --pipeline
```

Expands to:
1. **Step 0:** Load data dictionary → `output/{STUDY}/clean/jsonl/data_dictionary_mappings/*.jsonl`
2. **Step 1:** Extract Excel → `output/{STUDY}/datasets/original/*.jsonl` + `output/{STUDY}/datasets/cleaned/*.jsonl`
3. **Step 1b:** Extract PDFs → `output/{STUDY}/clean/jsonl/pdf_extractions/*.jsonl`
4. **Step 3:** Offline PHI sanitization → `output/{STUDY}/clean/jsonl/*.jsonl`
5. **Step 4:** Variable registry → `output/{STUDY}/clean/variables/variables.jsonl`
6. **Step 5:** Chunking → `output/{STUDY}/chunks/chunks.jsonl` (FAISS removed in v0.12)

### Serve API

```bash
uv run uvicorn scripts.api.app:app --reload --port 8000
```

### Serve Streamlit UI

```bash
uv run streamlit run app/main.py --server.port 8501
```

### Individual steps

```bash
uv run python main.py                          # Steps 0+1 only
uv run python main.py --extract-pdfs            # Step 1b
uv run python main.py --sanitize                # Step 3
uv run python main.py --build-registry          # Step 4
uv run python main.py --build-index             # Step 5
uv run python main.py --enable-deidentification # Legacy Step 2 (Fernet)
```

---

## 3. HPC Run Flow (Future — Phase 14)

| Component | Location | Status |
|---|---|---|
| Singularity definition | `singularity/reportalin_v2.def` | Present (not validated; deferred to Phase 14) |
| Entrypoint | `singularity/entrypoint.sh` | Present |
| SLURM submit script | `slurm/submit_reportalin.sbatch` | Present |
| vLLM config | `config/config.yaml` → `llm.vllm` | `base_url: http://localhost:8000/v1` |

**HPC, upload flow, and multi-study support are future work (Phase 14). Single-study local mode is the current focus.**

---

## 4. Schema Versions (Current)

### 4A. Raw JSONL — Excel Extractor

**Location:** `output/{STUDY}/original/*.jsonl`, `output/{STUDY}/cleaned/*.jsonl`

| Field | Type | Notes |
|---|---|---|
| `source_file` | `str` | Always present. Source Excel filename. |
| *(dynamic keys)* | `Any` | Column names from Excel. `extra="allow"` in Pydantic model. |

- **Original:** All columns preserved.
- **Cleaned:** Duplicate columns (regex `base_name_?\d+` with identical/null content) removed.
- **Type conversions:** `pandas.NA/numpy.nan → null`, `numpy.int64/float64 → int/float`, `Timestamp → ISO 8601`, empty DataFrame → metadata-only record.
- **Pydantic model:** `tests/schemas.py::ExcelOriginalRecord`, `ExcelCleanedRecord`

### 4B. Raw JSONL — Dictionary Loader

**Location:** `output/{STUDY}/clean/jsonl/data_dictionary_mappings/*.jsonl`

| Field | Type | Notes |
|---|---|---|
| `Variable` | `str` | Variable name |
| `Label` | `str` | Human-readable label |
| `Type` | `str` | Data type (`num`, `char`, etc.) |
| `Table` | `str` | Database table name |
| `__sheet__` | `str` | Source Excel sheet name |
| `__table__` | `str` | Detected table within sheet |

- **Pydantic model:** `tests/schemas.py::DictionaryRecord`

### 4C. Raw JSONL — PDF Extractor

**Location:** `output/{STUDY}/clean/jsonl/pdf_extractions/*.jsonl`

| Field | Type | Notes |
|---|---|---|
| `source` | `str` | PDF filename |
| `form_code` | `str \| null` | CRF form code |
| `form_title` | `str \| null` | CRF form title |
| `chunk_index` | `int` | Sequential chunk index |
| `page_number` | `int` | PDF page number |
| `section_title` | `str` | Detected section heading |
| `text` | `str` | Extracted text content |
| `token_count` | `int` | Token count of text |
| `chunk_strategy` | `str` | Chunking strategy used |
| `folder_path` | `str` | Source directory path |
| `metadata` | `object` | `{source_type, filename, ...}` |

- **Pydantic model:** `tests/schemas.py::PDFOriginalRecord`, `PDFChunkMetadata`

### 4D. Clean JSONL (Post-Sanitization)

**Location:** `output/{STUDY}/clean/jsonl/*.jsonl`

- Dataset records: same schema as 4A but with PHI fields pseudonymized.
- Dictionary records: forwarded unchanged from 4B.
- PDF records: forwarded unchanged from 4C.

### 4E. Variable Registry

**Location:** `output/{STUDY}/clean/variables/variables.jsonl`

| Field | Type | Notes |
|---|---|---|
| `variable` | `str` | Variable name (uppercase) |
| `label` | `str` | Human-readable label (from dictionary) |
| `type` | `str` | Data type (from dictionary) |
| `table` | `str` | Table name (from dictionary) |
| `in_dictionary` | `bool` | Present in dictionary JSONL |
| `in_dataset` | `bool` | Present in dataset JSONL columns |
| `in_pdf` | `bool` | Exact token match in PDF text |

### 4F. Chunking Strategy

**Module:** `scripts/vector_db/clean_chunker.py`

| Parameter | Value | Notes |
|---|---|---|
| Chunk model | `Chunk` dataclass | `chunk_id, text, source_file, source_type, record_index, chunk_seq` |
| `chunk_id` | SHA-256 hash | `sha256(source_file:record_idx:chunk_seq)` |
| Hard guardrail | `assert_output_zone()` | Rejects `data/raw/**` and keyvault paths |

### 4G. Embedding Model

| Parameter | Value |
|---|---|
| Model | `BAAI/bge-m3` (sentence-transformers, 1024-dim) |
| Dimension | 1024 |
| Index type | `IndexFlatIP` (FAISS) |

### 4H. FAISS Index

**Location:** `output/{STUDY}/index/` (reserved — FAISS removed in v0.12)

| Artifact | Content |
|---|---|
| `clean.faiss` | FAISS IndexFlatIP, inner-product similarity |
| `clean_meta.json` | Array of `{chunk_id, source_file, source_type, text, ...}` |

### 4I. API Response Schema (POST /query)

| Field | Type |
|---|---|
| `answer_markdown` | `str` |
| `citations` | `list[{chunk_id, reason}]` |
| `variables_used` | `list[str]` |
| `variable_warnings` | `list[str]` |
| `plot_table_suggestions` | `list[{type, variables, description}]` |
| `warnings` | `list[str]` |

---

## 5. Test Fixtures (Reproducible Baseline)

### 5A. Trio Minimum Fixture

| File | Location |
|---|---|
| Dataset (Excel) | `tests/fixtures/trio_min/datasets/test_enrollment.xlsx` |
| Data Dictionary | `tests/fixtures/trio_min/data_dictionary/RePORT_DEB_to_Tables_mapping.xlsx` |
| Annotated PDF | `tests/fixtures/trio_min/annotated_pdfs/CRF-ENR_Enrollment.pdf` |

### 5B. Golden Outputs

| Output | Location |
|---|---|
| Excel original | `tests/fixtures/golden/excel/original/test_enrollment.jsonl` |
| Excel cleaned | `tests/fixtures/golden/excel/cleaned/test_enrollment.jsonl` |
| PDF original | `tests/fixtures/golden/pdf/original/CRF-ENR_Enrollment.jsonl` |
| PDF by_section | `tests/fixtures/golden/pdf/by_section/CRF-ENR_Enrollment.jsonl` |
| Dictionary | `tests/fixtures/golden/dictionary/Enrollment/Enrollment_table.jsonl` |

### 5C. E2E Test Coverage

| Test class | What it validates |
|---|---|
| `TestPipelineRegistry` | Core variables present, presence flags correct |
| `TestPipelineIndex` | FAISS files exist, vectors non-empty, metadata aligned |
| `TestPipelineRetrieval` | Evidence returned with provenance, variable matching works |
| `TestPipelineQuery` | Full query pipeline (mock LLM), hallucination stripping, PHI gate blocks SSN, empty query handling |
| `TestExtractorRegression` | Golden output diffing (in `test_extractor_regression.py`) |

---

## 6. Data Zone Artifacts (Current State)

| Zone | Path | Contents |
|---|---|---|
| Raw Vault | `data/raw/` | Raw Trio files (datasets/, annotated_pdfs/, data_dictionary/) |
| Clean JSONL | `output/{STUDY}/clean/jsonl/` | **Empty** — not yet generated from full run |
| Clean Audit | `output/{STUDY}/clean/audit/` | **Empty** |
| Clean Variables | `output/{STUDY}/clean/variables/` | **Empty** — not yet generated from full run |
| Chunks | `output/{STUDY}/chunks/` | **Empty** — not yet generated from full run |
| Index | `output/{STUDY}/index/` | **Empty** — reserved (FAISS removed in v0.12) |
| Keyvault | `output/{STUDY}/keyvault/` | **Empty** |
| Session Tmp | `output/session_tmp/` | **Empty** |
| Vector DB | `output/vector_db/` | **Empty** — reserved |

**Note:** Zone directories exist but contain no artifacts. The pipeline has been tested via `--pipeline` against `trio_min` fixtures in tests, but a full run against real `Indo-VAP` data has not been captured as a baseline artifact yet.

---

## 7. Key Entry Points

| Entry Point | Command | Purpose |
|---|---|---|
| CLI pipeline | `python main.py [flags]` | Extraction + sanitization + registry + indexing |
| FastAPI | `uvicorn scripts.api.app:app` | Q&A + variable search endpoints |
| Streamlit | `streamlit run app/main.py` | Chat + Variables UI pages |
| Makefile | `make pipeline` / `make app` / `make api` | Convenience wrappers |

---

## 8. Dependencies (Critical)

| Category | Package | Version (pinned in uv.lock) |
|---|---|---|
| Embeddings | `sentence-transformers` | via uv.lock |
| Index | `faiss-cpu` | via uv.lock |
| PHI detection | `presidio-analyzer`, `presidio-anonymizer` | via uv.lock |
| Crypto | `cryptography` | via uv.lock (AES-GCM in keyvault) |
| API | `fastapi`, `uvicorn` | via uv.lock |
| UI | `streamlit` | via uv.lock |
| PDF | `pypdf`, `pdfplumber` | via uv.lock (Note: instructions say PyMuPDF) |
| Excel | `pandas`, `openpyxl` | via uv.lock |
| Validation | `pydantic` | via uv.lock |

---

## 9. Known Deviations from Instructions

| Item | Instruction | Current | Severity |
|---|---|---|---|
| PDF parser | PyMuPDF (fitz) | pypdf + pdfplumber | Low (working) |
| Legacy de-id | AES-GCM | Fernet (AES-128-CBC) in `deidentify.py` | Medium (Phase 3 keyvault uses AES-GCM) |
| Repo structure | `packages/` layout | `scripts/` layout | Low (§5: "do not reshuffle working code") |
| `config/config.yaml` | Loaded at runtime | Not loaded by `config.py` | Low |

---

## 10. Baseline Preservation Checklist

- [x] Git state documented (branch, commit, clean tree)
- [x] Local run flow documented
- [x] HPC run flow documented (status: not yet validated)
- [x] All schema versions documented (JSONL, registry, chunking, index, API)
- [x] Test fixtures exist (`trio_min/`, `golden/`)
- [x] E2E tests exist and cover pipeline
- [ ] **TODO (Step 2):** Run full e2e verification pass to confirm all tests pass
- [ ] **TODO (Step 2):** Generate artifacts from full Indo-VAP data and capture one successful query response

---

*This document must not be modified during cleanup. It serves as the reference point for what existed at the start of post-implementation stabilization.*
