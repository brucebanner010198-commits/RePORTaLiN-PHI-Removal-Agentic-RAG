# Operational Runbook — RePORTaLiN v0.12.0

> Step 8 deliverable. Updated 2026-03-09.

---

## 1. Prerequisites

| Requirement | Check |
|---|---|
| Python 3.11+ (3.13 recommended) | `python --version` |
| `uv` package manager | `uv --version` |
| Dependencies synced | `uv sync --all-groups` |
| `OPENAI_API_KEY` set | `echo $OPENAI_API_KEY` (required for LLM generation) |
| Trio data in `data/` | At least one study directory with `datasets/`, `annotated_pdfs/`, `data_dictionary/` |

Quick env check:

```bash
make check-env
```

---

## 2. Pipeline Run (Local Mode)

### 2A. Full E2E pipeline (recommended)

```bash
make pipeline
```

This runs `uv run python main.py --pipeline` which executes in strict order:

1. **Step 0 — Dictionary load**: parse `data/{study}/data_dictionary/*.xlsx`
2. **Step 1 — Excel extraction**: Trio → `data/raw/{study}/jsonl/`
3. **Step 1b — PDF extraction**: annotated PDFs → `data/raw/{study}/jsonl/`
4. **Step 3 — PHI sanitization**: raw JSONL → `data/clean/jsonl/{study}/`
5. **Step 4 — Variable registry**: clean JSONL → `data/clean/variables/{study}/variables.jsonl`
6. **Step 5 — FAISS index**: clean chunks → `data/index/{study}/clean.faiss`

### 2B. Individual steps

| Command | What it does | Outputs |
|---|---|---|
| `make run` | Dictionary + Excel extraction | `data/raw/{study}/jsonl/` |
| `make extract-pdfs` | PDF extraction | `data/raw/{study}/jsonl/` (PDF records) |
| `make sanitize` | Offline PHI sanitization | `data/clean/jsonl/{study}/`, `data/clean/audit/` |
| `make build-registry` | Variable registry build | `data/clean/variables/{study}/variables.jsonl` |
| `make build-index` | FAISS index build | `data/index/{study}/clean.faiss`, `version_manifest.json` |

### 2C. Serve

```bash
make serve       # FastAPI → http://localhost:8000  (docs at /docs)
make app         # Streamlit → http://localhost:8501
```

Production (multi-worker):

```bash
make serve-prod  # 4 uvicorn workers
```

Both can run simultaneously (different ports).

---

## 3. Artifact Rebuild

When schemas, embeddings, or chunking strategy change, artifacts must be rebuilt.
Version constants live in `scripts/artifact_versions.py`.

### 3A. Rebuild clean JSONL (after sanitizer or schema change)

```bash
make gc-clean       # remove stale clean artifacts (confirmation required)
make sanitize       # regenerate
make build-registry # regenerate registry from new clean JSONL
make build-index    # regenerate index from new clean JSONL
```

### 3B. Rebuild FAISS index only (after embedding model or chunking change)

```bash
make gc-indexes     # remove stale indexes (confirmation required)
make build-index    # regenerate
```

### 3C. Full rebuild from raw

```bash
make gc-clean && make gc-indexes   # clear downstream artifacts
make pipeline                       # full E2E
```

### 3D. Version manifest

After every `make build-index`, a `version_manifest.json` is written alongside
the FAISS index recording artifact versions, embedding model, and build timestamp.
Inspect it to verify artifact provenance:

```bash
cat data/index/*/version_manifest.json
```

---

## 4. Garbage Collection & Cleanup

### Safe defaults (non-destructive)

```bash
make gc             # sessions + log rotation only
```

### Targeted cleanup

| Command | What it removes | Needs rebuild? |
|---|---|---|
| `make gc-sessions` | `data/session_tmp/` | No |
| `make gc-logs` | `.logs/` files >7 days old | No |
| `make gc-indexes` | `data/index/` | Yes: `make build-index` |
| `make gc-clean` | `data/clean/` (JSONL, variables, audit) | Yes: `make sanitize && make build-registry` |

### Nuclear option

```bash
make nuke           # removes venv, output, logs, cache, tmp, doc builds (confirmation required)
make fresh-start    # nuke + full setup
```

### Retention rules

- `tests/fixtures/` — **never** touched by any GC target
- `data/keyvault/` — **never** touched by GC (encrypted mapping artifacts)
- `data/raw/` — manual cleanup only (source of truth for extraction)
- Active pipeline artifacts — require explicit confirmation before removal

---

## 5. Security Verification

### 5A. PHI Verification Protocol (First-Run, Manual, Authoritative)

> **This is the most critical step. It runs ONCE on first pipeline execution.**

After `make sanitize` produces clean JSONL in `data/clean/jsonl/{study}/`:

1. **The user (you) manually inspects the clean JSONL files** for any PHI leakage.
2. **The agent (Copilot) does NOT scan or re-verify** those files after user approval.
3. If the user identifies PHI leaks, the user reports the **specific type of PHI** leaking
   (e.g., "Aadhaar numbers still present", "patient names in column X").
4. The agent fixes the sanitizer code (`scripts/security/phi_sanitizer.py`) to handle
   the reported PHI type, then re-runs `make sanitize`.
5. The user re-inspects. This cycle repeats until the user explicitly approves.
6. **Once approved, the clean JSONL files are considered PHI-free.** The agent must
   not re-scan, re-verify, or question those files. User approval is final and
   authoritative for that run.

**Files to inspect after `make sanitize`:**

```bash
# List all clean JSONL files
find data/clean/jsonl/ -name '*.jsonl'

# Inspect audit report for sanitization summary
cat data/clean/audit/phi_report.json

# Spot-check dataset records (these are the ones that were de-identified)
head -20 data/clean/jsonl/{study}/*.jsonl
```

**Approval criteria (user decides):**
- No real patient names, IDs, dates of birth, Aadhaar numbers, phone numbers,
  addresses, or any other identifiers in `source_type == "dataset"` records.
- PDF and dictionary records are forwarded as-is (assumed non-PHI per design).

**After approval:** Proceed to registry build, FAISS indexing, and serving.

### 5B. PHI gate (offline — automated)

The sanitizer (`scripts/security/phi_sanitizer.py`) de-identifies `source_type == "dataset"` records only.
PDF and dictionary records are forwarded as-is (assumed non-PHI per instructions).

```bash
make sanitize
# Inspect audit report:
cat data/clean/audit/phi_report.json
```

### 5C. PHI gate (online / query-time)

Before every LLM call, `scripts/security/phi_gate.py` scans:
1. The user question
2. All retrieved evidence chunks

If PHI-like tokens are detected, the query is blocked and a warning is returned.

Verified by: `tests/security/test_prompt_injection.py` (36 tests).

### 5D. Zone enforcement

- `scripts/security/zone_guard.py` ensures:
  - Indexer rejects any path under `data/raw/`
  - Retriever rejects raw-zone paths
  - Clean chunker asserts clean-zone input
- Keyvault (`data/keyvault/`) is never imported by API or query modules

### 5E. Logging safety

`scripts/utils/logging_system.py` logs only IDs, hashes, counters, and timestamps.
No raw text or PHI-bearing fields appear in log output.

### 5F. LLM response hardening

- `_validate_variables()` in `scripts/api/query_pipeline.py` strips any variable
  the LLM returns that is not in the `ALLOWED_VARIABLES` allowlist
- Variable warnings are computed deterministically in code, never by the LLM
- Plot/table suggestions are validated against the registry

Verified by: `tests/security/test_prompt_injection.py` + `tests/api/test_suggestion_validation.py`.

### 5G. Dependency vulnerability scan

```bash
make audit          # pip-audit --strict
```

### 5H. Full CI gates

```bash
make ci             # lint (ruff) + typecheck (mypy) + test (pytest) + audit (pip-audit)
```

---

## 6. Testing

### Run all tests

```bash
make test           # 591 tests, ~30s
```

### Run specific test suites

```bash
uv run pytest tests/security/ -v              # security & PHI tests
uv run pytest tests/variables/ -v             # variable edge cases
uv run pytest tests/api/ -v                   # API + suggestion validation
uv run pytest tests/test_extractor_regression.py -v  # extractor golden diffing
uv run pytest tests/test_pipeline_e2e.py -v   # full pipeline E2E
```

### Code quality

```bash
make lint           # ruff check
make format         # black formatting
make typecheck      # mypy
```

---

## 7. Configuration Reference

### Runtime config

`config/config.yaml` — LLM provider, embedding model, RAG parameters.

Key environment variables:

| Variable | Purpose | Default |
|---|---|---|
| `OPENAI_API_KEY` | OpenAI API authentication | Required |
| `LLM_PROVIDER` | LLM backend selection | `openai` (from config.yaml) |
| `VLLM_BASE_URL` | vLLM endpoint (HPC mode) | `http://localhost:8000/v1` |
| `REPORTALIN_INDEX_DIR` | Override index directory | `data/index` |
| `REPORTALIN_REGISTRY_PATH` | Override registry directory | `data/clean/variables` |

### Study detection

`config.py` auto-detects the active study from `data/` directory structure.
Override: set `DEFAULT_DATASET_NAME` in `config.py` or place study data in `data/{study_name}/`.

### Ports

| Service | Default port | Override |
|---|---|---|
| FastAPI | 8000 | `FASTAPI_PORT=9000 make serve` |
| Streamlit | 8501 | `STREAMLIT_PORT=9501 make app` |

---

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `uv is required but not found` | `uv` not installed | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| `No study directory found` | Missing `data/{study}/datasets/` | Place Trio data in correct structure |
| `IndexError: FAISS index not found` | Index not built | `make build-index` |
| `PHI gate blocked query` | PHI-like tokens in question | Rephrase question without identifiers |
| `LLM adapter unavailable` | `OPENAI_API_KEY` not set | `export OPENAI_API_KEY=sk-...` |
| Stale bytecode import errors | `__pycache__` out of date | `make clean` |
| Tests fail after schema change | Artifacts out of sync | `make gc-clean && make gc-indexes && make pipeline` |
| Version mismatch | `__version__.py` ≠ `pyproject.toml` | `pyproject.toml` reads dynamically from `__version__.py` — check `make show-version` |
