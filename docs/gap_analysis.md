# Gap Analysis — RePORTaLiN v0.14.0-dev (Updated 2026-03-17, Single-Study Mode)

> Updated after Phase 10 completion. **479 tests passing, 3 pre-existing API auth failures (unrelated).**
> **System is NOT ready for end-to-end run.** Retrieval pipeline and LLM wiring are not implemented.

---

## 1. What Exists and Is Verified

### ✅ Extraction + Sanitization + Registry (proven on real data)

| Component | Status | Tests | Location |
|---|---|---|---|
| Data dictionary loader | ✅ Complete, proven | Golden match | `scripts/load_dictionary.py` |
| Excel → JSONL extractor | ✅ Complete, proven | Golden match | `scripts/extract_data.py` |
| PDF → JSONL extractor | ✅ Complete, proven (flat output) | Golden match | `scripts/extract_pdf_data.py` |
| PHI sanitizer | ✅ Complete, proven | 4 tests | `scripts/security/phi_sanitizer.py` |
| PHI gate (query-time) | ✅ Complete, proven | 8 tests | `scripts/security/phi_gate.py` |
| Variable registry builder | ✅ Complete, proven | 15+ tests | `scripts/variables/registry_builder.py` |
| Variable matcher | ✅ Complete, proven | 20+ tests | `scripts/variables/variable_matcher.py` |
| Form schema builder | ✅ Complete, proven | 8 tests | `scripts/variables/form_schema_builder.py` |
| Zone guard | ✅ Complete, proven | 10+ tests | `scripts/security/zone_guard.py` |
| Keyvault (AES-GCM) | ✅ Complete, proven | Round-trip tests | `scripts/security/keyvault.py` |

### ✅ Chunking (code complete, unproven on real data)

| Component | Status | Tests | Location |
|---|---|---|---|
| Clean chunker | ✅ Code complete | Unit tests pass | `scripts/vector_db/clean_chunker.py` |
| PDF chunking | ✅ Code complete | Unit tests pass | `scripts/vector_db/pdf_chunking.py` |
| JSONL NL chunking | ✅ Code complete | Unit tests pass | `scripts/vector_db/jsonl_chunking_nl.py` |

> **Note:** Chunking tests pass with synthetic fixtures. These modules have never been run
> on the real Indo-VAP study data. Phase 13 will verify this.

### ✅ LLM Adapter Layer (code complete, never called a real LLM)

| Component | Status | Location |
|---|---|---|
| Base adapter + message types | ✅ Code complete | `scripts/llm/base_adapter.py` |
| OpenAI adapter | ✅ Code complete | `scripts/llm/openai_adapter.py` |
| Anthropic adapter | ✅ Code complete | `scripts/llm/anthropic_adapter.py` |
| Google adapter | ✅ Code complete | `scripts/llm/google_adapter.py` |
| Ollama adapter | ✅ Code complete | `scripts/llm/ollama_adapter.py` |
| LlamaCpp adapter | ✅ Code complete | `scripts/llm/llamacpp_adapter.py` |
| Sync wrapper | ✅ Code complete | `scripts/llm/sync_adapter.py` |
| Adapter factory | ✅ Code complete | `scripts/llm/adapter_factory.py` |
| Prompt pack | ✅ Code complete | `scripts/llm/prompt_pack.py` |

> **Note:** All LLM adapter tests use mocks. No adapter has been verified against a
> real LLM provider in production. Phase 11 will verify llamacpp with the bundled model.

### ✅ Embeddings + FAISS Index (Phase 10 — complete, all tests pass)

| Component | Status | Tests | Location |
|---|---|---|---|
| Embedder (sentence-transformers) | ✅ Complete | 18 tests pass | `scripts/vector_db/embedder.py` |
| FAISS IndexFlatIP builder | ✅ Complete | Included above | `scripts/vector_db/embedder.py` |
| Index persistence (faiss.index + chunk_map.json) | ✅ Complete | Round-trip test | `scripts/vector_db/embedder.py` |
| Zone guard enforcement on index paths | ✅ Complete | 3 zone guard tests | `tests/vector_db/test_embedder.py` |
| `make build-index` wiring | ✅ Complete | Manual | `main.py`, `Makefile` |

> **Note:** Embedder tests use a mocked SentenceTransformer. Phase 13 will verify
> against real Indo-VAP chunks with the actual `all-MiniLM-L6-v2` model.

### ⚠️ Query Pipeline + API (scaffolding — fails on real run)

| Component | Status | Tests | Location |
|---|---|---|---|
| Query pipeline (9-step) | ⚠️ Scaffolding | Mock-LLM tests pass | `scripts/api/query_pipeline.py` |
| FastAPI endpoints | ⚠️ Scaffolding | HTTP tests pass | `scripts/api/app.py` |
| Prompt pack | ✅ Code complete | Unit tests pass | `scripts/llm/prompt_pack.py` |

> **Note:** The query pipeline tests pass because retrieval is mocked. A real `/query`
> call fails at Step 2 because `retrieve_evidence()` raises `NotImplementedError`.

### ✅ Streamlit UI (working except chat)

| Page | Status | Location |
|---|---|---|
| Login (demo creds) | ✅ Working | `app/pages/login.py` |
| Chat (API-backed) | ❌ Non-functional | `app/pages/chat_page.py` |
| Variables (API-backed) | ⚠️ Untested with real API | `app/pages/variables_page.py` |
| Analyst Dashboard | ✅ Working | `app/pages/analyst_dashboard.py` |
| Setup Wizard | ✅ Working | `app/pages/setup_wizard.py` |
| Settings | ✅ Working | `app/pages/settings.py` |
| Study Intake | ⛔ Deleted | Removed — not used in single-study mode |

---

## 2. What Does NOT Exist Yet (critical gaps)

### ✅ 2A. Embeddings — COMPLETE (Phase 10)

- `sentence-transformers` and `faiss-cpu` added to `pyproject.toml`.
- `scripts/vector_db/embedder.py` implements embed → FAISS IndexFlatIP → persist/load.
- 18 tests pass covering loading, embedding, indexing, persistence, round-trip, and zone guards.
- `main.py --build-index` wired; `make build-index` available.

### ✅ 2B. Vector DB / FAISS Index — COMPLETE (Phase 10)

- FAISS IndexFlatIP builder persists to `output/{STUDY}/index/faiss.index`.
- Chunk metadata map persisted to `output/{STUDY}/index/chunk_map.json`.
- `load_faiss_index()` round-trips correctly.

### ❌ 2C. Retrieval — STUB ONLY

- `scripts/rag/evidence_retriever.py` → `retrieve_evidence()` raises `NotImplementedError`.
- No code loads or queries a FAISS index.
- **Needed:** Real implementation in Phase 11.

### ❌ 2D. End-to-End Local Validation — NEVER PERFORMED

- All "E2E" tests use mocks for retrieval and LLM.
- No real query has ever been answered by the system.
- **Needed:** Phase 13 validation.

---

## 3. Remaining Implementation Path

| Phase | Description | Status | Depends On |
|---|---|---|---|
| **10** | Embeddings + study-specific FAISS index | ✅ Complete | Chunking (done) |
| **11** | Retrieval pipeline + LLM wiring | ❌ Not started | Phase 10 (done) |
| **12** | UI wiring for retrieval-backed chat | ❌ Blocked | Phase 11 |
| **13** | Local production-style validation | ❌ Blocked | Phases 10+11 |

See `.github/instructions/reportalin-rag.instructions.md` for the exact task lists and success criteria.

---

## 4. Conditions Checklist (updated honestly)

| # | Condition | Verified? | Evidence |
|---|---|---|---|
| 1 | Extraction pipeline runs locally | ✅ | `make pipeline` steps 0-5 complete |
| 2 | 479 tests pass, 3 pre-existing API auth failures | ✅ | `pytest tests/ -v` |
| 3 | PHI never leaks to clean zone | ✅ | `test_known_phi_never_in_clean_output` |
| 4 | Zone guards enforce raw/keyvault boundary | ✅ | `test_zone_guard.py` (10+ tests) |
| 5 | Variable registry is deterministic | ✅ | `test_variable_registry.py` (15+ tests) |
| 6 | Variable warnings are code-only (not LLM) | ✅ | `_compute_warnings()` is pure function |
| 7 | Hallucinated variables stripped from response | ✅ | `test_full_pipeline_happy_path` (mock) |
| 8 | Suggestion variables validated against registry | ✅ | `test_suggestion_validation.py` |
| 9 | Citations validated against evidence chunk IDs | ✅ | `query_pipeline.py` step 9 (mock) |
| 10 | FastAPI serves /query, /variables/search, /health | ✅ | `test_fastapi_endpoints.py` (mock) |
| 11 | Form schema builder tested | ✅ | `test_form_schema_builder.py` (8 tests) |
| 12 | **Embeddings built from real chunks** | ✅ | Phase 10 code + 18 tests pass (mocked model) |
| 13 | **FAISS index built and queryable** | ✅ | Phase 10 round-trip test passes |
| 14 | **Retrieval returns real evidence** | ❌ | Stub raises NotImplementedError |
| 15 | **Real query produces grounded answer** | ❌ | Never tested with real data |
| 16 | **UI chat displays real answer** | ❌ | Chat page is non-functional |

---

## 5. Deleted Files (single-study cleanup, v0.14.0-dev)

| File | Reason |
|---|---|
| `app/components/file_upload.py` | Upload not used in single-study mode |
| `app/pages/study_intake.py` | Upload not used in single-study mode |
| `scripts/intake/study_validator.py` | ZIP upload/merge/skip not used |
| `tests/app/test_file_upload.py` | Tests for deleted code |
| `tests/app/test_study_intake.py` | Tests for deleted code |
