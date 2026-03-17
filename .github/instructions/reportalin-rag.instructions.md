---
applyTo: '**'
---
# RePORTaLiN Active Instructions — Remaining-Work Completion Plan

> **Last updated:** 2026-03-17 — Phase 10 complete. All 18 embedder tests pass.
> **Version:** 0.14.0-dev (Phase 10 done; next: Phase 11 retrieval pipeline)

---

## 0. System Identity (immutable)

RePORTaLiN is a **single-study, privacy-first, local-first, study-specific RAG system** for one already-existing study under `data/raw/{STUDY_NAME}/`.

The system provides: extraction → sanitization → clean Trio → variable registry → study schema → chunking → embeddings → vector DB → retrieval → grounding → deterministic warnings.

The user provides the LLM provider / API key / local provider choice.

**Do not reintroduce:** upload flow, merge/skip, multi-study logic, HPC as active behavior.

---

## 1. Current Status — Honest Assessment

### The system is NOT ready for a real end-to-end run.

The extraction, sanitization, registry, chunking, and embedding subsystems exist and pass tests, but:

- **Embeddings and FAISS index are implemented and tested.** Phase 10 is complete (18 tests pass).
- **Retrieval raises `NotImplementedError`.** `scripts/rag/evidence_retriever.py` → `retrieve_evidence()` is a stub.
- **The query pipeline cannot produce a real answer.** It depends on retrieval, which does not work.
- **The UI chat path is non-functional.** It calls `/query`, which fails at retrieval.
- **No real end-to-end run has ever been performed.** All "E2E" tests use mocks.

Until Phases 11 and 13 are complete, the product is **incomplete**.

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
| Chunking (clean_chunker, pdf, jsonl_nl) | ✅ Code complete | Tests pass, but never run on real study data |
| LLM adapter layer (6 providers) | ✅ Code complete | Unit tests pass with mocks; never called a real LLM |
| Prompt pack | ✅ Code complete | Unit tests pass |
| Query pipeline (9-step) | ⚠️ Scaffolding | Tests pass with mocks; real run fails at retrieval |
| FastAPI endpoints | ⚠️ Scaffolding | HTTP tests pass; `/query` fails on real call |
| **Embeddings** | ✅ Complete | 18 tests pass; `scripts/vector_db/embedder.py` |
| **Vector DB / index** | ✅ Complete | FAISS IndexFlatIP; persist/load round-trip tested |
| **Retrieval** | ❌ Stub only | `retrieve_evidence()` raises `NotImplementedError` |
| **UI chat (retrieval-backed)** | ❌ Non-functional | Calls `/query` which fails at retrieval |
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

### Remaining Phases (critical path)

| Phase | Description | Status |
|---|---|---|
| **10** | Embeddings + study-specific vector DB | ✅ Complete (18 tests) |
| **11** | Retrieval pipeline + pluggable LLM wiring | ❌ Not started |
| **12** | UI wiring (if needed for retrieval-backed chat) | ❌ Blocked on 11 |
| **13** | Local production-style validation | ❌ Blocked on 11 |

### Future Phases (out of current scope)

| Phase | Description | Status |
|---|---|---|
| 14 | HPC / Singularity deployment | 🔮 Future only |
| 15 | Multi-study generalization | 🔮 Future only |

---

## 4. Exact Remaining Implementation Path

### Phase 10 — Embeddings and Study-Specific Vector DB ✅ COMPLETE

**Goal:** Turn `output/{STUDY}/chunks/chunks.jsonl` into a queryable vector index.

**Delivered:**
1. Embedding model: `sentence-transformers/all-MiniLM-L6-v2` (384-dim, local, no API key).
2. Dependencies `sentence-transformers` and `faiss-cpu` added to `pyproject.toml`.
3. `scripts/vector_db/embedder.py` — full implementation:
   - `load_chunks_jsonl()` — loads chunks with zone guard enforcement.
   - `embed_chunks()` — generates embeddings via SentenceTransformer.
   - `build_faiss_index()` — builds IndexFlatIP with chunk metadata.
   - `persist_index()` / `load_faiss_index()` — round-trip persistence.
   - `build_and_persist_index()` — end-to-end convenience function.
4. `--build-index` step wired in `main.py` (Step 6, after chunking).
5. `make build-index` target in Makefile.
6. Zone guards: `assert_not_raw()` and `assert_not_keyvault()` on all paths.
7. 18 tests in `tests/vector_db/test_embedder.py` — all pass.

**Success criteria — all met:**
- ✅ `output/{STUDY}/index/faiss.index` exists and is loadable (tested).
- ✅ `output/{STUDY}/index/chunk_map.json` maps vector IDs → chunk metadata (tested).
- ✅ Index contains only clean-zone data (verified by zone guard tests).
- ✅ Unit tests pass: index build, index load, basic similarity search, zone guards.

### Phase 11 — Retrieval Pipeline and Pluggable LLM Interface

**Goal:** Wire real retrieval into the query pipeline so `/query` returns real answers.

**Tasks:**
1. Implement `scripts/rag/evidence_retriever.py` → `retrieve_evidence()`:
   - Load FAISS index from `output/{STUDY}/index/`.
   - Embed the user query using the same model.
   - Return top-k chunks with scores.
   - Apply zone guard checks on all returned paths.
2. Wire retrieval into `scripts/api/query_pipeline.py` Step 2 (replace mock/stub).
3. Verify prompt pack receives only clean retrieved context + allowed variables.
4. Verify the full 9-step pipeline works with a real LLM provider (at minimum: `llamacpp` with the bundled `models/qwen2-0_5b-instruct-q4_k_m.gguf`).
5. Verify deterministic warnings and citation validation work on real retrieval output.

**Success criteria:**
- `retrieve_evidence(query)` returns real chunks from the FAISS index.
- `/query` endpoint returns a real, grounded answer.
- PHI gate blocks PHI in query and in evidence.
- Hallucinated variables are stripped.
- Citations reference valid chunk IDs.
- Integration tests pass with real (not mocked) retrieval.

### Phase 12 — UI Wiring (conditional)

**Goal:** Ensure the Streamlit chat page works with the real retrieval-backed API.

**Tasks:**
1. Verify `app/pages/chat_page.py` correctly displays answers from `/query`.
2. Verify variable warnings and citations render correctly.
3. If any UI changes are needed, make them minimal.

**Success criteria:**
- User can type a question in the Streamlit UI and receive a grounded answer.
- Warnings and citations are visible.

### Phase 13 — Local Production-Style Validation

**Goal:** Prove the entire system works in a real local run, not just in tests.

**Tasks:**
1. Run `make pipeline` on the real Indo-VAP study data → confirm all artifacts are produced.
2. Run `make index` → confirm FAISS index is built from real chunks.
3. Start the FastAPI server → submit a real query → confirm grounded answer.
4. Start the Streamlit UI → submit a real query → confirm grounded answer in the browser.
5. Verify: no PHI leaks, no raw-zone access, no hallucinated variables, correct citations.
6. Document the exact commands and expected output in `docs/local_run_guide.md`.

**Success criteria:**
- One-command pipeline: `make pipeline && make index` produces all artifacts.
- One-command server: `make serve` starts API + optionally UI.
- A real query returns a real, correct, grounded answer.
- All security invariants hold.
- All existing tests still pass.

---

## 5. One-Command Run Requirement

The system is **not complete** until:

```
make pipeline   # extract → sanitize → registry → chunk
make index      # embed → build FAISS index
make serve      # start FastAPI (+ optionally Streamlit)
```

can execute the full current-scope path correctly on the real Indo-VAP study.

If changes to the Makefile or orchestration are needed, they must be reviewed and approved before implementation.

---

## 6. Production-Readiness Gate

"Production-ready" means **all** of the following are true:

- [ ] `make pipeline` completes on real study data without errors.
- [ ] `make index` builds a queryable FAISS index from real chunks.
- [ ] `make serve` starts the API server.
- [ ] `/query` returns grounded answers from real retrieved evidence.
- [ ] PHI gate blocks PHI in queries and evidence.
- [ ] Zone guards prevent raw/keyvault access at query time.
- [ ] Variable warnings are deterministic and correct.
- [ ] Citations reference valid chunk IDs from real evidence.
- [ ] User-selected LLM provider works (at minimum: llamacpp with bundled model).
- [ ] Streamlit UI displays answers, warnings, and citations correctly.
- [ ] All existing tests pass (479+).
- [ ] New integration tests pass with real (not mocked) retrieval.
- [ ] Docs match reality — no false "Working" claims.
- [ ] No future-scope behavior is presented as current.

---

## 7. Operating Rules for Implementation

### Honesty rules
- Do not claim the system is ready if embeddings, vector DB, or retrieval are missing.
- Do not mark planned phases as complete.
- Name exact files, modules, and missing paths — no vague language.
- Keep single-study local scope separate from future generalization / HPC.

### Implementation rules
- Implement one phase at a time: 10 → 11 → 12 → 13.
- After each phase, run the full test suite and report results.
- After each phase, update this file and `docs/gap_analysis.md` with the new status.
- Do not start the next phase until the current phase's success criteria are met.

### Strict prohibitions
- Do not reintroduce upload flow, merge/skip, multi-study logic, or HPC as active behavior.
- Do not flatten remaining work into one blob — keep it phased.
- Do not skip validation steps.

---

## 8. Approval Gate

✅ **Plan approved.** Phase 10 is **complete**. Next: **Phase 11** (retrieval pipeline + LLM wiring).

After each phase is complete:
1. Run the full test suite.
2. Update this instructions file with the new status.
3. Commit with a descriptive message.
4. Proceed to the next phase.
