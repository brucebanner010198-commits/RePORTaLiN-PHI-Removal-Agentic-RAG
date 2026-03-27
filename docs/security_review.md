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
| PHI gate patterns | Jurisdiction-aware regex patterns (blocking + warn-only) + optional Presidio; tested by 90+ security tests |
| Keyvault encryption | AES-256-GCM via `cryptography.hazmat.primitives.ciphers.aead.AESGCM` — correct algorithm per instructions |
| Key file permissions | `os.chmod(path, 0o600)` on `.vault_key` and `.enc` artifacts |
| Sanitizer scope | Multi-phase pipeline: file exclusion, column drops, sequential tokenization, field-name pseudonymization, date jittering, age capping, DOB/mortality masking, regex + Presidio sweep. Only transforms `source_type == "dataset"` records; PDF/dictionary forwarded as-is |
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

# Security Review — RePORTaLiN

> Runtime security review normalized on 2026-03-20.
>
> This document records the active security invariants, code-level findings,
> accepted deviations, and dependency-review process for the current runtime.
> It intentionally avoids stale point-in-time package/CVE tables that drift out
> of date quickly.

---

## 1. Invariant Verification Matrix

Six non-negotiable invariants from `main.instructions.md` §2.

| # | Invariant | Enforcement | Status |
|---|---|---|---|
| 1 | Raw dataset (PHI) never accessible to LLM | `zone_guard.assert_not_raw()` in chunking/retrieval paths; API/runtime pages do not read raw study files directly | ✅ Pass |
| 2 | Only clean evidence sent to LLM | Clean-zone checks in chunking/indexing paths; query pipeline retrieves indexed clean evidence only | ✅ Pass |
| 3 | Keyvault never readable by LLM runtime | `assert_not_keyvault()` on retrieval/index paths; keyvault is outside API/RAG/LLM prompt flow | ✅ Pass |
| 4 | Two PHI gates (question + evidence) | Query pipeline blocks on PHI in both the user question and retrieved evidence before LLM invocation | ✅ Pass |
| 5 | Logs never contain raw sensitive text | Runtime logging uses labels, counts, IDs, or lengths instead of raw PHI values | ✅ Pass |
| 6 | Indexer/retriever hard-fail on invalid zones | Zone guards enforce raw/keyvault/output boundaries before indexing or retrieval proceeds | ✅ Pass |

---

## 2. Code-Level Findings

### 2A. Fixed in this review line

| Finding | Severity | File / Area | Disposition |
|---|---|---|---|
| Version string drift in API surface | Low | `scripts/api/app.py` | Reads canonical `__version__` dynamically |
| LLM response fragment logging | Medium | `scripts/api/query_pipeline.py` | Logs metadata only, not raw response text |
| Plaintext password reuse in UI session flow | Medium | `app/components/auth.py`, Streamlit pages | Replaced with derived session auth token flow |
| Direct file reads from Streamlit pages | Medium | `app/pages/*` | Pages now use API-backed calls instead of reading runtime study files directly |

### 2B. Verified — no action needed

| Check | Result |
|---|---|
| Keyvault import isolation | Keyvault stays outside the LLM prompt path |
| Zone guard coverage | Chunking, indexing, retrieval, and sanitizer-adjacent flows are zone-guarded |
| PHI gate behavior | Question-time and evidence-time blocking remain active |
| Keyvault encryption algorithm | Canonical keyvault uses AES-GCM |
| Key file permissions | Sensitive key artifacts are written with restrictive permissions |
| Sanitizer scope | Dataset records are sanitized; non-dataset forwarded artifacts are handled separately |
| Audit report | Audit output records counts, hashes, and timestamps instead of raw sensitive values |
| Variable validation | Variable usage is checked against registry-confirmed values |
| Suggestion validation | Plot/table suggestions are filtered through registry validation |
| Variable warnings | Warning generation is deterministic in code, not delegated to the LLM |
| API key handling | Provider credentials remain server/session side and are not exposed to prompts |

### 2C. Accepted deviations (documented)

| Item | Expected | Actual | Risk | Justification |
|---|---|---|---|---|
| PDF parsing stack | Single canonical parser | `pypdf` + `pdfplumber` remain in use | Low | Working path is retained until a parser migration is justified by defects |
| Legacy de-id crypto path | AES-GCM everywhere | Legacy `deidentify.py` still differs from canonical keyvault path | Medium | Canonical sanitizer/keyvault path is the active runtime; legacy path is retained only for backward compatibility |

---

## 3. Dependency Vulnerability Review Process

RePORTaLiN should treat dependency vulnerability scanning as a recurring
maintenance task, not as a static table embedded in repository docs.

### Required process

1. Sync the locked environment.
2. Run a fresh vulnerability scan against the active environment.
3. Triage direct dependencies before transitive ones.
4. Prefer minimal safe version bumps first.
5. Re-run tests after any security-driven upgrade.

### Canonical command

```bash
uv run python -m pip_audit
```

### Review policy

- **Direct dependencies** used in security-sensitive paths should be prioritized first.
- **Transitive dependencies** should be upgraded through lockfile refresh where possible.
- **No-fix advisories** should be documented and monitored.
- **Major-version upgrades** require compatibility testing before adoption.

### Current documentation rule

Do not hardcode package-version/CVE tables here unless they are refreshed in the
same maintenance window. They become stale too quickly and turn the document
into security theater.

---

## 4. Prompt Integrity

| Check | Result |
|---|---|
| System prompt is static | ✅ The system prompt is controlled by code, not by user input |
| User prompt is templated | ✅ User prompt is constructed from question, evidence, and validated variables |
| Evidence is PHI-gated before prompt assembly | ✅ Evidence PHI gate runs before LLM call |
| Variable list is registry-confirmed before prompt assembly | ✅ Variable validation occurs before LLM use |
| LLM output is parsed and validated before return | ✅ Query pipeline validates parsed response structure and variable usage |

---

## 5. Operational Recommendations

### High priority

- Keep dependency scanning in the regular maintenance cadence.
- Prioritize updates for crypto, PDF parsing, network, and orchestration packages.
- Remove or retire legacy paths that bypass the canonical security flow when practical.

### Medium priority

- Continue reducing duplicated runtime logic across API, app, and pipeline surfaces.
- Keep zone-guard tests aligned with the enforced output-zone model.
- Preserve test coverage for adversarial PHI and prompt-injection cases.

### Low priority

- Consolidate older documentation that still uses retired phase/step language.
- Keep review documents focused on active runtime behavior instead of historical implementation detail.

---

## 6. Summary

| Category | Status |
|---|---|
| Security invariant violations | 0 confirmed |
| Code-level fixes applied in active runtime line | Multiple, completed |
| Dependency review requirement | Ongoing maintenance item |
| Accepted deviations | 2 documented |

**Verdict:** No active security invariant violations are documented in the
current runtime review. The main remaining work is operational: keep
vulnerability scanning fresh, prioritize security-sensitive dependency upgrades,
and continue retiring legacy code paths that are no longer part of the
canonical flow.
