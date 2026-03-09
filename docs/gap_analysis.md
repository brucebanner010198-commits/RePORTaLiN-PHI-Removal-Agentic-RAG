# Gap Analysis — RePORTaLiN v0.11.0

> Phase 0.1 deliverable. Generated 2026-03-04. NO code was removed.

---

## 1. What Exists Today

### ✅ Working Pipeline (protect before extending)

| Component | Status | Location |
|---|---|---|
| Data dictionary loader | Working | `scripts/load_dictionary.py` |
| Excel → JSONL extractor | Working | `scripts/extract_data.py` |
| PDF → JSONL extractor | Working | `scripts/extract_pdf_data.py` |
| De-identification engine | Working (Fernet, not AES-GCM) | `scripts/deidentify.py` |
| Country-specific PHI patterns | Working | `scripts/utils/country_regulations.py` |
| PDF chunking | Working | `scripts/vector_db/pdf_chunking.py` |

### ✅ Vector DB / Search Infrastructure (partial)

| Component | Status | Location |
|---|---|---|
| FAISS backend | Working | `scripts/vector_db/faiss_backend.py` |
| BM25 backend | Working | `scripts/vector_db/bm25_backend.py` |
| Cross-encoder reranker | Working | `scripts/vector_db/cross_encoder_reranker.py` |
| Hybrid retriever | Working | `scripts/vector_db/hybrid_retriever.py` |
| HyDE expansion | Working | `scripts/vector_db/hyde_expansion.py` |
| Adaptive embeddings | Working | `scripts/vector_db/adaptive_embeddings.py` |
| Legacy vector store (Chroma/Qdrant) | Working | `scripts/vector_db/vector_store.py` |
| PDF ingestion to vector DB | Working | `scripts/vector_db/ingest_pdfs.py` |
| JSONL ingestion to vector DB | Working | `scripts/vector_db/ingest_records.py` |

### ✅ LLM Adapters (multi-provider)

| Component | Status | Location |
|---|---|---|
| OpenAI adapter | Present | `scripts/llm/openai_adapter.py` |
| Anthropic adapter | Present | `scripts/llm/anthropic_adapter.py` |
| Google adapter | Present | `scripts/llm/google_adapter.py` |
| Ollama adapter | Present | `scripts/llm/ollama_adapter.py` |
| LlamaCpp adapter | Present | `scripts/llm/llamacpp_adapter.py` |
| Adapter factory | Present | `scripts/llm/adapter_factory.py` |
| Sync adapter | Present | `scripts/llm/sync_adapter.py` |

### ✅ RAG Graph (LangGraph-based)

| Component | Status | Location |
|---|---|---|
| RAG graph orchestration | Present | `scripts/rag/rag_graph.py` |
| Generation node | Present | `scripts/rag/generation_node.py` |
| Grading node | Present | `scripts/rag/grading_node.py` |
| Query transformer | Present | `scripts/rag/query_transformer.py` |
| Retrieval node | Present | `scripts/rag/retrieval_node.py` |
| Router node | Present | `scripts/rag/router_node.py` |
| ReAct agent | Present | `scripts/rag/react_agent.py` |

### ✅ Streamlit UI (v2.0 shell)

| Component | Status | Location |
|---|---|---|
| Main app entry | Present | `app/main.py` |
| Login page | Present | `app/pages/login.py` |
| Chat page | Present | `app/pages/chat_page.py` |
| Analyst dashboard | Present | `app/pages/analyst_dashboard.py` |
| Setup wizard | Present | `app/pages/setup_wizard.py` |
| Auth component | Present | `app/components/auth.py` |
| File upload | Present | `app/components/file_upload.py` |
| Export | Present | `app/components/export.py` |
| Session state | Present | `app/components/session_state.py` |

### ✅ Security / Agents

| Component | Status | Location |
|---|---|---|
| RBAC | Present | `scripts/security/rbac.py` |
| Encrypted logging | Present | `scripts/security/encrypted_logging.py` |
| Nuclear clean | Present | `scripts/security/nuclear_clean.py` |
| Analyst agent | Present | `scripts/agents/analyst_agent.py` |
| Sandbox executor | Present | `scripts/agents/sandbox_executor.py` |
| Output renderer | Present | `scripts/agents/output_renderer.py` |

### ✅ Infra

| Component | Status | Location |
|---|---|---|
| Singularity def | Present | `singularity/reportalin_v2.def` |
| SLURM submit | Present | `slurm/submit_reportalin.sbatch` |
| Entrypoint | Present | `singularity/entrypoint.sh` |

---

## 2. What Is Missing (per main.instructions.md)

### 🔴 CRITICAL — Phase 0 (this document)

| Gap | Required | Status |
|---|---|---|
| `docs/workspace_audit.md` | Phase 0 | ✅ Created (this companion file) |
| `docs/gap_analysis.md` | Phase 0 | ✅ Created (this file) |

### 🔴 CRITICAL — Phase 1 (regression lock)

| Gap | Required | Status |
|---|---|---|
| `tests/fixtures/trio_min/` | Tiny Trio fixture for testing | ❌ Missing |
| `tests/fixtures/golden/` | Golden JSONL outputs from current extractor | ❌ Missing |
| Regression tests for extractors | `extract_data`, `extract_pdf_data`, `load_dictionary` | ❌ Missing |
| Pydantic models for JSONL schema | Validate extractor output structure | ❌ Missing |

### 🔴 CRITICAL — Phase 2 (data zones)

| Gap | Required | Status |
|---|---|---|
| `data/raw/` zone | Raw Trio files + raw JSONL | ❌ Not enforced |
| `data/clean/` zone | Clean (de-identified) JSONL | ❌ Not enforced |
| `data/index/` zone | FAISS indexes and metadata | ❌ Not enforced |
| `data/keyvault/` zone | Encrypted mapping artifacts | ❌ Not enforced |
| `data/session_tmp/` zone | Ephemeral session data | ❌ Not enforced |
| Zone enforcement in code | Hard-fail if wrong zone accessed | ❌ Missing |

### 🔴 CRITICAL — Phase 3 (PHI wall)

| Gap | Required | Current |
|---|---|---|
| AES-GCM encryption | Instructions mandate AES-GCM | ❌ Uses Fernet (AES-128-CBC) |
| Separate keyvault directory | Mappings must be isolated | ❌ Mappings stored adjacent to output |
| Presidio integration | Baseline PHI detection | ❌ Not integrated |
| Query-time PHI gate | Scan question + evidence before LLM call | ❌ Missing |
| PHI audit report | `data/clean/audit/phi_report.json` | ❌ Missing |
| Raw data hard-fail | Indexer/retriever must reject `data/raw/` | ❌ Missing |

### 🟡 Phase 4 (variable registry)

| Gap | Required | Status |
|---|---|---|
| Variable registry builder | `data/clean/variables/variables.jsonl` | ❌ Missing |
| Exact-match variable detection | Word boundary + case-insensitive | ❌ Missing |
| Presence flags (dataset/pdf/dictionary) | Per-variable provenance | ❌ Missing |
| Variable warning policy | Deterministic warnings per instructions | ❌ Missing |

### 🟡 Phase 5 (indexing)

| Gap | Required | Status |
|---|---|---|
| CLEAN-only FAISS index build | Index only from `data/clean/` | ❌ Not enforced |
| `reportalin index` CLI command | Build indexes on demand | ❌ Missing |
| Raw-path guardrail in indexer | Error on `data/raw/**` input | ❌ Missing |

### 🟡 Phase 6 (retrieval + evidence)

| Gap | Required | Status |
|---|---|---|
| Evidence assembly with citations | `chunk_id` + provenance | Partially present in RAG nodes |
| `ALLOWED_VARIABLES` computation | Registry-based allowlist | ❌ Missing |
| Variable warnings in response | Deterministic per instructions | ❌ Missing |

### 🟡 Phase 7 (FastAPI service)

| Gap | Required | Status |
|---|---|---|
| `POST /query` endpoint | Full query pipeline | ❌ Missing — no FastAPI app |
| `GET /variables/search` | Registry search | ❌ Missing |
| `GET /variables/{var_name}` | Variable detail | ❌ Missing |
| Policy-enforced query pipeline | 9-step order per instructions | ❌ Missing |

### 🟡 Phase 8 (Streamlit wiring)

| Gap | Required | Current |
|---|---|---|
| Chat page → API | Must call FastAPI, not files | ❌ No API integration |
| Variables page | Search + detail + presence flags | ❌ Missing |

### 🟡 Phase 9 (LLM integration)

| Gap | Required | Current |
|---|---|---|
| OpenAI Responses API (local mode) | Server-side only, post PHI gate | ❌ Not wired (adapters exist but unused in pipeline) |
| vLLM backend (HPC mode) | Same interface, different base URL | ❌ Later |
| Prompt Pack | Structured prompts for query pipeline | ❌ Missing |

### 🟡 Phase 10 (quality/security)

| Gap | Required | Status |
|---|---|---|
| `pip-audit` / `make audit` | Dependency vulnerability scanning | ✅ Added (Phase 0) |
| CI gates | ruff + black + types + pytest | ✅ `make ci` added (lint+typecheck+test+audit) |
| PyMuPDF (fitz) | Instructions require it for PDF parsing | ❌ Uses pypdf/pdfplumber instead |

---

## 3. Repo Structure Delta

### Current vs. Required

```
Required (instructions)         Current                    Status
─────────────────────────       ──────────────             ──────
docs/                           docs/sphinx/               ✅ (different layout)
apps/api/                       —                          ❌ Missing
apps/ui_streamlit/              app/                       ⚠ Different path
packages/ingest/                scripts/                   ⚠ Not refactored
packages/privacy/               scripts/deidentify.py      ⚠ Not refactored
packages/variables/             —                          ❌ Missing
packages/indexing/              scripts/vector_db/         ⚠ Not refactored
packages/retrieval/             scripts/rag/               ⚠ Not refactored
packages/llm/                   scripts/llm/               ⚠ Not refactored
infra/local/                    —                          ❌ Missing
infra/hpc/                      singularity/ + slurm/      ⚠ Different path
tests/                          tests/                     ✅
data/                           data/                      ✅ (zones not enforced)
```

**Decision:** Per instructions §5 — "add what's missing, do not reshuffle working code". The `packages/` restructure should wrap existing `scripts/` modules, not move them.

---

## 4. Suspected Unused Code — Cleanup Status

### ✅ Removed (v0.11.0 cleanup, commit ba07c20)

All removals verified: zero runtime references, 503/503 tests passing after removal.

| File | Reason for removal |
|---|---|
| `test_imports.py` | Ad-hoc import smoke test, not in pytest suite |
| `migrate.py` | One-time migration CLI wrapper, migration complete |
| `requirements.txt` | Deprecated — `uv` + `pyproject.toml` is canonical |
| `scripts/utils/migrate_data_structure.py` | One-time migration logic, no longer needed |
| `scripts/utils/migrate_to_faiss.py` | One-time Chroma→FAISS migration, complete |
| `scripts/utils/test_llamacpp.py` | Manual test utility, not a pytest test |
| `scripts/utils/verify_deps.py` | Dependency verification utility, unreferenced |
| `scripts/llm/benchmarks.py` | LLM benchmark utility, unreferenced by any code |
| `scripts/session/__init__.py` | Empty placeholder package (`__all__=[]`, no implementation) |
| `scripts/cache/__init__.py` | Empty placeholder package (`__all__=[]`, no implementation) |
| `scripts/vector_db/vector_store.py` | Legacy Chroma/Qdrant wrapper, no runtime imports (FAISS is primary) |
| `app/pages/chat_interface.py` | Deprecated UI page, superseded by `chat_page.py`; zero imports/tests |

### ⚠ Kept (has runtime dependency despite initial suspicion)

| File | Reason kept |
|---|---|
| `scripts/vector_db/jsonl_chunking_nl.py` | `pdf_chunking.py` imports `TextChunk`/`TextChunker` at runtime |

### 🔲 Still to review (dependencies, not files)

| Item | Reason |
|---|---|
| `chromadb` dependency | Legacy — FAISS is now primary |
| `qdrant-client` dependency | Legacy — FAISS is now primary |
| `llama-cpp-python` dependency | Local LLM — not needed for local mode (OpenAI API) |

---

## 5. Version Drift (FIXED)

| Before | After |
|---|---|
| `__version__.py` = `0.11.0`, `pyproject.toml` = `0.9.1` (hardcoded) | `pyproject.toml` now uses `dynamic = ["version"]` + `[tool.hatch.version]` reading `__version__.py` |
| Package metadata showed wrong version | `importlib.metadata.version("reportalin")` → `0.11.0` ✅ |

---

## 6. Security Findings (Phase 0 audit only)

| Finding | Severity | Detail |
|---|---|---|
| Fernet instead of AES-GCM | Medium | `deidentify.py` uses Fernet (AES-128-CBC). Instructions require AES-GCM. Must fix in Phase 3. |
| No keyvault isolation | High | Mapping files stored adjacent to de-identified output. Must move to `data/keyvault/` in Phase 2. |
| No query-time PHI gate | High | LLM receives unscanned user questions and evidence. Must add in Phase 3. |
| No Presidio | Medium | De-id relies solely on regex. Presidio required as supporting layer in Phase 3. |
| `config.py` fallback version | Low | Falls back to `"0.3.0"` on import error. Stale but harmless. |
| No `pip-audit` | Medium | No dependency vulnerability scanning. Must add in Phase 10. |
| API keys in env vars | Info | OpenAI/Anthropic/Google keys via `os.environ.get()`. Expected pattern. Server-side only is enforced. |

---

## 7. Garbage Collection & Retention (Post-Implementation Step 4)

Added in stabilization phase. Makefile targets for data-zone-aware GC:

| Target | Behavior | Safety |
|---|---|---|
| `make gc` | Wipe sessions + rotate logs (safe default) | Non-destructive to pipeline artifacts |
| `make gc-sessions` | Wipe `data/session_tmp/` | Always safe — ephemeral by design |
| `make gc-indexes` | Remove FAISS indexes in `data/index/` | Confirmation required; needs `make build-index` to rebuild |
| `make gc-clean` | Remove clean JSONL, variable registry, audit artifacts | Confirmation required; needs `make sanitize && make build-registry` |
| `make gc-logs` | Remove log files older than 7 days | Safe — retains recent logs |

**Retention rules:**
- `tests/fixtures/` is **never** touched by any GC target
- Active baseline artifacts require explicit confirmation before removal
- `data/session_tmp/` cleanup is automatic and deterministic

---

## 8. Artifact Versioning (Post-Implementation Step 5)

Single source of truth: `scripts/artifact_versions.py`.

| Artifact | Version key | Current value |
|---|---|---|
| Clean JSONL schema | `clean_jsonl_schema` | `1.0.0` |
| Variable registry schema | `variable_registry_schema` | `1.0.0` |
| Chunking strategy | `chunking_strategy` | `1.0.0` |
| Embedding model | `embedding_model` | `BAAI/bge-m3` |
| FAISS index format | `faiss_index_format` | `1.0.0` |
| Prompt pack | `prompt_pack` | `1.0.0` |
| API response schema | `api_response_schema` | `1.0.0` |

FAISS indexer now writes `version_manifest.json` alongside each index build
so artifacts are self-documenting.

**Rule:** Bump the version constant when the corresponding schema, strategy,
model, or format changes. Rebuild affected artifacts after any bump.

---

## 9. Evaluation & Regression Coverage (Post-Implementation Step 6)

Added 88 new tests across 3 files to strengthen evaluation per §6 requirements.

### `tests/variables/test_variable_edge_cases.py` (40 tests)

| Category | Tests | Coverage |
|---|---|---|
| Ambiguous variable names | 11 | AGE vs STAGE/TRIAGE/DOSAGE, SEX substrings, HR vs hours, numeric suffix VISIT1 vs VISIT10, hyphenated/underscored vars, overlapping names |
| Dictionary-only variables | 3 | Warnings, MatchedVariable flags, registry builder integration |
| Dataset + PDF missing dictionary | 2 | Warnings, matched variable output |
| Dictionary + PDF missing dataset | 2 | Warnings, matched variable output |
| Dataset-only variables | 2 | Warnings, matched variable output |
| All 8 flag combos (parametric) | 16 | Exact warning strings + best_case flag for every combination |
| Determinism | 4 | Same input → same output, evidence order independence, registry builder determinism |

### `tests/security/test_prompt_injection.py` (36 tests)

| Category | Tests | Coverage |
|---|---|---|
| Prompt injection in evidence | 7 | Classic, JSON, system override, role-play, unicode, markdown, SQL injection payloads |
| Registry builder vs injection | 2 | PDF text injection, dictionary label injection |
| Malicious LLM responses | 3 | Extra variables, nested JSON, HTML injection |
| PHI leakage attempts | 14 | Adversarial patterns, empty inputs, boundary cases, mixed safe/toxic chunks |
| Full pipeline PHI blocking | 2 | PHI in question, PHI in evidence |
| JSON parsing edge cases | 6 | Valid, fenced, no-lang, invalid, empty, partial |

### `tests/api/test_suggestion_validation.py` (12 tests)

| Category | Tests | Coverage |
|---|---|---|
| Suggestion validation | 5 | Valid kept, hallucinated vars stripped, all-fake dropped, multiple mixed, empty list |
| Pipeline warning generation | 7 | Best-case (no warning), missing PDF, missing dictionary, missing dataset, dict-only (multiple), hallucinated variable warning, insufficient evidence |

**Total test count:** 591 (503 existing + 88 new). All pass.

---

## 10. Next Steps

1. ~~**Step 7:** Prepare release candidates (RC1: local mode, RC2: HPC mode).~~ ✅ Done — `v0.12.0-rc1` tagged, `docs/release_rc1.md` created.
2. ~~**Step 8:** Update operational documentation (pipeline run, artifact rebuild, cleanup, security verification).~~ ✅ Done — `docs/operations.md` created.
3. ~~**Step 9:** Run a focused security review (raw path controls, keyvault isolation, API logging, prompt integrity, dependency scan).~~ ✅ Done — `docs/security_review.md` created; 2 code fixes applied.
4. ~~**Step 10:** Final release and handoff.~~ ✅ Done — `docs/release_final.md` created; `v0.12.0` tagged.
5. **RC2:** HPC mode validation (Singularity, SLURM, vLLM backend).
