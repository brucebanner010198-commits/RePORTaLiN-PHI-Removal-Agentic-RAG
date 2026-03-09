# Release Candidate 1 — RePORTaLiN v0.12.0-rc1 (Local Mode)

> Generated 2026-03-09. Tag: `v0.12.0-rc1`

---

## 1. Scope

RC1 covers **local mode only** (§1A of `main.instructions.md`).
HPC mode (§1B) is deferred to RC2.

### What RC1 includes

| Component | Status |
|---|---|
| Trio → RAW JSONL extraction (Excel, PDF, Dictionary) | ✅ Working |
| Offline PHI sanitization (dataset → clean JSONL) | ✅ Working |
| Variable registry build (deterministic) | ✅ Working |
| FAISS index build (clean-only, hard guardrails) | ✅ Working |
| FastAPI service (`/query`, `/variables/search`, `/variables/{name}`, `/health`) | ✅ Working |
| Streamlit UI (Chat, Variables, Analyst Dashboard) | ✅ Working |
| LLM integration via OpenAI adapter (server-side only) | ✅ Working |
| PHI gate — offline (sanitization) | ✅ Tested |
| PHI gate — online (query-time, question + evidence) | ✅ Tested |
| Variable warning policy (all 7 presence combos) | ✅ Tested |
| Plot/table suggestion validation against registry | ✅ Tested |
| Prompt injection / malicious LLM response hardening | ✅ Tested |
| Extractor regression tests (golden output diffing) | ✅ Locked |
| Artifact versioning (`scripts/artifact_versions.py`) | ✅ Implemented |
| Garbage collection (`make gc`, `make gc-*`) | ✅ Implemented |

### What RC1 does NOT include

| Component | Status | Target |
|---|---|---|
| HPC deployment (Singularity/SLURM) | Not validated | RC2 |
| vLLM backend integration testing | Not validated | RC2 |
| Full Indo-VAP data run (artifacts) | Not yet captured | RC2 |
| `pip-audit` CI gate | Makefile target exists | RC2 |

---

## 2. Local Mode Run Flow

### 2A. Full pipeline (one command)

```bash
make pipeline
# Expands to: uv run python main.py --pipeline
# Steps: Extract → Sanitize → Registry → Index
```

### 2B. Individual steps

```bash
make run                    # Steps 0+1: dictionary + Excel extraction
make extract-pdfs           # Step 1b: PDF extraction
make sanitize               # Step 3: offline PHI sanitization
make build-registry         # Step 4: variable registry
make build-index            # Step 5: FAISS index
```

### 2C. Serve

```bash
make serve                  # FastAPI on http://localhost:8000
make app                    # Streamlit on http://localhost:8501
```

### 2D. Test

```bash
make test                   # pytest (591 tests)
make lint                   # ruff + black check
make audit                  # pip-audit
```

### 2E. Garbage collection

```bash
make gc                     # All GC targets
make gc-sessions            # Wipe data/session_tmp/
make gc-indexes             # Wipe data/index/
make gc-clean               # Wipe data/clean/
make gc-logs                # Wipe .logs/
```

---

## 3. Environment Requirements

| Requirement | Value |
|---|---|
| Python | 3.11+ (3.13 recommended) |
| Package manager | `uv` (required) |
| OS | macOS / Linux |
| `OPENAI_API_KEY` | Required for LLM generation |
| `LLM_PROVIDER` | `openai` (default in `config/config.yaml`) |

### Install

```bash
uv sync --all-groups
```

---

## 4. Test Coverage Summary

| Category | Tests | File |
|---|---|---|
| Extractor regression (golden diffing) | varies | `tests/test_extractor_regression.py` |
| E2E pipeline (registry, index, retrieval, query) | varies | `tests/test_pipeline_e2e.py` |
| Variable edge cases (ambiguous names, presence combos, determinism) | 40 | `tests/variables/test_variable_edge_cases.py` |
| Prompt injection & PHI leakage | 36 | `tests/security/test_prompt_injection.py` |
| Suggestion validation (plot/table, warnings) | 12 | `tests/api/test_suggestion_validation.py` |
| **Total** | **591** | All pass |

---

## 5. Security Invariants (Verified by Tests)

| Invariant | Enforcement |
|---|---|
| Raw data never reaches LLM | `zone_guard.py` + `assert_clean_zone()` in chunker/indexer |
| PHI gate blocks unsafe queries | `phi_gate.py` regex + optional Presidio |
| PHI gate blocks unsafe evidence | Same gate applied to retrieved chunks |
| Keyvault isolated from Q&A path | Never imported by API/query modules |
| Logs contain no raw text | Logging system logs IDs/hashes/counters only |
| LLM-hallucinated variables stripped | `_validate_variables()` in query pipeline |
| Variable warnings computed in code, not by LLM | `_compute_warnings()` in variable_matcher |

---

## 6. Known Deviations from Instructions

| Item | Instruction | Actual | Severity |
|---|---|---|---|
| PDF parser | PyMuPDF (fitz) | pypdf + pdfplumber | Low (working) |
| Legacy de-id crypto | AES-GCM | Fernet in `deidentify.py` | Medium (keyvault uses AES-GCM) |
| Repo layout | `packages/` | `scripts/` | Low (§5: "do not reshuffle") |

---

## 7. Artifact Versions (at RC1)

Source of truth: `scripts/artifact_versions.py`

| Artifact | Version |
|---|---|
| `clean_jsonl_schema` | `1.0.0` |
| `variable_registry_schema` | `1.0.0` |
| `chunking_strategy` | `1.0.0` |
| `embedding_model` | `BAAI/bge-m3` |
| `faiss_index_format` | `1.0.0` |
| `prompt_pack` | `1.0.0` |
| `api_response_schema` | `1.0.0` |

---

## 8. Stabilization History (Steps 1–7)

| Step | Description | Commit Range |
|---|---|---|
| 1 | Freeze baseline (v0.11.0-baseline tag) | `8f878ec` |
| 2 | Full E2E verification (503/503 → 591/591) | `8f878ec` |
| 3 | Cleanup: 13 files, 2 dirs, dead deps/config | `ba07c20..1037978` |
| 4 | GC targets in Makefile, retention rules | `93ce27e` |
| 5 | Artifact versioning registry | `68c152b` |
| 6 | +88 tests (edge cases, injection, suggestions) | `5053d0f..2af19b7` |
| 7 | Version bump 0.12.0, app/main.py fix, RC1 doc | `cbc2a68` → this commit |

---

## 9. Next Steps (Post-RC1)

- [x] **Step 8:** Update operational docs (pipeline, rebuild, cleanup, security verification)
- [x] **Step 9:** Focused security review (path controls, keyvault isolation, API logging, prompt integrity, dep scan)
- [x] **Step 10:** Final release + handoff
- [ ] **RC2:** HPC mode validation (Singularity, SLURM, vLLM backend)
