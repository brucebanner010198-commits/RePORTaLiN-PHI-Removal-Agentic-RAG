# Workspace Audit — RePORTaLiN Local Baseline (Single-Study Mode)

**Generated:** 2026-03-09 | **Updated:** 2026-03-17 (Post audit + plan approval)
**Test suite:** 680 passed / 0 failed
**Study:** Indo-VAP (single active study, auto-detected from `data/raw/Indo-VAP/`)
**Architecture:** Single-study mode — one fixed study, user provides LLM
**System status:** ⚠️ **NOT ready for end-to-end run** — embeddings and retrieval are implemented and tested, but no real end-to-end run has been performed yet (Phase 13 pending).

---

## 1. Entry Points

| Entry Point | File | Purpose | Status |
|---|---|---|---|
| Pipeline CLI | `main.py` | Extract → Sanitize → Registry → Chunk | ✅ Working |
| FastAPI server | `scripts/api/app.py` | Q&A + variable endpoints | ✅ Working (retrieval wired) |
| Streamlit UI | `app/main.py` | Web interface (calls API only) | ⚠️ Chat untested with real retrieval |
| PDF extractor | `scripts/extract_pdf_data.py` | Annotated PDF → JSONL | ✅ Working |
| Dictionary loader | `scripts/load_dictionary.py` | Data dictionary → JSONL | ✅ Working |
| Dataset extractor | `scripts/extract_data.py` | Excel datasets → JSONL | ✅ Working |

## 2. Pipeline Execution Flow

```
make pipeline  →  python main.py --pipeline
  ├── Step 0: load_dictionary → output/{STUDY}/clean/jsonl/data_dictionary_mappings/{table}/*.jsonl
  ├── Step 1: extract_excel_to_jsonl → output/Indo-VAP/datasets/original/*.jsonl + cleaned/*.jsonl
  ├── Step 1b: extract_pdfs_to_jsonl → output/Indo-VAP/pdf_extractions/*.jsonl (flat)
  ├── Step 3: sanitize_raw_jsonl → output/Indo-VAP/clean/jsonl/datasets/cleaned/*.jsonl
  │                                  output/Indo-VAP/clean/jsonl/pdf_extractions/*.jsonl (forwarded)
  │                                  output/Indo-VAP/clean/audit/phi_report.json
  │                                  output/Indo-VAP/keyvault/phi_mapping.enc
  ├── Step 4: build_variable_registry → output/Indo-VAP/clean/variables/variables.jsonl
  ├── Step 4b: build_form_schemas → output/Indo-VAP/clean/variables/form_schemas/*.schema.json
  └── Step 5: chunk_trio → output/Indo-VAP/chunks/chunks.jsonl
      ┊
      ╰── Step 6: build_index → output/Indo-VAP/index/faiss.index  ✅ Implemented (Phase 10)
```

## 3. Data Zones (enforced by `scripts/security/zone_guard.py`)

| Zone | Path | Contents | LLM Access |
|---|---|---|---|
| Raw Vault | `data/raw/` | Raw Trio files (PHI) | **FORBIDDEN** |
| Output | `output/` | Extraction outputs + all processed artifacts | Never read raw at query |
| Clean Zone | `output/{STUDY}/clean/jsonl/` | Sanitized dataset + forwarded PDF/dict | Read at index/query |
| Variables | `output/{STUDY}/clean/variables/` | Registry + form schemas | Read at query time |
| Audit | `output/{STUDY}/clean/audit/` | PHI sanitization report | Not accessed at query |
| Chunks | `output/{STUDY}/chunks/` | Chunked JSONL for indexing | Read at index time |
| Index Zone | `output/{STUDY}/index/` | FAISS index | Read at query time — ✅ Implemented (Phase 10) |
| Key Vault | `output/{STUDY}/keyvault/` | Encrypted PHI mappings | **FORBIDDEN** |
| Session tmp | `output/session_tmp/` | Ephemeral | Wipeable |

## 4. Security Invariants (enforced in code)

1. **`zone_guard.assert_not_raw()`** — evidence retriever hard-fails on raw paths
2. **`zone_guard.assert_not_keyvault()`** — evidence retriever hard-fails on keyvault paths
3. **`phi_gate.phi_gate_check()`** — scans user question (Step 1) and evidence chunks (Step 3)
4. **`phi_sanitizer.sanitize_raw_jsonl()`** — offline, only transforms `source_type == "dataset"` records
5. **Prompt pack** — LLM receives only: EVIDENCE block + ALLOWED_VARIABLES + question

## 5. Query Pipeline Steps

`scripts/api/query_pipeline.py` implements exactly:

1. PHI gate on user question
2. **Retrieve evidence chunks** ← ✅ FAISS-backed retrieval via `scripts/rag/evidence_retriever.py` (Phase 11 complete)
3. PHI gate on evidence chunks
4. Compute ALLOWED_VARIABLES from registry + evidence (exact match)
5. Call LLM using prompt pack (system + user prompt)
6. Parse JSON result
7. Validate variables_used against ALLOWED_VARIABLES (strip hallucinated)
8. Compute variable warnings deterministically (code, not LLM)
9. Return response

> **Note:** All 9 steps are code-complete and tested.
> Step 2 uses the FAISS-backed retriever in `scripts/rag/evidence_retriever.py`
> (Phase 10 built the index, Phase 11 wired the retriever).

## 6. Variable Warning Policy

`scripts/variables/variable_matcher.py`:

- **No warning** only if `in_dictionary AND in_dataset AND in_pdf`
- Otherwise always warn with exact missing sources

## 7. LLM Integration

- Provider: `LLM_PROVIDER` env var (default: llamacpp)
- Local mode: uses bundled `models/qwen2-0_5b-instruct-q4_k_m.gguf`
- Adapter factory: `scripts/llm/adapter_factory.py`
- Sync wrapper: `scripts/llm/sync_adapter.py`
- Prompt pack: `scripts/llm/prompt_pack.py`
- Echo fallback if LLM unavailable

> **Note:** All LLM adapters are code-complete and tested with mocks.
> No real LLM call has been verified yet. Phase 13 will validate this.

## 8. Test Summary (680 passing)

| Area | Tests | Real or Mocked? |
|---|---|---|
| Extraction regression | Excel, Dict, PDF golden matches | ✅ Real data |
| PHI sanitization | Sanitizer, keyvault, audit, gate | ✅ Real logic, synthetic data |
| Zone guards | Raw/clean/keyvault enforcement | ✅ Real logic |
| Variable registry | Deterministic build, presence flags | ✅ Real logic, synthetic data |
| Form schema builder | Schema structure, fields, determinism | ✅ Real logic |
| Query pipeline | Full 9-step pipeline | ⚠️ Mocked retrieval + LLM |
| FastAPI endpoints | /query, /variables/search, /health | ⚠️ Mocked retrieval + LLM |
| FAISS/vector_db | Embedder + index + retriever | ✅ 40 tests (Phase 10+11) |
| Security | Prompt injection, RBAC, zone violations | ✅ Real logic |
| UI | Page rendering, API wiring | ⚠️ Mocked API |

## 9. Tracked Files Not Used by Active Pipeline

| File | Status | Action |
|---|---|---|
| `singularity/`, `slurm/` | HPC-only | Defer until Phase 14 (future) |
| `app/pages/chat_interface.py` | Listed in workspace tree | Does not exist on disk — phantom entry |
| `scripts/session/` | Session management | Used by Streamlit |
| `scripts/cache/` | Cache module | Used by Streamlit |

## 10. What Must Happen Next

See `.github/instructions/reportalin-rag.instructions.md` for the approved Remaining-Work Completion Plan:

1. **Phase 10:** Embeddings + study-specific FAISS index — ✅ Complete
2. **Phase 11:** Retrieval pipeline + LLM wiring — ✅ Complete
3. **Phase 12A:** Documentation & stale-reference cleanup — 🔄 In progress
4. **Phase 12B:** UI wiring + minor code fixes
5. **Phase 13:** Local production-style validation
