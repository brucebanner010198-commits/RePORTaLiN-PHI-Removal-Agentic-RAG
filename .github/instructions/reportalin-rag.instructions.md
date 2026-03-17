---
applyTo: '**'
---
## Instruction for Copilot: Execute the Approved Remaining-Work Complet| **Documentation** | ✅ Aligned (Phase 12A) | Stale "FAISS removed" claims fixed; docs match reality |on Plan for RePORTaLiN (Single-Study Mode)

Do not re-scope the project.
Do not reintroduce upload flow, merge/skip, multi-study behavior, or HPC as active behavior.
Do not flatten the remaining work into one blob.
Do not claim the system is ready for a real end-to-end run until Phase 13 is complete.

Your only job is to execute the **approved Remaining-Work Completion Plan** exactly as defined below.

---

## RePORTaLiN Active Instructions — Remaining-Work Completion Plan

> **Last updated:** 2026-03-17 — Phase 12B complete. 680 tests passing.
> **Version:** 0.14.0-dev (Phase 10+11+12A+12B done; next: Phase 13)

---

## 0. System Identity (immutable)

RePORTaLiN is a **single-study, privacy-first, local-first, study-specific RAG system** for one already-existing study under `data/raw/{STUDY_NAME}/`.

The system provides:

- extraction
- sanitization
- clean Trio
- variable registry
- study schema
- chunking
- embeddings
- vector DB
- retrieval
- grounding
- deterministic warnings

The user provides:

- the LLM provider
- API key
- or local provider choice

**Do not reintroduce:**
- upload flow
- merge/skip
- multi-study logic
- HPC as active behavior

---

## 1. Current Status — Honest Assessment

### The system is NOT ready for a real end-to-end run.

The extraction, sanitization, registry, chunking, embedding, and retrieval subsystems exist and pass tests, but:

- **Embeddings and FAISS index are implemented and tested.** Phase 10 is complete (18 tests pass).
- **Retrieval pipeline is implemented and tested.** Phase 11 is complete (22 tests pass).
- **llamacpp LLM provider is wired.** Bundled model path defaults to `models/qwen2-0_5b-instruct-q4_k_m.gguf`.
- **The query pipeline can now produce real answers.** All 9 steps have working implementations.
- **No real end-to-end run has ever been performed.** All “E2E” tests use mocks.
- **Documentation is stale.** 21+ files still say “FAISS removed in v0.12” when FAISS was re-added in Phase 10. URLs still point to placeholder repos.

Until Phase 13 is complete, the product has **not been validated on real data**.

---

## 2. Subsystem Status Classification

| Subsystem | Status | Evidence |
|---|---|---|
| Dictionary extraction | ✅ Complete, proven | Golden-match tests pass; real output exists |
| Excel dataset extraction | ✅ Complete, proven | Golden-match tests pass; real output exists |
| PDF extraction | ✅ Complete, proven | Golden-match tests pass; real output exists |
| PHI sanitization | ✅ Complete, proven | Tests pass; audit report generated |
| PHI gate (query-time) | ✅ Complete, proven | 8+ tests pass |
| Zone guards | ✅ Complete, proven | 10+ tests pass |
| Variable registry builder | ✅ Complete, proven | 15+ tests pass |
| Variable matcher | ✅ Complete, proven | 20+ tests pass |
| Form schema builder | ✅ Complete, proven | 8 tests pass |
| Keyvault (AES-GCM) | ✅ Complete, proven | Round-trip tests pass |
| Chunking (`clean_chunker`, `pdf`, `jsonl_nl`) | ✅ Code complete | Tests pass, but never run on real study data |
| LLM adapter layer (7 providers) | ✅ Code complete | Unit tests pass with mocks; never called a real LLM |
| Prompt pack | ✅ Code complete | Unit tests pass |
| Query pipeline (9-step) | ✅ Complete | All 9 steps implemented; tests pass with mocks |
| FastAPI endpoints | ✅ Complete | HTTP tests pass; `/query` wired to real retrieval |
| **Embeddings** | ✅ Complete | 18 tests pass; `scripts/vector_db/embedder.py` |
| **Vector DB / index** | ✅ Complete | FAISS `IndexFlatIP`; persist/load round-trip tested |
| **Retrieval** | ✅ Complete | 22 tests pass; `scripts/rag/evidence_retriever.py` |
| **LLM wiring (llamacpp)** | ✅ Complete | Bundled GGUF model; added to `_BUILDERS` |
| **Documentation** | ❌ Stale | 21+ files have false “FAISS removed” claims; URLs broken |
| **UI chat (retrieval-backed)** | ✅ Wired (Phase 12B) | URLs fixed, study_id wired to config, placeholder removed |
| **End-to-end local validation** | ❌ Not started | No real run has been performed |

---

## 3. Phase Model — Corrected

### Completed Phases

| Phase | Description | Status |
|---|---|---|
| 0 | Single-study architecture rewrite | ✅ Done |
| 1 | Baseline validation | ✅ Done |
| 2 | Dictionary extraction | ✅ Done |
| 3 | PDF extraction | ✅ Done |
| 4 | Dataset extraction to secure temp workspace | ✅ Done |
| 5 | PHI sanitization + keyvault | ✅ Done |
| 6 | Final clean Trio assembly | ✅ Done |
| 7 | Variable registry + study schema | ✅ Done |
| 8 | Chunking | ✅ Code done (unproven on real data) |
| 9 | Login + clean UI | ✅ Done (chat is non-functional) |
| 10 | Embeddings + study-specific vector DB | ✅ Complete (18 tests) |
| 11 | Retrieval pipeline + pluggable LLM wiring | ✅ Complete (22 tests) |
| 12A | Documentation & stale-reference cleanup | ✅ Complete |
| 12B | UI wiring + minor code fixes | ✅ Complete |

### Remaining Phases (critical path)

| Phase | Description | Status |
|---|---|---|
| **13** | Local production-style validation | ❌ Not started |

### Future Phases (out of current scope)

| Phase | Description | Status |
|---|---|---|
| 14 | HPC / Singularity deployment | 🔮 Future only |
| 15 | Multi-study generalization | 🔮 Future only |

---

## 4. Exact Remaining Implementation Path

---

### Phase 12A — Documentation & Stale-Reference Cleanup ✅ COMPLETE

**Goal:** Remove all false “FAISS removed in v0.12” claims, fix broken URLs, and align docs with the current architecture.

**Problem:** 21+ files across source code, docs, tests, and config still state that FAISS/sentence-transformers were removed. This contradicts the code and violates the rule: **Docs must match reality.**

Phase 12A is divided into 4 sub-steps. Complete each sub-step, then run tests.

#### Sub-step 12A.1 — Source code docstrings & comments

Update these stale references:

| # | File | Current | Replacement |
|---|---|---|---|
| 1 | `config.py` | “FAISS, sentence-transformers, and BM25 were removed in v0.12...” | “FAISS and sentence-transformers were re-added in v0.13 (Phase 10)...” |
| 2 | `main.py` | “FAISS/embedding backend removed in v0.12...” | “Step 6 embeds chunks and builds a FAISS IndexFlatIP index...” |
| 3 | `config/config.yaml` | “Embedding/FAISS/BM25 configuration removed in v0.12.” | “Embedding config is in `config.py`; FAISS re-added in v0.13...” |
| 4 | `README.md` | “FAISS... were removed in v0.12...” | “FAISS and sentence-transformers were re-integrated in v0.13...” |

#### Sub-step 12A.2 — Test file docstrings

Update stale test comments/docstrings:

| # | File | Current | Replacement |
|---|---|---|---|
| 1 | `tests/api/test_query_pipeline.py` | “Retrieve evidence (mocked — FAISS removed in v0.12)” | “Retrieve evidence (mocked — real retriever in `scripts/rag/evidence_retriever.py`)” |
| 2 | `tests/test_pipeline_e2e.py` | “FAISS and sentence-transformers were removed...” | “FAISS and sentence-transformers were re-added in v0.13...” |
| 3 | `tests/test_pipeline_e2e.py` | “FAISS was removed in v0.12.” | “Retrieval is mocked here; see retriever tests for real retriever coverage.” |

#### Sub-step 12A.3 — Sphinx documentation

Update stale Sphinx files:

- `docs/sphinx/user_guide/overview.rst`
- `docs/sphinx/user_guide/quickstart.rst`
- `docs/sphinx/user_guide/configuration.rst`
- `docs/sphinx/user_guide/faq.rst`
- `docs/sphinx/developer_guide/architecture.rst`
- `docs/sphinx/developer_guide/api_reference.rst`

Replace all false “removed” and `NotImplementedError` claims with the current FAISS-backed architecture.

#### Sub-step 12A.4 — Markdown docs & workspace audit

Update:

- `docs/operations.md`
- `docs/workspace_audit.md`

Do **not** modify:
- `docs/baseline_freeze.md`
- `docs/release_rc1.md`
- `docs/release_final.md`

Those are historical and must remain historically accurate.

#### Success criteria for 12A

- [x] Zero grep hits for `removed in v0.12` outside historical frozen/release docs.
- [x] Zero grep hits for `NotImplementedError` in user-facing docs where no longer true.
- [x] All 680 tests still pass.
- [ ] Commit message:
  - `docs: remove stale "FAISS removed in v0.12" references — align docs with Phase 10+11`

---

### Phase 12B — UI Fixes & Minor Code Cleanup ✅ COMPLETE

**Goal:** Fix broken URLs, placeholder images, and minor code issues found during workspace analysis.

Phase 12B is divided into 4 sub-steps.

#### Sub-step 12B.1 — Fix placeholder/broken URLs

Update these:

| # | File | Current | Replacement |
|---|---|---|---|
| 1 | `README.md` | `https://github.com/yourusername/RePORTaLiN` | `https://github.com/solomonsjoseph/RePORTaLiN-RAG` |
| 2 | `app/main.py` | `https://github.com/your-org/RePORTaLiN` | `https://github.com/solomonsjoseph/RePORTaLiN-RAG` |
| 3 | `app/main.py` | `via.placeholder.com/...` image | replace with `st.markdown("## 🔬 RePORTaLiN")` |
| 4 | `pyproject.toml` | `your-org/reportalin` URLs | real repo URL |

#### Sub-step 12B.2 — Fix chat page study_id

Update:

- `app/pages/chat_page.py`

Replace:

- hardcoded `"default"`

with:

- `config.STUDY_NAME` as the default study id

#### Sub-step 12B.3 — Cache SentenceTransformer in retriever

Update:

- `scripts/rag/evidence_retriever.py`

Fix:

- `_embed_query()` currently reinstantiates `SentenceTransformer` per query

Use:

- `functools.lru_cache` or equivalent singleton caching on model name

#### Sub-step 12B.4 — Update `make verify`

Update:

- `Makefile`

Ensure the verification target checks for:

- `scripts/vector_db/embedder.py`
- `scripts/rag/evidence_retriever.py`

and any other current retrieval/index path files required by the real architecture.

#### Success criteria for 12B

- [x] Zero grep hits for `your-org` or `yourusername`
- [x] Zero grep hits for `via.placeholder.com`
- [x] `chat_page.py` uses real study name, not `"default"`
- [x] `_embed_query()` does not rebuild `SentenceTransformer` on every call
- [x] `make verify` checks embedder + retriever files
- [x] All 680 tests still pass
- [ ] Commit message:
  - `fix: broken URLs, placeholder images, chat study_id, retriever model caching`

---

### Phase 13 — Local Production-Style Validation ❌ NOT STARTED

**Goal:** Prove the entire system works in a real local run, not just in tests.

Phase 13 is divided into 5 sub-steps.

#### Sub-step 13.1 — Pipeline run on real data

Run:

- `make pipeline`

Confirm all artifacts are produced from real Indo-VAP data:

- `output/Indo-VAP/clean/jsonl/data_dictionary_mappings/*.jsonl`
- `output/Indo-VAP/clean/jsonl/datasets/cleaned/*.jsonl`
- `output/Indo-VAP/clean/jsonl/pdf_extractions/*.jsonl`
- `output/Indo-VAP/clean/audit/phi_report.json`
- `output/Indo-VAP/clean/variables/variables.jsonl`
- `output/Indo-VAP/chunks/chunks.jsonl`

Fix any pipeline errors encountered.

#### Sub-step 13.2 — FAISS index build on real chunks

Run:

- `make build-index`

Confirm:

- `output/Indo-VAP/index/faiss.index` exists and loads
- `output/Indo-VAP/index/chunk_map.json` exists
- index vector count matches chunk count

Fix any indexing errors encountered.

#### Sub-step 13.3 — FastAPI server + real query

Run:

- `make serve`

Submit a real query via `curl` or `httpx`.

Confirm:

- grounded answer
- valid citations
- correct variable warnings

Also verify:

- PHI gate blocks a PHI-containing query

Fix any API/runtime issues encountered.

#### Sub-step 13.4 — Streamlit UI validation

Run:

- `make app`

Confirm:

- login works
- user can chat
- answer renders with citations and warnings

If UI fixes are needed, keep them minimal and current-scope only.

#### Sub-step 13.5 — Documentation and final commit

Create:

- `docs/local_run_guide.md`

This must document:
- exact commands
- expected outputs
- expected artifact paths
- expected successful checkpoints

Then:
- run the full test suite
- update this instructions file and `docs/gap_analysis.md`
- commit Phase 13 completion

#### Success criteria for Phase 13

- [ ] `make pipeline && make build-index` works on real study data
- [ ] `make serve` starts the API
- [ ] `/query` returns grounded answers from real retrieved evidence
- [ ] PHI gate blocks PHI in queries and evidence
- [ ] Zone guards prevent raw/keyvault access at query time
- [ ] Variable warnings are deterministic and correct
- [ ] Citations reference valid chunk IDs from real evidence
- [ ] llamacpp with bundled model produces a real answer
- [ ] Streamlit UI displays answers, warnings, and citations correctly
- [ ] All 680+ tests pass
- [ ] `docs/local_run_guide.md` exists and is accurate

---

## 5. One-Command Run Requirement

The system is **not complete** until these commands work correctly on the real Indo-VAP study:

```bash
make pipeline
make build-index
make serve
