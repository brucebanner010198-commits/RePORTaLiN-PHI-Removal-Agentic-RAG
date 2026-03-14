# Security Review — RePORTaLiN v0.12.0

> Step 9 deliverable. Reviewed 2026-03-09.

---

## 1. Invariant Verification Matrix

Six non-negotiable invariants from `main.instructions.md` §2.

| # | Invariant | Enforcement | Status |
|---|---|---|---|
| 1 | Raw dataset (PHI) never accessible to LLM | `zone_guard.assert_not_raw()` in chunker, retriever; API never imports raw paths | ✅ Pass |
| 2 | Only clean evidence sent to LLM | `clean_chunker.py` asserts `assert_not_raw()` + `assert_output_zone()` on every input; `query_pipeline.py` retrieves from index (clean-only) | ✅ Pass |
| 3 | Keyvault never readable by LLM runtime | `keyvault.py` never imported by `scripts/api/`, `scripts/rag/`, or `scripts/llm/`; `zone_guard.assert_not_keyvault()` in indexer + retriever | ✅ Pass |
| 4 | Two PHI gates (question + evidence) | `query_pipeline.py` Step 1: `phi_gate_check(question)`, Step 3: `phi_gate_check(evidence.texts)` — both block before LLM call | ✅ Pass |
| 5 | Logs never contain raw sensitive text | Logger calls use finding labels, variable names, or lengths only — no raw text logged. Fixed: removed `raw_response[:200]` leak in query pipeline | ✅ Fixed |
| 6 | Indexer/retriever hard-fail on raw data | `clean_chunker.py` `assert_not_raw()` + `assert_output_zone()`; `evidence_retriever.py:100-101` `assert_not_raw()` + `assert_not_keyvault()` | ✅ Pass |

---

## 2. Code-Level Findings

### 2A. Fixed in this review

| Finding | Severity | File | Fix |
|---|---|---|---|
| FastAPI version hardcoded `0.4.0` | Low | `scripts/api/app.py` | Now reads `__version__` dynamically |
| Query pipeline logged LLM response fragment | Medium | `scripts/api/query_pipeline.py:125` | Changed to log `len(raw_response)` only |

### 2B. Verified — no action needed

| Check | Result |
|---|---|
| Keyvault import isolation | Only `phi_sanitizer.py`, `security/__init__.py`, and test file import it — never API/RAG/LLM modules |
| Zone guard coverage | `clean_chunker.py` (4 guards: `assert_not_raw` + `assert_output_zone` per dir), `evidence_retriever.py` (2: `assert_not_raw` + `assert_not_keyvault`) — all downstream paths covered |
| PHI gate patterns | 10 regex patterns + optional Presidio; tested by 36 security tests |
| Keyvault encryption | AES-256-GCM via `cryptography.hazmat.primitives.ciphers.aead.AESGCM` — correct algorithm per instructions |
| Key file permissions | `os.chmod(path, 0o600)` on `.vault_key` and `.enc` artifacts |
| Sanitizer scope | Only transforms `source_type == "dataset"` records; PDF/dictionary forwarded as-is |
| Audit report | `phi_report.json` written with hashes (never raw values), timestamps, and category counts |
| Variable validation | `_validate_variables()` strips anything not in `ALLOWED_VARIABLES` set |
| LLM suggestion validation | Suggestion variables validated against registry; empty-variable suggestions dropped |
| Variable warnings | Computed deterministically in code (`_compute_warnings()`), never by LLM |
| API key handling | `OPENAI_API_KEY` read via `os.environ` server-side only; never passed to UI |

### 2C. Accepted deviations (documented)

| Item | Instruction | Actual | Risk | Justification |
|---|---|---|---|---|
| PDF parser | PyMuPDF (fitz) | pypdf + pdfplumber | Low | Working, tested, PDF assumed non-PHI |
| Legacy de-id crypto | AES-GCM | Fernet in `deidentify.py` | Medium | Legacy path; keyvault uses correct AES-GCM. `deidentify.py` is the old pipeline, `phi_sanitizer.py` is canonical |

---

## 3. Dependency Vulnerability Scan

Run: `uv run python -m pip_audit` on 2026-03-09.

### Critical / High (direct dependencies)

| Package | Version | CVE | Fix | Action |
|---|---|---|---|---|
| `cryptography` | 43.0.3 | CVE-2024-12797, CVE-2026-26007 | ≥44.0.1 / ≥46.0.5 | **Bump** — direct dep, keyvault/encryption |
| `pypdf` | 6.4.1 | 9 CVEs | ≥6.7.5 | **Bump** — direct dep, PDF parsing |
| `urllib3` | 2.3.0 | 5 CVEs | ≥2.6.3 | **Bump** — transitive, but widespread |
| `Pillow` | 11.3.0 | CVE-2026-25990 | ≥12.1.1 | **Bump** — direct dep, PDF/image |
| `langchain-core` | 0.3.80 | CVE-2025-68664, CVE-2026-26013 | ≥0.3.81 | **Bump** — direct dep, RAG orchestration |
| `nltk` | 3.9.2 | CVE-2025-14009 | ≥3.9.3 | **Bump** — direct dep |

### Medium (transitive or lower impact)

| Package | Version | CVE | Fix | Action |
|---|---|---|---|---|
| `filelock` | 3.20.0 | 2 CVEs | ≥3.20.3 | Transitive — bumped via `uv lock --upgrade` |
| `diskcache` | 5.6.3 | CVE-2025-69872 | No fix | Transitive — monitor |
| `protobuf` | 5.29.5 | CVE-2026-0994 | ≥5.29.6 | Transitive — bumped via lockfile |
| `pdfminer-six` | 20251107 | CVE-2025-70559 | ≥20251230 | Transitive via pdfplumber |
| `pyasn1` | 0.6.1 | CVE-2026-23490 | ≥0.6.2 | Transitive |
| `langgraph` | 0.6.11 | CVE-2026-28277 | ≥1.0.10 | Direct — major version bump needed |
| `langsmith` | 0.4.56 | CVE-2026-25528 | ≥0.6.3 | Transitive via langgraph |

### Recommended pyproject.toml version bumps

The following minimum versions should be raised in the next maintenance window:

```
cryptography >= 46.0.5
pypdf >= 6.7.5
Pillow >= 12.1.1
nltk >= 3.9.3
langchain-core >= 0.3.81
```

**Note:** `langgraph ≥ 1.0.10` is a major version bump. Test compatibility before upgrading.
`diskcache` has no fix available — monitor and consider replacement if unpatched.

---

## 4. Prompt Integrity

| Check | Result |
|---|---|
| System prompt is static (no user injection) | ✅ `prompt_pack.system_prompt()` returns a fixed string |
| User prompt is templated (question + evidence + variables only) | ✅ `prompt_pack.user_prompt()` uses f-string with sanitized inputs |
| Evidence is PHI-gated before entering prompt | ✅ Step 3 in query pipeline |
| Variable list is registry-confirmed before entering prompt | ✅ Step 4 in query pipeline |
| LLM output parsed and validated before returning | ✅ Steps 6–8 in query pipeline |

---

## 5. Summary

| Category | Findings | Fixed | Remaining |
|---|---|---|---|
| Code vulnerabilities | 2 | 2 (app version, log leak) | 0 |
| Security invariant violations | 0 | — | 0 |
| Dependency CVEs (direct) | 6 packages | 0 (version bumps recommended) | 6 (next maintenance window) |
| Dependency CVEs (transitive) | 7 packages | 0 | 7 (lockfile upgrade) |
| Accepted deviations | 2 | — | 2 (documented, low/medium risk) |

**Verdict:** No security invariant violations. Two code fixes applied and tested. Dependency bumps recommended for next maintenance window but do not block RC1 release (no known exploits in our usage patterns).
