# Operational Runbook — RePORTaLiN v0.14.0 (Single-Study Mode)

> Step 8 deliverable. Updated 2026-03-17 (Phase 0 — single-study rewrite).

---

## 1. Prerequisites

| Requirement | Check |
|---|---|
| Python 3.11+ (3.13 recommended) | `python --version` |
| `uv` package manager | `uv --version` |
| Dependencies synced | `uv sync --all-groups` |
| LLM API key set | `echo $ANTHROPIC_API_KEY` (or whichever provider is configured) |
| Single study in `data/raw/` | One study directory with `datasets/`, `annotated_pdfs/`, `data_dictionary/` |

Quick env check:

```bash
make version
```

---

## 2. Pipeline Run (Local Mode)

### 2A. Full E2E pipeline (recommended)

```bash
make pipeline
```

This runs `uv run python main.py --pipeline` which executes in strict order:

1. **Step 0 — Dictionary load**: parse `data/raw/{study}/data_dictionary/*.xlsx`
2. **Step 1 — Excel extraction**: Trio → `output/{study}/datasets/`
3. **Step 1b — PDF extraction**: annotated PDFs → `output/{study}/trio_bundle/pdf_extractions/`
4. **Step 3 — PHI sanitization**: raw JSONL → `output/{study}/trio_bundle/`
5. **Step 4 — Variable registry**: clean JSONL → `output/{study}/variables/variables.jsonl` + `output/{study}/variables/variables.json` (rich, provenance-aware)
6. **Step 5 — Chunking**: clean Trio → `output/{study}/chunks/chunks.jsonl`
7. **Step 6 — Index build**: chunks → `output/{study}/index/faiss.index` (FAISS `IndexFlatIP`, Phase 10)

### 2B. Individual steps

Individual pipeline steps have been consolidated. Use `make pipeline` for the full
E2E run, or pass flags directly to `main.py`:

| Command | What it does |
|---|---|
| `make pipeline` | Full E2E: Extract → Sanitize → Registry → Chunk |
| `make build-index` | Chunk clean JSONL only |
| `uv run python main.py --skip-dictionary` | Pipeline minus dictionary step |
| `uv run python main.py --skip-extraction` | Pipeline minus extraction step |

### 2C. Serve

```bash
make local       # FastAPI + Streamlit together
make serve       # FastAPI → http://localhost:8000  (docs at /docs)
make app         # Streamlit → http://localhost:8501
```

Both can run simultaneously (different ports).

---

## 3. Artifact Rebuild

When schemas or chunking strategy change, artifacts must be rebuilt.
Version constants live in `scripts/artifact_versions.py`.

### 3A. Rebuild clean JSONL (after sanitizer or schema change)

```bash
make nuke          # remove all downstream artifacts (confirmation required)
make quickstart    # full rebuild: sync → pipeline → serve
```

### 3B. Re-chunk clean JSONL only (after chunking strategy change)

```bash
make build-index   # regenerate chunks from existing clean JSONL
```

### 3C. Full rebuild from scratch

```bash
make nuke && make quickstart
```

### 3D. Version manifest

After every ``make build-index``, a ``version_manifest.json`` is written alongside
the chunked output recording artifact versions and build timestamp.
Inspect it to verify artifact provenance:

```bash
cat output/{study}/index/version_manifest.json
```

---

## 4. Cleanup

### Safe cleanup (non-destructive)

```bash
make clean          # caches, sessions, stale logs only
```

### Full reset

```bash
make nuke           # removes venv, output, indexes, logs, caches (confirmation required)
make quickstart     # rebuild from scratch
```

### Retention rules

- `tests/fixtures/` — **never** touched by any GC target
- `output/{study}/keyvault/` — **never** touched by GC (encrypted mapping artifacts)
- `data/raw/` — manual cleanup only (source of truth for extraction)
- Active pipeline artifacts — require explicit confirmation before removal

---

## 5. Security Verification

### 5A. PHI Verification Protocol (First-Run, Manual, Authoritative)

> **This is the most critical step. It runs ONCE on first pipeline execution.**

After `make pipeline` produces clean JSONL in `output/{study}/trio_bundle/`:

1. **The user (you) manually inspects the clean JSONL files** for any PHI leakage.
2. **The agent (Copilot) does NOT scan or re-verify** those files after user approval.
3. If the user identifies PHI leaks, the user reports the **specific type of PHI** leaking
   (e.g., "Aadhaar numbers still present", "patient names in column X").
4. The agent fixes the sanitizer code (`scripts/security/phi_sanitizer.py`) to handle
   the reported PHI type, then re-runs `make pipeline` (which re-sanitizes).
5. The user re-inspects. This cycle repeats until the user explicitly approves.
6. **Once approved, the clean JSONL files are considered PHI-free.** The agent must
   not re-scan, re-verify, or question those files. User approval is final and
   authoritative for that run.

**Files to inspect after `make pipeline`:**

```bash
# List all clean JSONL files
find output/{study}/trio_bundle/ -name '*.jsonl'

# Inspect audit report for sanitization summary
cat output/{study}/audit/phi_report.json

# Spot-check dataset records (these are the ones that were de-identified)
head -20 output/{study}/trio_bundle/datasets/*.jsonl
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
make pipeline
# Inspect audit report:
cat output/{study}/clean/audit/phi_report.json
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
- Keyvault (`output/{study}/keyvault/`) is never imported by API or query modules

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
uv run pip-audit --strict
```

### 5H. Full CI gates

```bash
make ci             # lint (ruff) + typecheck (mypy) + test (pytest)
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
make lint           # ruff check + format
make ci             # lint + typecheck (mypy) + test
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
| `VLLM_BASE_URL` | vLLM endpoint (future — Phase 14) | `http://localhost:8000/v1` |
| `REPORTALIN_INDEX_DIR` | Override index directory | `output/{study}/index` |
| `REPORTALIN_REGISTRY_PATH` | Override registry directory | `output/{study}/clean/variables` |

### Study detection

`config.py` auto-detects the single active study from `data/raw/` directory structure.
There is one active study only (single-study mode).
Override: set `DEFAULT_DATASET_NAME` in `config.py` or place study data in `data/raw/{study_name}/`.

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
| `No study directory found` | Missing `data/raw/{study}/datasets/` | Place Trio data in correct structure |
| `IndexError: FAISS index not found` | Index not built yet | Run `make build-index STUDY=<name>` to rebuild the FAISS index |
| `PHI gate blocked query` | PHI-like tokens in question | Rephrase question without identifiers |
| `LLM adapter unavailable` | `OPENAI_API_KEY` not set | `export OPENAI_API_KEY=sk-...` |
| Stale bytecode import errors | `__pycache__` out of date | `make clean` |
| Tests fail after schema change | Artifacts out of sync | `make nuke && make quickstart` |
| Version mismatch | `__version__.py` ≠ `pyproject.toml` | `pyproject.toml` reads dynamically from `__version__.py` — check `make version` |

# Operational Runbook — RePORTaLiN

> Active runtime runbook normalized on 2026-03-20.
>
> This document describes the current local operational workflow for the
> single-study RePORTaLiN runtime. It replaces older phase/step wording and
> aligns with the current `Makefile`, `main.py`, and output-zone model.

---

## 1. Prerequisites

| Requirement | Check |
|---|---|
| Python 3.11+ | `python --version` |
| `uv` package manager | `uv --version` |
| Dependencies synced | `uv sync --all-groups` |
| Provider credentials configured (when using hosted LLMs) | `echo $OPENAI_API_KEY` or the provider-specific equivalent |
| One active study under `data/raw/{STUDY_NAME}/` | `datasets/`, `annotated_pdfs/`, and `data_dictionary/` all present |

Quick environment check:

```bash
make version
```

---

## 2. Primary workflow

### 2A. Full local quickstart

```bash
make quickstart
```

Current behavior:

1. Sync dependencies with `uv`
2. Run the main pipeline
3. Build the FAISS index
4. Launch FastAPI and Streamlit locally

### 2B. Local services only

Use this when processed artifacts and the index already exist.

```bash
make local       # FastAPI + Streamlit together
make serve       # FastAPI only   → http://localhost:8000
make app         # Streamlit only → http://localhost:8501
```

### 2C. Verbose / debug mode

```bash
make debug
VERBOSE=1 make pipeline
VERBOSE=1 make serve
```

---

## 3. Pipeline behavior

### 3A. Canonical pipeline command

```bash
make pipeline
```

This runs the repository pipeline entrypoint:

```bash
uv run python main.py --pipeline
```

Runtime intent:

1. Dictionary loading
2. Dataset extraction
3. PDF extraction
4. PHI sanitization
5. Variable registry build
6. Chunk generation

### 3B. Index build

```bash
make build-index
```

This runs the index build step against already-produced clean chunk artifacts.

### 3C. Direct `main.py` flags

Use direct flags only when you intentionally want to bypass part of the default flow.

```bash
uv run python main.py --pipeline
uv run python main.py --skip-dictionary
uv run python main.py --skip-extraction
uv run python main.py --build-index
```

---

## 4. Output locations

### Source of truth

```text
data/raw/{STUDY_NAME}/
```

Expected source subdirectories:

```text
data/raw/{STUDY_NAME}/
├── datasets/
├── annotated_pdfs/
└── data_dictionary/
```

### Processed artifacts

```text
output/{STUDY_NAME}/
├── clean/
│   ├── jsonl/
│   ├── audit/
│   └── variables/
│       ├── variables.jsonl       ← flat registry (backward-compatible)
│       └── variables.json        ← rich, provenance-aware registry
├── chunks/
├── index/
└── keyvault/
```

Important rules:

- Raw study files remain under `data/raw/`.
- Processed artifacts belong under `output/`.
- Clean retrieval/indexing inputs come only from the clean zone.
- Encrypted sensitive mappings remain under `output/{STUDY_NAME}/keyvault/`.

---

## 5. Rebuild guidance

### 5A. Rebuild everything from scratch

```bash
make nuke
make quickstart
```

### 5B. Re-run the pipeline only

Use this after extractor, sanitizer, registry, or chunking logic changes.

```bash
make pipeline
```

### 5C. Rebuild the index only

Use this after chunk or embedding/index logic changes when clean artifacts already exist.

```bash
make build-index
```

### 5D. Version manifest

Artifact version metadata should be inspected alongside rebuilt outputs when present.

Example:

```bash
cat output/{STUDY_NAME}/index/version_manifest.json
```

---

## 6. Cleanup and reset

### Safe cleanup

```bash
make clean
```

Removes caches, transient session data, and stale logs.

### Full reset

```bash
make nuke
```

Removes local runtime artifacts, caches, logs, and the virtual environment after confirmation.

### Retention rules

- `tests/fixtures/` is never a cleanup target.
- `data/raw/` is the manual source-of-truth zone.
- `output/{STUDY_NAME}/keyvault/` is sensitive and should not be casually deleted.
- Destructive cleanup requires explicit confirmation.

---

## 7. Security verification

### 7A. Authoritative first-run PHI review

After the pipeline produces clean JSONL under:

```text
output/{STUDY_NAME}/trio_bundle/
```

perform a manual review of the sanitized dataset outputs.

Suggested inspection commands:

```bash
find output/{STUDY_NAME}/trio_bundle/ -name '*.jsonl'
cat output/{STUDY_NAME}/audit/phi_report.json
head -20 output/{STUDY_NAME}/trio_bundle/datasets/*.jsonl
```

Review focus:

- No names, direct identifiers, national identifiers, phone numbers, addresses,
  or other PHI-bearing values should remain in dataset-derived clean JSONL.
- PDF and dictionary records follow their own handling path and are not the
  primary dataset de-identification target.

If PHI leakage is found:

1. identify the leaking PHI type,
2. fix the sanitizer,
3. re-run the pipeline, and
4. re-review the resulting clean output.

### 7B. Online PHI gate

Before every LLM call, the query pipeline PHI gate checks:

1. the user question, and
2. the retrieved evidence chunks.

Blocked requests should be treated as expected safety behavior, not as a runtime failure.

### 7C. Zone enforcement

Zone guards enforce:

- no raw-zone input to retrieval/indexing paths,
- no keyvault exposure to the LLM runtime, and
- output-zone constraints for processed artifacts.

### 7D. Logging safety

Operational logs should contain IDs, labels, counts, hashes, or timestamps,
not raw sensitive values.

### 7E. Dependency vulnerability review

```bash
uv run python -m pip_audit
```

### 7F. Full local gates

```bash
make ci
```

---

## 8. Testing

### Run the full suite

```bash
make test
```

### Run focused suites

```bash
uv run pytest tests/security/ -v
uv run pytest tests/api/ -v
uv run pytest tests/rag/ -v
uv run pytest tests/test_extractor_regression.py -v
uv run pytest tests/test_pipeline_e2e.py -v
```

### Code quality

```bash
make lint
make typecheck
make ci
```

---

## 9. Configuration reference

### Primary config surfaces

- `config.py` — canonical runtime paths and defaults
- `config/config.yaml` — project-level runtime settings
- environment variables — secrets and deployment/session overrides

### Common environment variables

| Variable | Purpose |
|---|---|
| `LLM_PROVIDER` | Select active LLM backend |
| `OPENAI_API_KEY` | OpenAI authentication |
| `ANTHROPIC_API_KEY` | Anthropic authentication |
| `GOOGLE_API_KEY` | Google authentication |
| `OLLAMA_BASE_URL` | Ollama server URL |
| `GGUF_MODEL_PATH` | Local GGUF model path for LlamaCpp |
| `PHI_JURISDICTION` | Active PHI jurisdiction code |
| `FASTAPI_PORT` | Override FastAPI port for `make serve` / `make local` |
| `STREAMLIT_PORT` | Override Streamlit port for `make app` / `make local` |

### Study detection

The runtime is single-study only. The active study is resolved from the expected
`data/raw/{STUDY_NAME}/` layout and related config defaults.

---

## 10. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `uv is required` | `uv` not installed | Install `uv`, then rerun the target |
| No study detected | Missing `data/raw/{STUDY_NAME}/...` structure | Create the required study directories and source files |
| Index missing | `make build-index` not run yet | Run `make pipeline` and `make build-index` |
| PHI gate blocked query | Identifiers in the question or retrieved evidence | Remove identifiers or investigate the evidence source |
| Provider/auth errors | Missing API key or bad local model/server config | Set the correct provider credentials or local runtime path |
| Import/cache weirdness | Stale caches or bytecode | Run `make clean` |
| Tests fail after schema/runtime change | Processed artifacts out of sync | Run `make nuke && make quickstart` |
| Version mismatch suspicion | Runtime metadata drift | Run `make version` and inspect `__version__.py` / `pyproject.toml` |
