# Release Notes — RePORTaLiN v0.12.0 (Local Mode)

> Released 2026-03-09. Tag: `v0.12.0`

---

## Overview

RePORTaLiN v0.12.0 is the first production-ready release of the **local mode** pipeline.
It converts a single clinical-trial Trio (Dataset, Annotated PDF, Data Dictionary) into a
privacy-compliant, de-identified, semantically searchable knowledge base with
evidence-grounded Q&A and variable exposure.

**This release covers single-study local mode only.** The user provides the LLM;
the system provides study-specific RAG, grounded retrieval, and deterministic warnings.
HPC mode, upload flow, and multi-study support are deferred to future phases.

---

## What's New (v0.11.0 → v0.12.0)

### Stabilization & Release Readiness (13 commits)

| Step | Description | Key commits |
|---|---|---|
| 3 | Cleanup: 13 unused files, 2 empty dirs, dead deps removed | `ba07c20..00a822c` |
| 4 | Cleanup: `make clean`, `make nuke` targets with retention rules | `93ce27e` |
| 5 | Artifact versioning: `scripts/artifact_versions.py`, `version_manifest.json` in FAISS builds | `68c152b` |
| 6 | +88 tests: variable edge cases (40), prompt injection/PHI (36), suggestion validation (12) | `5053d0f..2af19b7` |
| 7 | Version bump 0.12.0, RC1 doc, baseline freeze, gitignore fix | `cbc2a68..1b7e4a0` |
| 8 | Operational runbook: `docs/operations.md` | `e363149` |
| 9 | Security review: 2 code fixes, full invariant audit, dep scan | `df333d5` |
| 10 | Final release doc, gap analysis closed | This commit |

### Test Suite

| Metric | Before (v0.11.0) | After (v0.12.0) |
|---|---|---|
| Total tests | 503 | 591 |
| Security tests | 0 | 36 |
| Variable edge-case tests | 0 | 40 |
| Suggestion validation tests | 0 | 12 |
| Pass rate | 100% | 100% |

---

## Architecture Summary

### Pipeline (strict order, enforced by code)

```
Trio (Excel + PDF + Dictionary)
  → Extract → output/{study}/datasets/ + pdf_extractions/ [Step 0–1]
  → Sanitize → output/{study}/clean/jsonl/                [Step 3: dataset PHI removal]
  → Registry → output/{study}/clean/variables/            [Step 4: variable catalog]
  → Chunk → output/{study}/chunks/                        [Step 5: chunking]
  → Serve: FastAPI :8000 + Streamlit :8501                [Steps 7–8]
```

### Security Invariants (all 6 verified)

| # | Invariant | Enforcement |
|---|---|---|
| 1 | Raw data never reaches LLM | `zone_guard.assert_not_raw()` on all downstream paths |
| 2 | Only clean evidence sent to LLM | `assert_output_zone()` in chunker; `assert_clean_zone()` for clean-only paths |
| 3 | Keyvault isolated from Q&A | Never imported by API/RAG/LLM modules |
| 4 | Dual PHI gates (question + evidence) | `phi_gate_check()` before every LLM call |
| 5 | Safe logging (no raw text) | IDs/hashes/counters/timestamps only |
| 6 | Indexer/retriever hard-fail on raw | Zone guards in `clean_chunker.py`, `evidence_retriever.py` |

---

## Endpoints

| Endpoint | Method | Purpose |
|---|---|---|
| `/query` | POST | Q&A with citations, variables, warnings |
| `/variables/search?q=` | GET | Search registry with presence flags |
| `/variables/{name}` | GET | Variable detail + provenance + warnings |
| `/health` | GET | Health check |

---

## Known Deviations

| Item | Instruction | Actual | Severity |
|---|---|---|---|
| PDF parser | PyMuPDF (fitz) | pypdf + pdfplumber | Low |
| Legacy de-id crypto | AES-GCM | Fernet in `deidentify.py` (keyvault uses AES-GCM) | Medium |
| Repo layout | `packages/` | `scripts/` (per §5: "do not reshuffle") | Low |

---

## Dependency Advisories

See `docs/security_review.md` §3 for full CVE listing. Recommended bumps for next maintenance:

```
cryptography >= 46.0.5
pypdf >= 6.7.5
Pillow >= 12.1.1
nltk >= 3.9.3
langchain-core >= 0.3.81
```

---

## Documentation Inventory

| Document | Purpose |
|---|---|
| `docs/workspace_audit.md` | Phase 0 workspace inventory |
| `docs/gap_analysis.md` | Living gap/status tracker (all steps closed) |
| `docs/baseline_freeze.md` | v0.11.0 baseline snapshot |
| `docs/release_rc1.md` | RC1 release notes |
| `docs/operations.md` | Operational runbook (pipeline, rebuild, GC, security) |
| `docs/security_review.md` | Step 9 security audit results |
| `docs/release_final.md` | This document |
| `README.md` | Project overview and quick start |

---

## Quick Start

```bash
# Install
uv sync --all-groups

# Full pipeline
make pipeline

# Serve
make serve    # FastAPI → http://localhost:8000
make app      # Streamlit → http://localhost:8501

# Test
make test     # 591 tests
make ci       # lint + typecheck + test + audit
```

---

## Next (Post-v0.12.0)

| Item | Target |
|---|---|
| Dependency version bumps (cryptography, pypdf, Pillow, etc.) | v0.12.1 |
| Single-study architecture rewrite (Phase 0) | v0.13.0 |
| Embeddings + vector DB (Phase 10) | v0.13.0 |
| Retrieval pipeline + pluggable LLM (Phase 11) | v0.13.0 |
| Upload flow, multi-study, HPC (Phase 14 — future) | TBD |
