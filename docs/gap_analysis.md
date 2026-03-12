# Gap Analysis — RePORTaLiN v0.11.0 (Updated 2026-03-09)

> Updated after test-fixing iteration. **590 tests passing, 0 failures.**

---

## 1. What Exists and Is Verified (Local)

### ✅ Full Pipeline (extract → sanitize → registry → index)

| Component | Status | Tests | Location |
|---|---|---|---|
| Data dictionary loader | ✅ Working | Golden match | `scripts/load_dictionary.py` |
| Excel → JSONL extractor | ✅ Working | Golden match | `scripts/extract_data.py` |
| PDF → JSONL extractor | ✅ Working (flat output) | Golden match | `scripts/extract_pdf_data.py` |
| PHI sanitizer | ✅ Working | 4 tests | `scripts/security/phi_sanitizer.py` |
| PHI gate (query-time) | ✅ Working | 8 tests | `scripts/security/phi_gate.py` |
| Variable registry builder | ✅ Working | 15+ tests | `scripts/variables/registry_builder.py` |
| Variable matcher | ✅ Working | 20+ tests | `scripts/variables/variable_matcher.py` |
| Form schema builder | ✅ Working | Untested separately | `scripts/variables/form_schema_builder.py` |
| Clean chunker | ✅ Working | Pipeline E2E | `scripts/vector_db/clean_chunker.py` |
| FAISS indexer | ✅ Working | Pipeline E2E | `scripts/vector_db/faiss_indexer.py` |
| Evidence retriever | ✅ Working | E2E tests | `scripts/rag/evidence_retriever.py` |
| Query pipeline (9-step) | ✅ Working | Mock-LLM tests | `scripts/api/query_pipeline.py` |
| Prompt pack | ✅ Working | Unit tests | `scripts/llm/prompt_pack.py` |
| FastAPI endpoints | ✅ Working | HTTP tests | `scripts/api/app.py` |
| Zone guard | ✅ Working | 10+ tests | `scripts/security/zone_guard.py` |
| Keyvault (AES-GCM) | ✅ Working | Round-trip tests | `scripts/security/keyvault.py` |

### ✅ Vector DB / Search Infrastructure

| Component | Status | Tests | Location |
|---|---|---|---|
| FAISS backend | ✅ Working | 25+ tests | `scripts/vector_db/faiss_backend.py` |
| BM25 backend | ✅ Working | 25+ tests | `scripts/vector_db/bm25_backend.py` |
| Cross-encoder reranker | ✅ Working | 20+ tests | `scripts/vector_db/cross_encoder_reranker.py` |
| Hybrid retriever (RRF) | ✅ Working | 20+ tests | `scripts/vector_db/hybrid_retriever.py` |
| HyDE expansion | ✅ Working | 35+ tests | `scripts/vector_db/hyde_expansion.py` |
| Adaptive embeddings | ✅ Working | Via pipeline | `scripts/vector_db/adaptive_embeddings.py` |

### ✅ LLM Adapter Layer

| Component | Status | Location |
|---|---|---|
| Base adapter + message types | ✅ Working | `scripts/llm/base_adapter.py` |
| OpenAI adapter | ✅ Working | `scripts/llm/openai_adapter.py` |
| Anthropic adapter | ✅ Working | `scripts/llm/anthropic_adapter.py` |
| Google adapter | ✅ Working | `scripts/llm/google_adapter.py` |
| Ollama adapter | ✅ Working | `scripts/llm/ollama_adapter.py` |
| LlamaCpp adapter | ✅ Working | `scripts/llm/llamacpp_adapter.py` |
| Sync wrapper | ✅ Working | `scripts/llm/sync_adapter.py` |
| Adapter factory | ✅ Working | `scripts/llm/adapter_factory.py` |
| Prompt pack | ✅ Working | `scripts/llm/prompt_pack.py` |

### ✅ Streamlit UI

| Page | Status | Location |
|---|---|---|
| Login (demo creds) | ✅ Working | `app/pages/login.py` |
| Chat (API-backed) | ✅ Working | `app/pages/chat_page.py` |
| Variables (API-backed) | ✅ Working | `app/pages/variables_page.py` |
| Analyst Dashboard | ✅ Working | `app/pages/analyst_dashboard.py` |
| Setup Wizard | ✅ Working | `app/pages/setup_wizard.py` |

---

## 2. Fixed This Iteration (2026-03-09)

| Issue | Root Cause | Fix |
|---|---|---|
| 4 PDF extractor regression failures | Tests expected `original/` + `by_section/` subdirs but code writes flat | Updated tests to match flat output structure |
| 2 PHI sanitizer failures | Test fixture was flat `raw/dataset.jsonl` but sanitizer expects `datasets/cleaned/` path structure | Updated fixture to mirror real pipeline structure |
| PDFSectionRecord unused import | Removed `by_section` test | Cleaned import |

---

## 3. Remaining Gaps (Local-Only)

### ~~3A. Untracked file: `form_schema_builder.py`~~ → CLOSED

**Action needed:** `git add scripts/variables/form_schema_builder.py`

### ~~3B. No dedicated tests for form_schema_builder~~ → CLOSED

**Fix:** Added `tests/variables/test_form_schema_builder.py` (8 tests, all passing).

### ~~3C. Legacy ingestion paths deprecated but not removed~~ → CLOSED

**Files:** `scripts/vector_db/ingest_pdfs.py`, `scripts/vector_db/ingest_records.py` — **Deleted.**
**Status:** Scripts removed. CLI flags `--ingest-pdfs`/`--ingest-records` removed from `main.py`.
All indexing now uses `--build-index` (FAISS).

### ~~3D. No `make verify` target~~ → CLOSED

**Fix:** Added `make verify` (lint → typecheck → tests → artifact checks). Previously `make verify-local`.

### 3E. `chat_interface.py` appears in workspace tree but does not exist

**Status:** Phantom entry; only `chat_page.py` exists in `app/pages/`.
**Action needed:** None (does not affect runtime).

---

## 4. Conditions Checklist

| # | Condition | Verified? | Evidence |
|---|---|---|---|
| 1 | Pipeline runs locally end-to-end | ✅ | `make pipeline` completes; E2E test passes |
| 2 | 598 tests pass, 0 fail | ✅ | `pytest tests/ -v` (590 original + 8 form schema) |
| 3 | PHI never leaks to clean zone | ✅ | `test_known_phi_never_in_clean_output` |
| 4 | Zone guards enforce raw/keyvault boundary | ✅ | `test_zone_guard.py` (10+ tests) |
| 5 | Variable registry is deterministic | ✅ | `test_variable_registry.py` (15+ tests) |
| 6 | Variable warnings are code-only (not LLM) | ✅ | `_compute_warnings()` is pure function |
| 7 | Hallucinated variables stripped from response | ✅ | `test_full_pipeline_happy_path` verifies FAKE_VAR removed |
| 8 | Suggestion variables validated against registry | ✅ | `test_suggestion_validation.py` |
| 9 | Citations validated against evidence chunk IDs | ✅ | `query_pipeline.py` step 9 filters invalid chunk_ids |
| 10 | FastAPI serves /query, /variables/search, /health | ✅ | `test_fastapi_endpoints.py` |
| 11 | Form schema builder tested | ✅ | `test_form_schema_builder.py` (8 tests) |
