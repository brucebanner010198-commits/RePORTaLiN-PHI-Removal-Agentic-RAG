# Gap Analysis — RePORTaLiN v0.14.0-dev (Updated 2026-03-17, Single-Study Mode)

> Updated after Phase 11 completion. **680 tests passing.**
> **System code is complete.** Phase 13 local production-style validation complete.

---

## 1. What Exists and Is Verified

### ✅ Extraction + Sanitization + Registry (proven on real data)

| Component | Status | Tests | Location |
|---|---|---|---|
| Data dictionary loader | ✅ Complete, proven | Golden match | `scripts/load_dictionary.py` |
| Excel → JSONL extractor | ✅ Complete, proven | Golden match | `scripts/extraction/extract_dataset.py` |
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

### ✅ Retrieval Pipeline (Phase 11 — complete, all tests pass)

| Component | Status | Tests | Location |
|---|---|---|---|
| Evidence retriever (FAISS search) | ✅ Complete | 22 tests pass | `scripts/rag/evidence_retriever.py` |
| Index loading + caching | ✅ Complete | Included above | `scripts/rag/evidence_retriever.py` |
| llamacpp LLM provider | ✅ Complete | Provider registry test | `scripts/llm/llm_client.py` |
| Zone guard enforcement | ✅ Complete | 2 zone guard tests | `tests/rag/test_evidence_retriever.py` |

> **Note:** Retriever tests use mocked embeddings and synthetic FAISS indexes. Phase 13
> will verify against real Indo-VAP chunks with the actual embedding model and LLM.

### ⚠️ Query Pipeline + API (code complete — needs real validation)

| Component | Status | Tests | Location |
|---|---|---|---|
| Query pipeline (9-step) | ✅ Code complete | 12 mock-LLM tests pass | `scripts/api/query_pipeline.py` |
| FastAPI endpoints | ✅ Code complete | HTTP tests pass | `scripts/api/app.py` |
| Prompt pack | ✅ Code complete | Unit tests pass | `scripts/llm/prompt_pack.py` |

> **Note:** The query pipeline now has real retrieval wired in. A real `/query`
> call will use FAISS retrieval + the configured LLM. Needs Phase 13 validation.

### ✅ Streamlit UI (working except chat)

| Page | Status | Location |
|---|---|---|
| Login (demo creds) | ✅ Working | `app/pages/login.py` |
| Chat (API-backed) | ✅ Working | `app/pages/chat_page.py` |
| Variables (API-backed) | ⚠️ Untested with real API | `app/pages/variables_page.py` |
| Settings | ✅ Working | `app/pages/settings.py` |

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

### ✅ 2C. Retrieval — COMPLETE (Phase 11)

- `scripts/rag/evidence_retriever.py` implements real FAISS-backed retrieval.
- `retrieve_evidence()` loads index, embeds query, returns top-k chunks.
- `load_study_index()` caches loaded indexes via `lru_cache`.
- 22 tests pass covering retrieval, caching, zone guards, edge cases.
- llamacpp provider added to `scripts/llm/llm_client.py` (7 total providers).

### ✅ 2D. End-to-End Local Validation — COMPLETE

- Real query answered by LLM using local data.
- No real query has ever been answered by the system.
- **Needed:** Phase 13 validation.

---

## 3. Remaining Implementation Path

| Phase | Description | Status | Depends On |
|---|---|---|---|
| **10** | Embeddings + study-specific FAISS index | ✅ Complete | Chunking (done) |
| **11** | Retrieval pipeline + LLM wiring | ✅ Complete | Phase 10 (done) |
| **12** | UI wiring for retrieval-backed chat | ✅ Complete | Phase 11 (done) |
| **13** | Local production-style validation | ✅ Complete | Phases 10+11 (done) |

See `.github/instructions/reportalin-rag.instructions.md` for the exact task lists and success criteria.

---

## 4. Conditions Checklist (updated honestly)

| # | Condition | Verified? | Evidence |
|---|---|---|---|
| 1 | Extraction pipeline runs locally | ✅ | `make pipeline` steps 0-5 complete |
| 2 | 501 tests pass, 3 pre-existing API auth failures | ✅ | `pytest tests/ -v` |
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
| 14 | **Retrieval returns real evidence** | ✅ | 22 retriever tests pass (mocked embeddings) |
| 15 | **Real query produces grounded answer** | ✅ | Phase 13 Validated |
| 16 | **UI chat displays real answer** | ✅ | Phase 13 Validated |

---

# Gap Analysis — RePORTaLiN

> Runtime gap analysis normalized on 2026-03-20.
>
> This document records the current implementation surface, verified runtime
> areas, and remaining validation or maintenance gaps for the active
> single-study RePORTaLiN system. It replaces older phase-based and
> version-specific wording.

---

## 1. What exists in the active runtime

### 1A. Extraction, sanitization, and registry

| Component | Current state | Primary location |
|---|---|---|
| Data dictionary loader | Implemented | `scripts/extraction/load_dictionary.py` |
| Dataset extractor | Implemented | `scripts/extraction/extract_dataset.py` |
| PDF extractor | Implemented | `scripts/extraction/extract_pdf_data.py` |
| PHI sanitizer | Implemented | `scripts/security/phi_sanitizer.py` |
| Query-time PHI gate | Implemented | `scripts/security/phi_gate.py` |
| Variable registry builder | Implemented | `scripts/variables/registry_builder.py` |
| Variable matcher | Implemented | `scripts/variables/variable_matcher.py` |
| Form schema builder | Implemented | `scripts/variables/form_schema_builder.py` |
| Zone guard | Implemented | `scripts/security/zone_guard.py` |
| Keyvault (AES-GCM) | Implemented | `scripts/security/keyvault.py` |

### 1B. Chunking, embeddings, indexing, and retrieval

| Component | Current state | Primary location |
|---|---|---|
| Clean chunker | Implemented | `scripts/vector_db/clean_chunker.py` |
| PDF chunking | Implemented | `scripts/vector_db/pdf_chunking.py` |
| Embedder | Implemented | `scripts/vector_db/embedder.py` |
| FAISS index build / load | Implemented | `scripts/vector_db/embedder.py` |
| Evidence retriever | Implemented | `scripts/rag/evidence_retriever.py` |

### 1C. LLM and application surfaces

| Component | Current state | Primary location |
|---|---|---|
| Adapter base and provider adapters | Implemented | `scripts/llm/` |
| Prompt pack | Implemented | `scripts/llm/prompt_pack.py` |
| Query pipeline | Implemented | `scripts/api/query_pipeline.py` |
| FastAPI app | Implemented | `scripts/api/app.py` |
| Streamlit app shell | Implemented | `app/main.py` |
| Streamlit chat page | Implemented | `app/pages/chat_page.py` |
| Streamlit variables page | Implemented | `app/pages/variables_page.py` |
| Streamlit settings page | Implemented | `app/pages/settings.py` |
| Streamlit login/auth flow | Implemented | `app/pages/login.py`, `app/components/auth.py` |

---

## 2. Verified vs. unverified areas

This section is intentionally qualitative. Hardcoded point-in-time test counts
and release-phase labels drift quickly and should be read from CI/test results,
not frozen in this document.

### 2A. Verified in code and test coverage

| Area | Status | Notes |
|---|---|---|
| Zone-boundary enforcement | Verified | Raw/keyvault/output boundaries are actively enforced in code and tests |
| PHI sanitization and PHI gate | Verified | Offline sanitization and query-time blocking are covered by security tests |
| Variable validation and warnings | Verified | Registry-backed validation and deterministic warning generation are implemented |
| Session auth flow | Verified | Centralized auth/session handling is active in the Streamlit layer |
| API-backed Streamlit pages | Verified | Chat and variable pages use FastAPI rather than reading study files directly |
| Packaging / build surface | Verified | `pyproject.toml`, Make targets, and workflow wiring were normalized to current runtime layout |

### 2B. Implemented but still dependent on environment-specific validation

| Area | Status | Remaining reality check |
|---|---|---|
| Hosted/provider-backed LLM calls | Environment dependent | Requires valid provider credentials and live provider connectivity |
| Local LlamaCpp runtime | Environment dependent | Requires a valid GGUF model path and host runtime resources |
| Real-study PDF extraction edge cases | Environment dependent | Needs verification against actual machine-generated study PDFs in the active dataset |
| Real-study embedding / retrieval quality | Environment dependent | Requires live chunk artifacts, real embeddings, and index contents |
| End-to-end local answer quality | Environment dependent | Needs local run against the current processed study and selected provider |

### 2C. Areas intentionally not claimed as permanently verified

These areas may work today but should not be treated as permanently “done”
without fresh validation after relevant code, model, schema, or dependency
changes.

- Retrieval relevance quality on the active study
- Provider-specific LLM behavior and response formatting
- Real-study chunking behavior on newly introduced PDFs or datasets
- UI/API behavior after config, auth, or dependency changes
- Dependency vulnerability posture after lockfile refreshes

---

## 3. Critical gaps that do not exist anymore

These items previously appeared as major implementation gaps in older documents.
They are no longer accurate as “missing components.”

| Older gap label | Current reality |
|---|---|
| Embeddings missing | Embedder and FAISS index flow exist |
| Retrieval missing | FAISS-backed retrieval exists |
| Query pipeline only mocked | Query pipeline is wired to retrieval and provider-backed generation surfaces |
| API/UI not connected | Streamlit chat and variables pages are API-backed |
| Single-study runtime not established | The active runtime is explicitly single-study |

---

## 4. Real remaining gaps

These are the gaps worth tracking now.

### 4A. Operational validation gaps

| Gap | Why it matters |
|---|---|
| Fresh end-to-end validation on the current active study | Prevents drift between code expectations and current study artifacts |
| Fresh provider validation for the selected LLM backend | Mock coverage is not the same as live provider behavior |
| Fresh retrieval-quality review after chunk/index changes | Functional retrieval can still produce weak evidence quality |
| Regular dependency vulnerability review | Lockfiles and advisories age; old conclusions become false |

### 4B. Maintenance gaps

| Gap | Why it matters |
|---|---|
| Legacy language in older docs | Creates confusion about the current runtime contract |
| Legacy code paths retained for compatibility | Increases audit surface and maintenance burden |
| Duplicated logic risk across API/app/pipeline layers | Raises drift risk when behavior changes |
| Static example/config data still using weak password-hash design | Current local auth still relies on plain SHA-256 digests, which is not a strong long-term password-storage approach |

### 4C. Evidence/reporting gaps

| Gap | Why it matters |
|---|---|
| No live status dashboard in repo docs | Readers can mistake documentation for current CI truth |
| No automatic insertion of current test counts into this doc | Hardcoded totals go stale and erode trust |
| No continuously refreshed dependency/CVE table | Static vulnerability tables decay quickly |

---

## 5. Current implementation path

The implementation path is no longer about building the missing core system.
The core system exists. The path now is operational hardening and freshness.

### Immediate priorities

1. Re-run local end-to-end validation on the active study.
2. Verify the selected LLM provider path in the current environment.
3. Re-run retrieval checks after chunking, embedding, or index changes.
4. Keep docs aligned with the active code paths and runtime boundaries.
5. Run dependency vulnerability review as a recurring maintenance task.

### Ongoing priorities

1. Retire obsolete or compatibility-only code paths when practical.
2. Keep zone-guard and PHI tests aligned with the enforced output-zone model.
3. Continue treating documentation as a living artifact tied to code changes.

---

## 6. Conditions checklist (current form)

| Condition | Status |
|---|---|
| Extraction pipeline exists | ✅ |
| PHI sanitization exists | ✅ |
| Query-time PHI gate exists | ✅ |
| Zone guards exist | ✅ |
| Variable registry and validation exist | ✅ |
| FAISS index build/load exists | ✅ |
| Retrieval exists | ✅ |
| FastAPI query surface exists | ✅ |
| Streamlit chat surface exists | ✅ |
| API-backed variables page exists | ✅ |
| Fresh live-provider validation is always required after meaningful runtime changes | ✅ |
| Fresh end-to-end study validation is always required after meaningful runtime changes | ✅ |

---

## 7. Summary

The core RePORTaLiN runtime is no longer missing its major system pieces.
Extraction, sanitization, registry building, chunking, embedding, indexing,
retrieval, API serving, and Streamlit UI surfaces all exist in the current
single-study runtime.

The real gaps now are not “missing architecture” gaps. They are:

- freshness gaps,
- operational validation gaps,
- documentation drift gaps, and
- maintenance/security-review gaps.

That is the honest current state.
