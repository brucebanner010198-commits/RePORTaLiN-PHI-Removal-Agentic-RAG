# RePORTaLiN — PHI Handling: Complete Deep-Dive Technical Documentation

> **Author:** Security & Code Analysis  
> **Date:** 2026-04-01  
> **Scope:** Every file, function, data flow, and security boundary related to Protected Health Information (PHI) in the RePORTaLiN-RAG codebase  
> **Applicable Regulations:** India Digital Personal Data Protection Act 2023 (DPDPA), HIPAA Safe Harbor (US)

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [What PHI Does This System Handle?](#2-what-phi-does-this-system-handle)
3. [Architecture Overview & Data Flow](#3-architecture-overview--data-flow)
4. [File Map — Every Security-Relevant File](#4-file-map--every-security-relevant-file)
5. [The PHI Rules Registry (`phi_rules.py`)](#5-the-phi-rules-registry-phi_rulespy)
6. [The Offline PHI Sanitizer (`phi_sanitizer.py`)](#6-the-offline-phi-sanitizer-phi_sanitizerpy)
7. [The Query-Time PHI Gate (`phi_gate.py`)](#7-the-query-time-phi-gate-phi_gatepy)
8. [The AES-GCM Keyvault (`keyvault.py`)](#8-the-aes-gcm-keyvault-keyvaultpy)
9. [The Zone Guard (`zone_guard.py`)](#9-the-zone-guard-zone_guardpy)
10. [Clinical Allowlist — False-Positive Suppression (`clinical_allowlist.py`)](#10-clinical-allowlist--false-positive-suppression-clinical_allowlistpy)
11. [PHI Audit Logging](#11-phi-audit-logging)
12. [Configuration & Jurisdiction System](#12-configuration--jurisdiction-system)
13. [Pipeline Integration (`main.py`)](#13-pipeline-integration-mainpy)
14. [Query Pipeline Integration (`query_pipeline.py`)](#14-query-pipeline-integration-query_pipelinepy)
15. [Git-Level PHI Protection (`.gitignore`)](#15-git-level-phi-protection-gitignore)
16. [Security Invariants — The Six Non-Negotiable Rules](#16-security-invariants--the-six-non-negotiable-rules)
17. [End-to-End Flowcharts](#17-end-to-end-flowcharts)
18. [PHI Variable Classification Table](#18-phi-variable-classification-table)
19. [De-Identification Technique Details](#19-de-identification-technique-details)
20. [Attack Surface & Threat Model](#20-attack-surface--threat-model)
21. [Testing Coverage](#21-testing-coverage)
22. [Appendix: File-by-File Reference](#22-appendix-file-by-file-reference)
23. [PHI Access Control — Who Can and Cannot Access PHI (Rectifier Vault Model)](#23-phi-access-control--who-can-and-cannot-access-phi)
24. [PHI Re-Identification — The Secure Vault Model](#24-phi-re-identification--the-secure-vault-model)
25. [Redundancy Analysis — What Stays, What Goes](#25-redundancy-analysis)
26. [Gap Analysis — What Is Missing (Current State vs. Rectifier Vault Requirements)](#26-gap-analysis--what-is-missing)
27. [Recommendations for Improvement — Implementation Roadmap](#27-recommendations-for-improvement)

---

## 1. Executive Summary

RePORTaLiN is a **privacy-first, local-first, single-study** clinical research RAG (Retrieval-Augmented Generation) system. It processes raw clinical trial data (specifically the Indo-VAP tuberculosis study from India) and makes it safely queryable via an LLM — **without ever exposing Protected Health Information to the language model**.

The PHI handling system is built around a **defence-in-depth** architecture with **six non-negotiable security invariants**, enforced at every layer:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     DEFENCE-IN-DEPTH LAYERS                             │
├─────────────────────────────────────────────────────────────────────────┤
│  Layer 1: Git-Level       │ .gitignore blocks PHI from version control  │
│  Layer 2: Zone Guard      │ Filesystem boundary enforcement             │
│  Layer 3: Offline Sanitizer│ 13-phase de-identification pipeline        │
│  Layer 4: Keyvault        │ AES-256-GCM encryption of mappings          │
│  Layer 5: PHI Gate        │ Runtime regex+Presidio scanning             │
│  Layer 6: Audit Logging   │ Structured JSON audit trail                 │
└─────────────────────────────────────────────────────────────────────────┘
```

**Key Metrics:**
- **21+ PHI/PII identifier types** detected and handled
- **13 de-identification phases** in the offline sanitizer
- **2 supported jurisdictions** (India `IN`, United States `US`)
- **365,620+ PHI/PII instances** detected in the Indo-VAP dataset
- **90+ security-focused tests** in the test suite
- **~1,000 field-level rules** in the pattern registry

---

## 2. What PHI Does This System Handle?

The system classifies and handles the following PHI/PII types from clinical research datasets:

### Direct Identifiers (highest risk)
| Type | Examples | Action |
|------|----------|--------|
| Subject ID | `SUBJID`, `NC_SUBJID` | Sequential tokenization → `SUBJ-0001` |
| Person Name | Patient name, father/mother/spouse name | **Drop** (column removed entirely) |
| Date of Birth | `IS_BIRTHDAT`, `IC_BIRTHDAT` | Mask to year only (YYYY) |
| National IDs | Aadhaar, PAN, Voter ID, DL, Passport | Pseudonymization |
| Phone/Email/IP | Mobile numbers, email addresses | Pseudonymization |
| Death Date | `FA_DTHDAT`, `AE_DEATHDAT` | Mask to year only (YYYY) |

### Indirect Identifiers (re-identification risk)
| Type | Examples | Action |
|------|----------|--------|
| Family ID | `FID`, `FID2`, `CM_FID` | Sequential tokenization → `FAM-0001` |
| Facility ID | `PHCID`, `ICTC` | Sequential tokenization → `FAM-0001` |
| Clinical Dates | Visit dates, enrollment, lab dates | Date jittering ±15 days |
| Age | `IS_AGE`, `IC_AGE` | Cap at 89 → `"90+"` |
| Location | Municipality, village, district | Pseudonymization |
| Hospital/Facility Type | `IC_CLINICSP`, `TC_CENTERSP` | Generalization → Government/Private/Other |

### Sensitive Demographics (discrimination risk)
| Type | Examples | Action |
|------|----------|--------|
| Religion | `RELIG` fields | **Drop** (column removed entirely) |
| Caste/Tribe | `CASTE`, `TRIBE`, `COMMUNITY` | **Drop** (column removed entirely) |
| Language | `IC_LANGUAGE`, `MOTHER_TONGUE` | **Drop** (column removed entirely) |
| Marital Status | `MARISTAT`, `MARIT` | Generalization → Married/Single/Other |
| Education | `SCHOOL`, `EDUC` | Generalization → None/Primary/Secondary/Higher |
| Occupation | `IC_JOB`, `IC_JOBSP` | Generalization → Employed/Self-employed/Unemployed/Not-working |
| Income | `IC_HHINCOME` | Generalization → Low/Low-Medium/Medium/Medium-High/High |

### Staff/System Identifiers
| Type | Examples | Action |
|------|----------|--------|
| Staff Names/IDs | `created_by`, `investigator_name` | **Drop** (column removed entirely) |
| Signatures | `IS_SIGN`, `CC_SIGN` | **Drop** (column removed entirely) |
| Person Initials | `IS_INIT`, `TC_INITIAL` | **Drop** (column removed entirely) |
| Lab Tech IDs | `LINTTECH`, `LOUTTECH` | **Drop** (column removed entirely) |
| Collector IDs | `COLLTID`, `SC_PROCID` | **Drop** (column removed entirely) |
| System Timestamps | `Time_Stamp`, `created_at` | **Drop** (column removed entirely) |

---

## 3. Architecture Overview & Data Flow

### Complete Data Flow Diagram

```
  ┌───────────────────────────────────────────────────────────────────┐
  │                          RAW DATA ZONE                            │
  │                     data/raw/{STUDY_NAME}/                        │
  │   ┌─────────────┐  ┌──────────────────┐  ┌───────────────────┐   │
  │   │  datasets/   │  │ annotated_pdfs/  │  │ data_dictionary/  │   │
  │   │ (Excel/CSV)  │  │    (PDF files)   │  │   (Excel file)    │   │
  │   │ ⚠️ CONTAINS  │  │  📄 No PHI       │  │  📄 No PHI        │   │
  │   │    PHI!      │  │  (clinical docs) │  │  (field defs)     │   │
  │   └──────┬───────┘  └────────┬─────────┘  └────────┬──────────┘   │
  │          │                   │                      │              │
  └──────────┼───────────────────┼──────────────────────┼──────────────┘
             │                   │                      │
             ▼                   │                      │
  ┌──────────────────────┐       │                      │
  │  Step 1: Dataset     │       │                      │
  │  Extraction          │       │                      │
  │  (extract_dataset.py)│       │                      │
  │  Excel→JSONL         │       │                      │
  │  ⚠️ RAW JSONL (PHI)  │       │                      │
  └──────────┬───────────┘       │                      │
             │                   │                      │
             ▼                   │                      │
  ┌──────────────────────────────┼──────────────────────┼──────────┐
  │  Step 3: PHI SANITIZER      │                      │          │
  │  (phi_sanitizer.py)         │                      │          │
  │  ┌────────────────────────────────────────────────────────┐   │
  │  │ 13-PHASE DE-IDENTIFICATION PIPELINE                    │   │
  │  │                                                        │   │
  │  │  Phase 1:  File Exclusion (staff files, junk)          │   │
  │  │  Phase 2:  Column Drop (batch/scan metadata)           │   │
  │  │  Phase 3:  Metadata Passthrough (_provenance, etc.)    │   │
  │  │  Phase 4:  Sequential Tokenization (SUBJ/FAM IDs)     │   │
  │  │  Phase 5:  Date Jittering (±15 days, deterministic)    │   │
  │  │  Phase 6:  Age Capping (>89 → "90+")                   │   │
  │  │  Phase 7:  Small-Cell Suppression (cap counts ≤5)      │   │
  │  │  Phase 8:  Death-Date Masking (year only)              │   │
  │  │  Phase 9:  DOB Masking (year only)                     │   │
  │  │  Phase 10: Generalization (demographics → broad bands) │   │
  │  │  Phase 11: Pseudonymization (remaining IDs → hash tags)  │   │
  │  │  Phase 12: Regex + Presidio Sweep (free-text PHI)      │   │
  │  │  Phase 13: Audit & Reporting                           │   │
  │  └────────────────────────────────────────────────────────┘   │
  │                                                                │
  │  Outputs:                                                      │
  │  ┌──────────────┐  ┌──────────────┐  ┌────────────────────┐   │
  │  │  Clean JSONL  │  │ Audit Report │  │ Encrypted Keyvault │   │
  │  │  (no PHI)     │  │ (hashes only)│  │ (AES-256-GCM)     │   │
  │  └──────┬────────┘  └──────┬───────┘  └────────┬───────────┘   │
  └─────────┼──────────────────┼────────────────────┼──────────────┘
            │                  │                    │
            ▼                  ▼                    ▼
  ┌─────────────────────────────────────────────────────────────────┐
  │                      OUTPUT ZONE                                 │
  │                  output/{STUDY_NAME}/                             │
  │                                                                  │
  │   ┌──────────────────────┐    ┌─────────────────┐               │
  │   │  trio_bundle/        │    │  audit/          │               │
  │   │  ├── datasets/       │    │  └── phi_report  │               │
  │   │  │   (CLEAN JSONL)   │    │      .json       │               │
  │   │  ├── pdf_extractions/│    └─────────────────┘               │
  │   │  └── data_dictionary │                                       │
  │   │      _mappings/      │    ┌─────────────────┐               │
  │   └──────────┬───────────┘    │  keyvault/       │               │
  │              │                │  ├── .vault_key   │  🔒 ENCRYPTED │
  │              │                │  └── phi_mapping  │  🔒 NEVER IN  │
  │              │                │      .enc         │  🔒 LLM PATH  │
  │              │                └─────────────────┘               │
  │              ▼                                                   │
  │   ┌──────────────────────┐                                       │
  │   │  chunks/ → index/    │                                       │
  │   │  (FAISS IndexFlatIP) │                                       │
  │   └──────────┬───────────┘                                       │
  └──────────────┼───────────────────────────────────────────────────┘
                 │
                 ▼
  ┌─────────────────────────────────────────────────────────────────┐
  │                    QUERY-TIME PATH                               │
  │                                                                  │
  │   User Question                                                  │
  │        │                                                         │
  │        ▼                                                         │
  │   ┌──────────────────┐    BLOCKED?                               │
  │   │ PHI Gate Check 1 │───────────→ ⚠️ "Question blocked"         │
  │   │ (on question)    │                                           │
  │   └────────┬─────────┘                                           │
  │            │ PASS                                                │
  │            ▼                                                     │
  │   ┌──────────────────┐                                           │
  │   │ Retrieve Evidence│  (from clean FAISS index only)            │
  │   │ (top-k chunks)   │                                           │
  │   └────────┬─────────┘                                           │
  │            │                                                     │
  │            ▼                                                     │
  │   ┌──────────────────┐    BLOCKED?                               │
  │   │ PHI Gate Check 2 │───────────→ ⚠️ "Evidence blocked"         │
  │   │ (on evidence)    │                                           │
  │   └────────┬─────────┘                                           │
  │            │ PASS                                                │
  │            ▼                                                     │
  │   ┌──────────────────┐                                           │
  │   │  LLM Generation  │  (system prompt + evidence + question)    │
  │   │  (local or API)  │                                           │
  │   └────────┬─────────┘                                           │
  │            │                                                     │
  │            ▼                                                     │
  │   ┌──────────────────┐                                           │
  │   │ Parse + Validate │  (reject hallucinated variables,          │
  │   │ Response         │   validate against registry)              │
  │   └────────┬─────────┘                                           │
  │            │                                                     │
  │            ▼                                                     │
  │     Final Answer (safe, grounded, PHI-free)                      │
  └─────────────────────────────────────────────────────────────────┘
```

---

## 4. File Map — Every Security-Relevant File

### Core Security Package (`scripts/security/`)

| File | Lines | Purpose |
|------|-------|---------|
| `__init__.py` | 81 | Public API surface — exports all security symbols |
| `phi_rules.py` | 1,034 | **Single source of truth** for all PHI patterns, field rules, generalization maps |
| `phi_sanitizer.py` | 955 | **13-phase offline de-identification pipeline** |
| `phi_gate.py` | 216 | **Query-time PHI scanner** (blocking + warn-only) |
| `keyvault.py` | 169 | **AES-256-GCM encrypted storage** for PHI mapping artifacts |
| `zone_guard.py` | 194 | **Filesystem boundary enforcement** (raw/clean/keyvault zones) |
| `clinical_allowlist.py` | 788 | **False-positive suppression** — clinical vocabulary + Indian/English name lists |

### Configuration

| File | Purpose |
|------|---------|
| `config.py` | `PHI_JURISDICTION`, `PHI_PRESIDIO_ENABLED`, `PHI_PRESIDIO_THRESHOLD`, zone paths |
| `config/config.yaml` | YAML-based jurisdiction + Presidio settings |
| `.env.example` | Template for `PHI_JURISDICTION`, `PHI_PRESIDIO_ENABLED`, `PHI_PRESIDIO_THRESHOLD` |

### Pipeline Integration

| File | Purpose |
|------|---------|
| `main.py` | Orchestrates Step 3 (PHI Sanitization) in the overall pipeline |
| `scripts/api/query_pipeline.py` | Executes dual PHI gate checks at query time |
| `scripts/extraction/extract_dataset.py` | Extracts raw datasets (warns about PHI in output) |
| `scripts/utils/logging_system.py` | `phi_audit_event()` — structured PHI audit logging |

### Documentation

| File | Purpose |
|------|---------|
| `docs/phi_jurisdiction.md` | Jurisdiction configuration and architecture docs |
| `docs/security_review.md` | Security invariant verification matrix |
| `.gitignore` | PHI-specific exclusion rules (Section 10 & 14) |

### Tests

| File | Purpose |
|------|---------|
| `tests/security/test_phi_pipeline.py` | Full PHI pipeline tests |
| `tests/security/test_phi_jurisdiction.py` | Jurisdiction-specific pattern tests |
| `tests/security/test_phi_indian_edge_cases.py` | India-specific edge cases (Aadhaar, PAN, etc.) |
| `tests/security/test_clinical_free_text.py` | Clinical allowlist false-positive tests |
| `tests/security/test_prompt_injection.py` | Prompt injection attack tests |
| `tests/security/test_zone_guard.py` | Zone boundary enforcement tests |

---

## 5. The PHI Rules Registry (`phi_rules.py`)

**File:** `scripts/security/phi_rules.py` (1,034 lines)  
**Role:** The **single source of truth** for every PHI detection rule. No other module defines PHI patterns.

### 5.1 Architecture Principles

1. **Pure data module** — no side effects, no I/O, no state
2. **Jurisdiction-aware** — rules are tagged `IN` (India) or `US` (United States) or `COMMON`
3. **Priority ordering** — field rules checked top-to-bottom, first match wins
4. **Three pattern types:** blocking (high-confidence), warn-only (heuristic), field-name rules

### 5.2 Global Parameters

```
DATE_JITTER_DAYS = 15      # Maximum ±days for per-subject deterministic date jitter
AGE_CAP_THRESHOLD = 89     # Ages strictly above this are capped
AGE_CAP_LABEL = "90+"      # Replacement label for capped ages
```

### 5.3 Pattern Types

```
┌─────────────────────────────────────────────────────────────────┐
│                    PATTERN REGISTRY STRUCTURE                     │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  BLOCKING PATTERNS (high-confidence → request blocked)           │
│  ├── COMMON: SSN, PHONE, EMAIL, URL, MRN, IP, DATE_ISO,         │
│  │           PERSON_NAME_PREFIX                                  │
│  ├── INDIA:  AADHAAR, PAN, EPIC_VOTER_ID, INDIAN_DL,            │
│  │           INDIAN_PASSPORT, INDIAN_PHONE, INDIAN_PIN           │
│  └── US:     MBI, DEA, ZIP_FULL                                  │
│                                                                  │
│  WARN-ONLY PATTERNS (logged but not blocked)                     │
│  ├── COMMON: NUMERIC_ID, DATE_MDY, PERSON_NAME                  │
│  ├── INDIA:  RATION_CARD                                         │
│  └── US:     ZIP5, HEALTH_PLAN_ID                                │
│                                                                  │
│  FIELD-NAME RULES (~200+ rules, first-match-wins)                │
│  ├── COMMON: Subject IDs, Family IDs, names, initials,           │
│  │           signatures, staff IDs, lab IDs, dates, ages,        │
│  │           demographics, locations, clinical keep-lists         │
│  ├── INDIA:  Aadhaar, PAN, voter ID, DL, passport, phone,       │
│  │           PIN code, relative names, ration card               │
│  └── US:     Health plan, account number, device ID,             │
│              biometric, photo reference, ZIP code                 │
│                                                                  │
│  GENERALIZATION MAPS                                              │
│  ├── MARITAL_GENERALIZATION    (→ Married/Single/Other)           │
│  ├── EDUCATION_GENERALIZATION  (→ None/Primary/Secondary/Higher)  │
│  ├── OCCUPATION_GENERALIZATION (→ Employed/Self-emp/Unemp/Not-wk) │
│  ├── INCOME_GENERALIZATION     (→ Low/Low-Med/Med/Med-High/High)  │
│  └── FACILITY_GENERALIZATION   (→ Government/Private/Other)       │
│                                                                  │
│  FILE EXCLUSIONS                                                  │
│  └── Excel lock files, .DS_Store, hidden files, staff/personnel, │
│      contact lists, passwords, signed consent forms               │
│                                                                  │
│  COLUMN DROP PATTERNS (batch/scan metadata)                       │
│  ├── COMMON: Batch*, Verify_Wks, Suspense_File, Remote_*,        │
│  │           OrigPgSeq, Orig_File                                │
│  ├── INDIA:  ASHA/ANM/Anganwadi worker names                     │
│  └── US:     EHR/EMR IDs                                          │
└─────────────────────────────────────────────────────────────────┘
```

### 5.4 Action Types

| Action | Meaning | Preserves Analytical Utility? |
|--------|---------|-------------------------------|
| `tokenize` | Sequential token: `SUBJ-0001` | ✅ Yes — cross-references preserved |
| `tokenize_family` | Sequential token: `FAM-0001` | ✅ Yes — family grouping preserved |
| `jitter` | ±15 days deterministic shift | ✅ Yes — relative timing preserved |
| `mask_year` | Keep year only (YYYY) | ⚠️ Partial — year preserved |
| `cap` | Age >89 → `"90+"` | ⚠️ Partial — elderly age bands lost |
| `generalize` | Map to broad category | ✅ Yes — broad categories preserved |
| `suppress_small_cell` | Cap count at 5 | ⚠️ Partial — extreme values lost |
| `pseudo` | `[LABEL-A1B2C3D4]` hash tag | ❌ No — value destroyed |
| `drop` | Remove column entirely | ❌ No — column removed |
| `keep` | Pass through unchanged | ✅ Yes — untouched |

### 5.5 Accessor Functions

```python
get_blocking_patterns(jurisdiction="IN")  → PatternList   # High-confidence PHI regex
get_warn_patterns(jurisdiction="IN")      → PatternList   # Heuristic/low-confidence
get_all_patterns(jurisdiction="IN")       → PatternList   # Blocking + warn combined
get_field_rules(jurisdiction="IN")        → FieldRuleList # Column-name rules
get_drop_columns(jurisdiction="IN")       → list[Pattern] # Columns to remove
get_file_exclusions()                     → list[Pattern] # Files to skip
```

Each accessor **merges jurisdiction-specific rules with COMMON rules**, scanning jurisdiction-specific first (higher priority).

---

## 6. The Offline PHI Sanitizer (`phi_sanitizer.py`)

**File:** `scripts/security/phi_sanitizer.py` (955 lines)  
**Role:** The canonical offline de-identification pipeline. Transforms raw dataset JSONL into clean JSONL.

### 6.1 Entry Point

```python
sanitize_raw_jsonl(
    raw_dir,           # Path to raw *.jsonl files
    clean_jsonl_dir,   # Output: output/{study}/trio_bundle/
    audit_dir,         # Output: output/{study}/audit/
    keyvault_dir,      # Output: output/{study}/keyvault/
    salt=None,         # Auto-generated if None
    presidio=True,     # Enable Presidio NER
    jurisdiction=None, # Default: config.PHI_JURISDICTION ("IN")
) → dict[str, Any]    # Audit summary
```

### 6.2 The 13-Phase Pipeline (Record-Level)

Each JSONL record passes through `_sanitize_record()` which applies layers in strict order:

```
┌─────────────────────────────────────────────────────────────────────┐
│              _sanitize_record() — Layer Execution Order              │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  For each (key, value) pair in the record:                           │
│                                                                      │
│  ┌─ Layer 0: COLUMN DROP ─────────────────────────────────────────┐  │
│  │  if key matches drop_patterns → remove, log finding            │  │
│  └────────────────────────────────────────────────────────────────┘  │
│           │ not dropped                                              │
│           ▼                                                          │
│  ┌─ Layer 0b: METADATA PASSTHROUGH ───────────────────────────────┐  │
│  │  if key starts with "_" or is in _METADATA_PASSTHROUGH_KEYS    │  │
│  │  → pass through untouched (prevents regex corruption of ISO    │  │
│  │    timestamps like "2026-03-25T15:54:47.123456+00:00")         │  │
│  │  Protected keys: _provenance, _metadata, extraction_utc,       │  │
│  │    source_file, sheet_name, row_index, study_name, sensitive,  │  │
│  │    pipeline_version, source_type                               │  │
│  └────────────────────────────────────────────────────────────────┘  │
│           │ not metadata                                             │
│           ▼                                                          │
│  ┌─ NESTED DICT RECURSION ────────────────────────────────────────┐  │
│  │  if value is dict → recurse _sanitize_record() on it           │  │
│  └────────────────────────────────────────────────────────────────┘  │
│           │ not dict                                                 │
│           ▼                                                          │
│  ┌─ FIELD RULE LOOKUP ────────────────────────────────────────────┐  │
│  │  _field_action(key, rules) → (phi_category, action) or None    │  │
│  │  Rules checked top-to-bottom, first match wins                 │  │
│  └────────┬───────────────────────────────────────────────────────┘  │
│           │                                                          │
│     ┌─────┼─────────────────────────────────────────────────────┐    │
│     │     ▼                                                     │    │
│     │  action == "tokenize"                                     │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 1: SEQUENTIAL TOKENIZATION                     │ │    │
│     │  │ subject_tokenizer.tokenize(val) → "SUBJ-0001"       │ │    │
│     │  │ Shared across all files in one run                   │ │    │
│     │  │ Mapping stored in keyvault (encrypted)               │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     │                                                           │    │
│     │  action == "tokenize_family"                              │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 1b: FAMILY TOKENIZATION                        │ │    │
│     │  │ family_tokenizer.tokenize(val) → "FAM-0001"         │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     │                                                           │    │
│     │  action == "suppress_small_cell"                          │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 1c: SMALL-CELL SUPPRESSION                     │ │    │
│     │  │ min(int(val), 5) — cap contact counts                │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     │                                                           │    │
│     │  action == "jitter"                                       │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 2: DATE JITTERING                              │ │    │
│     │  │ _jitter_date(val, jitter_days, field_name=key)       │ │    │
│     │  │ Deterministic ±15 days via SHA-256(salt:subject_id)  │ │    │
│     │  │ Same subject → same shift across ALL dates           │ │    │
│     │  │ Midnight timestamps stripped from output             │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     │                                                           │    │
│     │  action == "cap"                                          │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 3: AGE CAPPING                                 │ │    │
│     │  │ if float(val) > 89 → "90+"                           │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     │                                                           │    │
│     │  action == "mask_year"                                    │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 4: YEAR-ONLY MASKING                           │ │    │
│     │  │ _mask_to_year(val) → "1995" (from "15/03/1995")     │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     │                                                           │    │
│     │  action == "drop"                                         │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 5: DROP FIELD                                  │ │    │
│     │  │ Remove key from output entirely                      │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     │                                                           │    │
│     │  action == "generalize"                                   │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 5b: GENERALIZATION                             │ │    │
│     │  │ _generalize_value(val, phi_category)                 │ │    │
│     │  │ Maps to broad categories via lookup tables           │ │    │
│     │  │ E.g., "AGRICULTURAL LABOURER" → "Employed"           │ │    │
│     │  │ E.g., "Married/Living Together" → "Married"          │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     │                                                           │    │
│     │  action == "pseudo"                                       │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 6: PSEUDONYMIZATION                            │ │    │
│     │  │ _pseudo(val, phi_cat, salt)                          │ │    │
│     │  │ SHA-256("{salt}:{label}:{value}") → first 8 hex      │ │    │
│     │  │ Output: "[LOCATION-A1B2C3D4]"                        │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     │                                                           │    │
│     │  action == "keep"                                         │    │
│     │  ┌──────────────────────────────────────────────────────┐ │    │
│     │  │ Layer 8: KEEP AS-IS                                  │ │    │
│     │  │ Clinical indicators passed through unchanged         │ │    │
│     │  │ E.g., IS_SEX, EE_DIED, TB site types                │ │    │
│     │  └──────────────────────────────────────────────────────┘ │    │
│     └───────────────────────────────────────────────────────────┘    │
│           │ no field rule matched                                    │
│           ▼                                                          │
│  ┌─ VALUE-BASED DATE CHECK ───────────────────────────────────────┐  │
│  │  if _value_looks_like_date(val) → jitter or pseudo             │  │
│  └────────────────────────────────────────────────────────────────┘  │
│           │ not a date                                               │
│           ▼                                                          │
│  ┌─ Layer 9: REGEX + PRESIDIO TEXT SWEEP ─────────────────────────┐  │
│  │  _redact_text(val, salt, presidio=True, phi_patterns=...)      │  │
│  │                                                                │  │
│  │  Step A: Clinical free-text guard                              │  │
│  │    if is_clinical_free_text(text) → SKIP all scanning          │  │
│  │    (protects "PATIENT EXPIRED ON 29/09/18" from corruption)    │  │
│  │                                                                │  │
│  │  Step B: Regex pattern matching (recursive)                    │  │
│  │    For each pattern in get_all_patterns(jurisdiction):         │  │
│  │      if match found:                                           │  │
│  │        - Check clinical allowlist (is_clinical_phrase?)        │  │
│  │        - Check name likelihood (looks_like_real_name?)         │  │
│  │        - If genuine PHI → replace with _pseudo(match)          │  │
│  │        - RECURSE (because offsets shift after replacement)     │  │
│  │                                                                │  │
│  │  Step C: Presidio NER (if enabled & available)                 │  │
│  │    AnalyzerEngine.analyze(text, language="en")                 │  │
│  │    For each result with score ≥ 0.6:                           │  │
│  │      - Apply same clinical allowlist guard                     │  │
│  │      - Replace with _pseudo(match)                             │  │
│  └────────────────────────────────────────────────────────────────┘  │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

### 6.3 Key Helper Functions

#### Pseudonymization (`_pseudo`)
```
Input:  value="Chennai", phi_label="LOCATION", salt="abc123..."
Process: SHA-256("abc123...:LOCATION:Chennai") → "A1B2C3D4E5..."
Output: "[LOCATION-A1B2C3D4]"
```
- **Deterministic:** Same input always produces same output (with same salt)
- **One-way:** Cannot reverse the hash to recover original value
- **Salted:** Different salt → different pseudonym (prevents rainbow tables)
- **Note:** Person names are **dropped**, not pseudonymized. Pseudonymization is used for locations, IDs, phones, and other non-name PHI.

#### Sequential Tokenization (`_SequentialTokenizer`)
```
First encounter:  "SUBJ-12345" → "SUBJ-0001"
Second encounter: "SUBJ-67890" → "SUBJ-0002"
Same again:       "SUBJ-12345" → "SUBJ-0001" (consistent)
```
- Maintains internal `dict[str, str]` mapping
- Two separate tokenizers: one for subjects (SUBJ-), one for families (FAM-)
- Mapping stored encrypted in keyvault for potential re-identification

#### Date Jittering (`_compute_jitter_days`)
```
Input:  subject_id="SUBJ-12345", salt="abc123...", max_days=15
Process: SHA-256("abc123...:jitter:SUBJ-12345") → first 8 hex → integer
         integer % 31 - 15 = offset in [-15, +15]
Output: deterministic offset (e.g., -7)

Then: ALL dates for this subject shifted by exactly -7 days
```
- **Per-subject consistency:** Same subject always gets same offset
- **Cross-date consistency:** Visit date, birth date, death date all shift equally
- **Deterministic:** Same (subject, salt) → same offset every run
- **Delegates** format parsing to `scripts/extraction/io/date_parse.py`

#### Generalization (`_generalize_value`)

Five-category system with fallback logic:

```
MARITAL_STATUS:  "Married/Living Together" → "Married"
                 "Never Married"           → "Single"
                 "Widowed"                 → "Other"
                 (unknown)                 → "Unspecified"

EDUCATION:       0 (years)    → "None"
                 1-5 (years)  → "Primary"
                 6-10 (years) → "Secondary"
                 11+ (years)  → "Higher"

OCCUPATION:      "AGRICULTURAL LABOURER" → "Employed"
                 "homemaker"             → "Not-working"
                 "student"               → "Not-working"
                 (any other text)        → "Employed"

INCOME:          CRF code 1   → "Low"
                 CRF code 2   → "Low-Medium"
                 CRF code 3   → "Medium"
                 CRF code 4   → "Medium-High"
                 CRF code 5   → "High"
                 "< 3000 rupees"  → "Low"
```

### 6.4 File-Level Processing (`sanitize_raw_jsonl`)

```
┌────────────────────────────────────────────────────────────────┐
│  sanitize_raw_jsonl() — File Processing Flow                    │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  1. Initialize:                                                 │
│     - Resolve jurisdiction (IN/US)                              │
│     - Load field rules, patterns, drop columns, file exclusions │
│     - Generate salt (secrets.token_hex(16)) if not provided     │
│     - Create Keyvault instance                                  │
│     - Create subject + family tokenizers                        │
│                                                                 │
│  2. Glob all *.jsonl files under raw_dir                        │
│                                                                 │
│  3. For each JSONL file:                                        │
│     ┌─ File exclusion check (staff files, junk) → skip         │
│     │                                                           │
│     ├─ Already-processed check (trio_bundle/, keyvault/) → skip │
│     │                                                           │
│     ├─ Source type detection:                                   │
│     │  ├─ PDF extraction → copy as-is (no PHI in PDFs)         │
│     │  ├─ Non-dataset → copy as-is                              │
│     │  └─ Dataset → FULL DE-IDENTIFICATION                      │
│     │                                                           │
│     └─ For datasets:                                            │
│        a. Read all records                                      │
│        b. Find subject ID key (_find_subject_id_key)            │
│        c. For each record:                                      │
│           - Compute per-subject jitter offset                   │
│           - Run _sanitize_record (all 13 phases)                │
│           - Accumulate findings & dropped columns               │
│        d. Write clean JSONL                                     │
│                                                                 │
│  4. Store encrypted mappings in keyvault:                       │
│     - Salt hash                                                 │
│     - Subject token mapping (hashed original → token)           │
│     - Family token mapping (hashed original → token)            │
│     - All redaction hashes                                      │
│                                                                 │
│  5. Write audit report (phi_report.json):                       │
│     - Timestamp, jurisdiction, pipeline version                 │
│     - Files processed/excluded                                  │
│     - Records sanitized, total redactions                       │
│     - Columns dropped (unique list)                             │
│     - Subjects tokenized count                                  │
│     - Counts by PHI category                                    │
│     - Input/output file hashes (SHA-256)                        │
│     - Config snapshot                                           │
│                                                                 │
│  6. Emit phi_audit_event("sanitize_run")                        │
│                                                                 │
│  7. Return audit summary dict                                   │
└────────────────────────────────────────────────────────────────┘
```

---

## 7. The Query-Time PHI Gate (`phi_gate.py`)

**File:** `scripts/security/phi_gate.py` (216 lines)  
**Role:** Runtime scanner that blocks or warns when PHI-like content appears in user questions or retrieved evidence.

### 7.1 How It Works

```
phi_gate_check(texts, presidio=True, threshold=0.6, jurisdiction="IN")
                │
                ▼
     ┌─ Input Validation ──────────────────────────────┐
     │  _normalize_texts()  — str → list[str]           │
     │  _normalize_jurisdiction() — "in" → "IN"         │
     │  _normalize_threshold() — validate [0.0, 1.0]    │
     └──────────────────────────────────────────────────┘
                │
                ▼
     ┌─ Load Jurisdiction Patterns ─────────────────────┐
     │  blocking_pats = get_blocking_patterns("IN")      │
     │  warn_pats     = get_warn_patterns("IN")          │
     └──────────────────────────────────────────────────┘
                │
                ▼
     For each text in texts:
     ┌─ _scan_regex(text, blocking_pats, warn_pats) ────┐
     │  Returns: (blocking_hits, warn_hits)              │
     │                                                   │
     │  Blocking hits → request WILL be blocked          │
     │  Warn hits → logged only, NOT blocked             │
     └──────────────────────────────────────────────────┘
                │
                ▼ (if presidio=True)
     ┌─ _scan_presidio(text, threshold=0.6) ────────────┐
     │  Presidio AnalyzerEngine.analyze(text, "en")      │
     │  Results above threshold → treated as BLOCKING     │
     │  Returns: list of entity type labels               │
     └──────────────────────────────────────────────────┘
                │
                ▼
     ┌─ Emit Audit Event ──────────────────────────────┐
     │  phi_audit_event("gate_block" or "gate_warn")    │
     │  jurisdiction, blocked, findings                  │
     └──────────────────────────────────────────────────┘
                │
                ▼
     Return PHIGateResult(
         blocked=bool,           # True if ANY blocking hit found
         findings=tuple[str],    # All unique finding labels
         jurisdiction: str       # Jurisdiction used for scan
     )
```

### 7.2 PHIGateResult

```python
@dataclass(frozen=True, slots=True)
class PHIGateResult:
    blocked: bool               # True = request must be stopped
    findings: tuple[str, ...]   # All finding labels (blocking + warn)
    jurisdiction: str           # Jurisdiction used

    def __bool__(self):
        return not self.blocked  # truthy = safe to proceed
```

### 7.3 Tier System

| Tier | Examples (IN) | Behavior |
|------|---------------|----------|
| **Blocking** | AADHAAR, PAN, INDIAN_PHONE, SSN, EMAIL, PHONE, MRN, IP | Request **stopped**, findings logged |
| **Warn-only** | NUMERIC_ID, DATE_MDY, PERSON_NAME, RATION_CARD | Findings **logged**, request proceeds |
| **Presidio** | PERSON, LOCATION, DATE_TIME, PHONE_NUMBER (NER) | Treated as **blocking** if score ≥ 0.6 |

### 7.4 Optional Presidio Layer

- **Graceful degradation:** If `presidio_analyzer` is not installed, `_PRESIDIO_READY = False` and the system works with regex only
- **Import at module level:** Catches `ImportError` silently
- **Threshold configurable:** Via `config.PHI_PRESIDIO_THRESHOLD` (default 0.6)

---

## 8. The AES-GCM Keyvault (`keyvault.py`)

**File:** `scripts/security/keyvault.py` (169 lines)  
**Role:** Encrypted-at-rest storage for PHI-to-pseudonym mapping artifacts.

### 8.1 Architecture

```
output/{STUDY}/keyvault/
├── .vault_key           # 32-byte AES-256 key (chmod 0o600)
└── phi_mapping.enc      # Encrypted JSON mapping artifact
```

### 8.2 Encryption Details

| Property | Value |
|----------|-------|
| Algorithm | AES-256-GCM (AESGCM from `cryptography` library) |
| Key Size | 256 bits (32 bytes) |
| Nonce Size | 96 bits (12 bytes, fresh per save) |
| AAD | Artifact filename (e.g., `phi_mapping.enc`) |
| Key Generation | `AESGCM.generate_key(bit_length=256)` |
| Key Storage | `.vault_key` file, chmod 0o600 |

### 8.3 Security Properties

```
┌────────────────────────────────────────────────────────────────┐
│                     KEYVAULT SECURITY MODEL                     │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ENCRYPTION:                                                    │
│  ├── AES-256-GCM (authenticated encryption)                    │
│  ├── Fresh 12-byte nonce per save (prevents nonce reuse)       │
│  ├── AAD = filename (binds ciphertext to artifact name)        │
│  └── InvalidTag on tampered ciphertext → KeyvaultError         │
│                                                                 │
│  ACCESS CONTROL:                                                │
│  ├── Key file: os.chmod(0o600) — owner read/write only         │
│  ├── Encrypted artifacts: os.chmod(0o600)                      │
│  ├── Zone guard: assert_not_raw() on vault_dir                 │
│  └── Zone guard: assert_output_not_in_data() on vault_dir      │
│                                                                 │
│  ISOLATION:                                                     │
│  ├── Keyvault module NEVER imported by API/RAG/LLM modules     │
│  ├── assert_not_keyvault() enforced on retriever/indexer paths  │
│  └── Query-time code can NEVER read these artifacts             │
│                                                                 │
│  ATOMIC WRITES:                                                 │
│  ├── tempfile.NamedTemporaryFile → write → os.replace           │
│  ├── Crash during write → no corrupted partial file             │
│  └── Sibling temp file in same directory (same filesystem)      │
│                                                                 │
│  VALIDATION:                                                    │
│  ├── Artifact names cannot contain "/" or "\"                    │
│  ├── Artifact names cannot be "." or ".."                       │
│  ├── Path traversal check: resolved path must be within vault   │
│  └── Decrypted payload must be valid JSON object                │
│                                                                 │
└────────────────────────────────────────────────────────────────┘
```

### 8.4 What Gets Stored

```json
{
  "salt_hash": "SHA-256 of the pseudonymization salt",
  "mappings": {
    "redaction_1": "hash_of_original_value",
    "redaction_2": "hash_of_original_value",
    ...
  },
  "subject_token_mapping": {
    "hash_of_original_SUBJID[:12]": "SUBJ-0001",
    "hash_of_original_SUBJID[:12]": "SUBJ-0002",
    ...
  },
  "family_token_mapping": {
    "hash_of_original_FID[:12]": "FAM-0001",
    "hash_of_original_FID[:12]": "FAM-0002",
    ...
  }
}
```

**Critical:** Original values are NEVER stored — only their SHA-256 hashes (first 12 hex chars). The mapping allows authorized re-identification by hashing a candidate value and checking if it matches.

---

## 9. The Zone Guard (`zone_guard.py`)

**File:** `scripts/security/zone_guard.py` (194 lines)  
**Role:** Filesystem boundary enforcement — prevents code from crossing data zone boundaries.

### 9.1 Zone Model

```
┌─────────────────────────────────────────────────────────────────┐
│                       ZONE BOUNDARIES                            │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌─────────────────────────────────────────┐                     │
│  │  RAW ZONE (data/raw/)                   │  🔴 FORBIDDEN       │
│  │  Contains: Original study datasets       │  Never accessible   │
│  │  with PHI. Excel/CSV files.              │  to LLM, indexer,   │
│  │                                          │  or retriever.      │
│  │  Guard: assert_not_raw(path)             │                     │
│  └─────────────────────────────────────────┘                     │
│                                                                  │
│  ┌─────────────────────────────────────────┐                     │
│  │  CLEAN ZONE (output/{STUDY}/trio_bundle/)│  🟢 ALLOWED        │
│  │  Contains: De-identified JSONL, PDFs,    │  Used by chunker,   │
│  │  data dictionary mappings.               │  indexer, retriever. │
│  │                                          │  LLM reads from     │
│  │  Guard: assert_clean_zone(path)          │  index built here.  │
│  └─────────────────────────────────────────┘                     │
│                                                                  │
│  ┌─────────────────────────────────────────┐                     │
│  │  KEYVAULT ZONE (output/{STUDY}/keyvault/)│  🔴 FORBIDDEN       │
│  │  Contains: Encrypted PHI mappings.       │  Never readable by  │
│  │  .vault_key + *.enc files.               │  query/LLM code.    │
│  │                                          │                     │
│  │  Guard: assert_not_keyvault(path)        │                     │
│  └─────────────────────────────────────────┘                     │
│                                                                  │
│  ┌─────────────────────────────────────────┐                     │
│  │  OUTPUT ZONE (output/)                   │  🟡 CONDITIONAL     │
│  │  Contains: All processed artifacts.      │  Allowed for most   │
│  │  Excludes raw and keyvault sub-zones.    │  operations.        │
│  │                                          │                     │
│  │  Guard: assert_output_zone(path)         │                     │
│  └─────────────────────────────────────────┘                     │
│                                                                  │
│  ┌─────────────────────────────────────────┐                     │
│  │  DATA ZONE (data/)                       │  🔴 NO WRITES       │
│  │  Reserved for raw study data only.       │  Processed output   │
│  │  MUST never be written here.            │  MUST go to output/ │
│  │                                          │                     │
│  │  Guard: assert_output_not_in_data(path)  │                     │
│  └─────────────────────────────────────────┘                     │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### 9.2 Guard Functions

| Function | Checks | Raises |
|----------|--------|--------|
| `assert_not_raw(path)` | Path not under `data/raw/` | `ZoneViolationError` |
| `assert_clean_zone(path)` | Path IS under `output/{STUDY}/trio_bundle/` | `ZoneViolationError` |
| `assert_not_keyvault(path)` | Path not under `output/{STUDY}/keyvault/` | `ZoneViolationError` |
| `assert_output_zone(path)` | Path under `output/`, not in raw/keyvault | `ZoneViolationError` |
| `assert_output_not_in_data(path)` | Path not under `data/` | `ZoneViolationError` |
| `validate_paths(paths, ...)` | Batch validation with configurable flags | `ZoneViolationError` |

### 9.3 Where Guards Are Enforced

| Module | Guards Used |
|--------|-------------|
| `keyvault.py` | `assert_not_raw`, `assert_output_not_in_data` |
| `clean_chunker.py` | `assert_not_raw`, `assert_output_zone` (4 guards) |
| `evidence_retriever.py` | `assert_not_raw`, `assert_not_keyvault` |
| `embedder.py` (indexer) | Zone guards on input/output paths |

---

## 10. Clinical Allowlist — False-Positive Suppression (`clinical_allowlist.py`)

**File:** `scripts/security/clinical_allowlist.py` (788 lines)  
**Role:** Prevents clinical vocabulary from being falsely flagged as PHI.

### 10.1 The Problem

The regex pattern `[A-Z][a-z]+ [A-Z][a-z]+` (two capitalized words) matches both:
- ✅ Real names: "John Smith", "Priya Kumar"  
- ❌ Clinical terms: "Blood Pressure", "Adverse Event", "Patient Expired"

Without the allowlist, the sanitizer would destroy clinical data values.

### 10.2 Three-Layer Guard

```
Incoming text match: "Blood Pressure"
          │
          ▼
    ┌─ is_clinical_phrase("blood pressure") ─┐
    │  Checks against 200+ curated phrases    │
    │  "blood pressure" → ✅ MATCH → SKIP     │
    └─────────────────────────────────────────┘

Incoming text match: "Ravi Kumar"
          │
          ▼
    ┌─ is_clinical_phrase("ravi kumar") ──────┐
    │  Not found in clinical phrases           │
    └─────────────┬───────────────────────────┘
                  │ NOT clinical
                  ▼
    ┌─ looks_like_real_name("Ravi Kumar") ────┐
    │  Split: ["ravi", "kumar"]                │
    │  "ravi" → in COMMON_FIRST_NAMES_INDIAN   │
    │  → ✅ REAL NAME → FLAG AS PHI             │
    └─────────────────────────────────────────┘

Incoming text match: "Culture Positive"
          │
          ▼
    ┌─ is_clinical_phrase("culture positive") ┐
    │  "culture positive" → ✅ MATCH → SKIP    │
    └─────────────────────────────────────────┘
```

### 10.3 Data Sets

| Set | Size | Purpose |
|-----|------|---------|
| `CLINICAL_PHRASES` | ~200+ entries | Two-word clinical phrases (frozenset, O(1) lookup) |
| `CLINICAL_SINGLE_WORDS` | ~400+ entries | Single clinical vocabulary words |
| `COMMON_FIRST_NAMES_INDIAN` | ~500 entries | Indian first names (male + female, regional) |
| `COMMON_FIRST_NAMES_ENGLISH` | ~200+ entries | English first names |
| `COMMON_FIRST_NAMES` | Union of both | Combined name set |

### 10.4 Special: Indian Clinical Death Idiom

Indian clinical data frequently uses "expired" to mean "died." The allowlist includes:
```
"patient expired", "patent expired" (misspelling),
"patiant expired" (misspelling), "pateint expired",
"paitent expired", "pt expired", "patient expird",
"patent expird", "patient expierd", "patent expierd"
```

The `is_clinical_free_text()` function protects entire death notation strings (e.g., "PATIENT EXPIRED ON 29/09/18") from regex corruption.

---

## 11. PHI Audit Logging

**File:** `scripts/utils/logging_system.py` → `phi_audit_event()`  
**Log Location:** `.logs/RePORTaLiN/security/phi_audit.log`

### 11.1 Event Types

| Event | Trigger | Contains |
|-------|---------|----------|
| `sanitize_run` | After offline sanitization completes | jurisdiction, redactions count, file/record/column stats |
| `gate_block` | Query-time gate blocks a request | jurisdiction, blocked=True, finding labels |
| `gate_warn` | Query-time gate detects warn-only findings | jurisdiction, blocked=False, finding labels |

### 11.2 Log Format

```json
{
  "timestamp": "2026-03-31T10:30:00+00:00",
  "event": "gate_block",
  "jurisdiction": "IN",
  "blocked": true,
  "findings": ["AADHAAR", "INDIAN_PHONE"]
}
```

### 11.3 Security Rules for Logging

- **NEVER** log raw PHI values
- Log only: finding **labels**, variable **names**, **counts**, **lengths**, **hashes**
- Default: file-only logging (no console noise)
- Verbose/debug: console output prefixed with `[PHI-AUDIT]`

---

## 12. Configuration & Jurisdiction System

### 12.1 Configuration Hierarchy (highest priority first)

```
1. Environment variable:  PHI_JURISDICTION=IN
2. config/config.yaml:    security.phi.jurisdiction: IN
3. config.py default:     PHI_JURISDICTION = "IN"
```

### 12.2 Key Configuration Constants (`config.py`)

| Constant | Default | Description |
|----------|---------|-------------|
| `PHI_JURISDICTION` | `"IN"` | Active jurisdiction (ISO 3166-1 alpha-2) |
| `PHI_PRESIDIO_ENABLED` | `True` | Enable Presidio NER support |
| `PHI_PRESIDIO_THRESHOLD` | `0.6` | Minimum Presidio confidence score |
| `STUDY_KEYVAULT_DIR` | `output/{STUDY}/keyvault/` | Encrypted mapping storage |
| `STUDY_AUDIT_DIR` | `output/{STUDY}/audit/` | PHI audit reports |
| `STUDY_CLEAN_DIR` | `output/{STUDY}/trio_bundle/` | Clean output zone |
| `RAW_DATA_DIR` | `data/raw/` | Raw PHI data zone |

### 12.3 Jurisdiction Differences

```
┌─────────────────────────────────────────────────────────────────┐
│                  INDIA (IN) vs UNITED STATES (US)                │
├──────────────────────┬──────────────────────────────────────────┤
│  INDIA (IN)          │  UNITED STATES (US)                      │
├──────────────────────┼──────────────────────────────────────────┤
│  Framework: DPDPA    │  Framework: HIPAA Safe Harbor             │
│  2023                │                                          │
├──────────────────────┼──────────────────────────────────────────┤
│  Blocking patterns:  │  Blocking patterns:                      │
│  - Aadhaar           │  - MBI (Medicare)                        │
│  - PAN               │  - DEA number                            │
│  - EPIC_VOTER_ID     │  - ZIP+4                                 │
│  - Indian DL         │                                          │
│  - Indian Passport   │  Warn patterns:                          │
│  - Indian Phone      │  - ZIP5                                  │
│  - Indian PIN code   │  - Health Plan ID                        │
│                      │                                          │
│  Warn patterns:      │  Field rules:                            │
│  - Ration card       │  - Health plan ID                        │
│                      │  - Account number                        │
│  Field rules:        │  - Device/serial ID                      │
│  - Aadhaar field     │  - Biometric identifiers                 │
│  - PAN field         │  - Photo references                      │
│  - Voter ID field    │  - ZIP code fields                       │
│  - DL field          │                                          │
│  - Passport field    │  Drop columns:                           │
│  - Mobile/phone      │  - EHR/EMR IDs                           │
│  - PIN code          │                                          │
│  - Relative names    │                                          │
│  - Ration card       │                                          │
│                      │                                          │
│  Drop columns:       │                                          │
│  - ASHA/ANM/         │                                          │
│    Anganwadi workers │                                          │
├──────────────────────┼──────────────────────────────────────────┤
│  COMMON (both):      │                                          │
│  SSN, PHONE, EMAIL, URL, MRN, IP, DATE_ISO,                    │
│  PERSON_NAME_PREFIX, Subject IDs, Family IDs,                   │
│  Names, Initials, Signatures, Staff IDs, Lab IDs,               │
│  Dates, Ages, Demographics, Locations                           │
└─────────────────────────────────────────────────────────────────┘
```

---

## 13. Pipeline Integration (`main.py`)

**Step 3** in the overall pipeline invokes PHI sanitization:

```
main.py --pipeline
    │
    ├── Step 0:  Dictionary Loading
    ├── Step 1:  Dataset Extraction (Excel → raw JSONL) ⚠️ produces PHI
    ├── Step 1b: PDF Extraction
    ├── Step 2:  Trio Bundle Building
    │
    ├── Step 3:  PHI SANITIZATION  ◄── THIS IS THE KEY STEP
    │   │
    │   ├── Input:  Secure temp workspace (raw JSONL from Step 1)
    │   ├── Output: output/{STUDY}/trio_bundle/datasets/ (clean JSONL)
    │   ├── Output: output/{STUDY}/audit/phi_report.json
    │   ├── Output: output/{STUDY}/keyvault/phi_mapping.enc
    │   │
    │   └── Step caching:
    │       - Input hashes compared to previous run
    │       - If unchanged → "⏭ Step 3: PHI Sanitization — skipped"
    │       - save_step_manifest("phi_sanitization", ...)
    │
    ├── Step 4:  Variable Registry Building
    ├── Step 5:  Chunking
    └── Step 6:  Index Building (FAISS)
```

---

## 14. Query Pipeline Integration (`query_pipeline.py`)

The query pipeline enforces **dual PHI gate checks**:

```python
def execute_query(question, index_dir, registry_path, llm_generate, ...):
    # ── Step 1: PHI gate on user question ──
    gate_q = phi_gate_check(question, presidio=presidio)
    if gate_q.blocked:
        return "⚠️ Your question was blocked by the PHI safety gate."

    # ── Step 2: Retrieve clean evidence ──
    evidence = retrieve_evidence(question, index_dir, top_k=15)

    # ── Step 3: PHI gate on evidence ──
    gate_e = phi_gate_check(evidence.texts, presidio=presidio)
    if gate_e.blocked:
        return "⚠️ Retrieved evidence was blocked by the PHI safety gate."

    # ── Step 4: Compute allowed variables ──
    # ── Step 5: Build prompt + call LLM ──
    # ── Step 6-9: Parse, validate, return ──
```

This ensures:
1. **User cannot inject PHI** into a question (e.g., pasting an Aadhaar number)
2. **Evidence leakage caught** if any PHI somehow survived sanitization
3. **Double barrier** — even if one gate fails, the other catches it

---

## 15. Git-Level PHI Protection (`.gitignore`)

The `.gitignore` has **two critical PHI sections**:

### Section 10: De-identification & PHI/PII
```
*_mappings.json              # PHI→pseudonym relationships
*_mappings.json.enc          # Encrypted mappings
*_deidentification_key.key   # Encryption keys
*_deidentification_audit.json
output/deidentified/mappings/
output/datasets/
*_phi.json                   # Any PHI-marked files
*_pii.json
*_sensitive.*
phi_report.json              # Audit artifacts
phi_report_*.json
```

### Section 14: Canonical Data Zones
```
data/raw/**                  # ALL raw study data (contains PHI)
output/                      # All processed artifacts
```

This ensures **no PHI-containing artifact** can be accidentally committed to version control.

---

## 16. Security Invariants — The Six Non-Negotiable Rules

These are verified in `docs/security_review.md` and enforced across the codebase:

| # | Invariant | Enforcement Mechanism | Status |
|---|-----------|----------------------|--------|
| 1 | **Raw data (PHI) never accessible to LLM** | `zone_guard.assert_not_raw()` in chunker, retriever; API never imports raw paths | ✅ |
| 2 | **Only clean evidence sent to LLM** | Clean-zone checks in chunking/indexing; query pipeline retrieves from clean index only | ✅ |
| 3 | **Keyvault never readable by LLM runtime** | `assert_not_keyvault()` on retrieval/index paths; keyvault outside API/RAG/LLM import graph | ✅ |
| 4 | **Two PHI gates (question + evidence)** | `query_pipeline.py` Steps 1 & 3 both call `phi_gate_check()` before LLM | ✅ |
| 5 | **Logs never contain raw sensitive text** | Logger uses labels, counts, hashes only — no raw PHI values | ✅ |
| 6 | **Indexer/retriever hard-fail on raw data** | `assert_not_raw()` + `assert_output_zone()` on all input paths | ✅ |

---

## 17. End-to-End Flowcharts

### 17.1 A Single Record's Journey Through De-Identification

```
ORIGINAL RECORD (raw):
{
  "SUBJID": "12345",
  "IS_BIRTHDAT": "15/03/1985",
  "IC_AGE": 95,
  "IS_SEX": "Male",
  "IC_LANGUAGE": "Tamil",
  "IC_MARISTAT": "Married/Living Together",
  "IC_JOB": "AGRICULTURAL LABOURER",
  "IC_HHINCOME": "< 3000 rupees",
  "PHCID": "LPT",
  "IS_CONTACTS": 12,
  "IC_CLINICSP": "JIPMER Outpatient",
  "IS_SIGN": "Dr. Priya Kumar",
  "Time_Stamp": "2025-01-15 10:30:00",
  "_provenance": {"source_file": "enrollment.xlsx"}
}
          │
          ▼ (13-phase pipeline)
          
SANITIZED RECORD (clean):
{
  "SUBJID": "SUBJ-0001",                              ← tokenized
  "IS_BIRTHDAT": "1985",                               ← masked to year only
  "IC_AGE": "90+",                                     ← capped (95 > 89)
  "IS_SEX": "Male",                                    ← kept (clinical)
                                                       ← IC_LANGUAGE DROPPED
  "IC_MARISTAT": "Married",                            ← generalized
  "IC_JOB": "Employed",                               ← generalized
  "IC_HHINCOME": "Low",                               ← generalized
  "PHCID": "FAM-0001",                                ← family tokenized
  "IS_CONTACTS": 5,                                    ← small-cell suppressed
  "IC_CLINICSP": "Government",                         ← generalized
                                                       ← IS_SIGN DROPPED
                                                       ← Time_Stamp DROPPED
  "_provenance": {"source_file": "enrollment.xlsx"}    ← passthrough
}
```

### 17.2 Query-Time PHI Detection Flow

```
User types: "What are the outcomes for patients with Aadhaar 1234 5678 9012?"
     │
     ▼
PHI Gate Check 1 (on question):
  Regex scan: AADHAAR pattern matches "1234 5678 9012"
  → blocking_hits = ["AADHAAR"]
  → blocked = True
     │
     ▼
Response: "⚠️ Your question was blocked by the PHI safety gate."
          "PHI detected in question: AADHAAR"
```

```
User types: "What are the TB treatment outcomes?"
     │
     ▼
PHI Gate Check 1 (on question):
  Regex scan: no blocking patterns match
  Warn scan: possible PERSON_NAME on "Treatment Outcomes"?
    → Not flagged (two-word heuristic)
  → blocked = False
     │
     ▼
Retrieve evidence from FAISS index (clean data only)
     │
     ▼
PHI Gate Check 2 (on evidence):
  Scan all retrieved chunks for PHI patterns
  → blocked = False (clean data has no PHI)
     │
     ▼
LLM generates answer using clean evidence
     │
     ▼
Parse, validate, return grounded answer
```

---

## 18. PHI Variable Classification Table

Complete classification of all PHI types handled, from `phi_rules.py`:

| PHI Category | Action | Field Pattern Examples | Risk Level |
|---|---|---|---|
| `SUBJECT_ID` | tokenize | `SUBJID`, `NC_SUBJID`, `SUBJID2`, `SUBJID_1` | 🔴 Direct |
| `FAMILY_ID` | tokenize_family | `FID`, `FID2`, `CM_FID`, `NC_FID` | 🟡 Indirect |
| `FACILITY_ID` | tokenize_family | `PHCID`, `ICTC` | 🟡 Indirect |
| `CO_ENROLL_ID` | pseudo | `COE_COENRLID`, `COE_COENRLID2` | 🟡 Indirect |
| `CASE_ID` | pseudo | `CSID` | 🟡 Indirect |
| `SITE_ID` | **drop** | `*TUID*`, `*DMCID*` | 🟡 Indirect |
| `PERSON_NAME` | **drop** | `*_NAME`, `First_Name` | 🔴 Direct |
| `RELATIVE_NAME` | **drop** | `father_name`, `spouse_name` | 🔴 Direct |
| `STAFF_NAME` | **drop** | `SC_NAME` | 🟡 Staff |
| `FACILITY_NAME` | **drop** | `*CLINNAME*` | 🟡 Indirect |
| `PERSON_INITIALS` | **drop** | `*_INIT*`, `TC_INITIAL` | 🔴 Direct |
| `SIGNATURE` | **drop** | `*_SIGN*`, `COLLSIGN` | 🟡 Staff |
| `STAFF_ID` | **drop** | `created_by`, `investigator_name` | 🟡 Staff |
| `LAB_TECH` | **drop** | `LINTTECH`, `LOUTTECH` | 🟡 Staff |
| `COLLECTOR_ID` | **drop** | `COLLTID`, `SC_PROCID` | 🟡 Staff |
| `DOB` | mask_year | `IS_BIRTHDAT`, `IC_BIRTHDAT` | 🔴 Direct |
| `AGE` | cap | `IS_AGE`, `IC_AGE`, `HC_AGE` | 🟡 Indirect |
| `DATE_CLINICAL` | jitter | `*DAT*`, `*DATE*`, `*DT` (hundreds of fields) | 🟡 Indirect |
| `DEATH_DATE` | mask_year | `FA_DTHDAT`, `AE_DEATHDAT` | 🔴 Direct |
| `DEATH_PLACE` | **drop** | `PLACE_OF_DEATH` | 🟡 Indirect |
| `DEATH_SOURCE` | **drop** | `DTHSRC`, `DTHCAUSSP` | 🟡 Indirect |
| `SYSTEM_TIMESTAMP` | **drop** | `Time_Stamp`, `created_at` | 🟡 System |
| `SPECIMEN_TIMESTAMP` | **drop**drop** | `LINTIM`, `COLLTIM` | 🟡 System |
| `MARITAL_STATUS` | generalize | `MARISTAT`, `MARIT` | 🟠 Sensitive |
| `RELIGION` | **drop** | `RELIG` | 🟠 Sensitive |
| `CASTE` | **drop** | `CASTE`, `TRIBE`, `COMMUNITY` | 🔴 Sensitive |
| `LANGUAGE` | **drop** | `IC_LANGUAGE`, `MOTHER_TONGUE` | 🟠 Sensitive |
| `EDUCATION` | generalize | `SCHOOL*`, `EDUC*` | 🟠 Sensitive |
| `OCCUPATION` | generalize | `IC_JOB`, `IC_JOBSP` | 🟠 Sensitive |
| `INCOME` | generalize | `IC_HHINCOME` | 🟠 Sensitive |
| `LABOUR_HOURS` | **drop** | `IC_HOMEHOUR`, `IC_HOMETIME` | 🟠 Sensitive |
| `FACILITY_TYPE` | generalize | `IC_CLINIC*`, `RE_CLINIC*`, `TC_CENTER*` | 🟡 Indirect |
| `LOCATION` | pseudo | `IS_MUNIC`, `VILLAGE`, `DISTRICT` | 🟡 Indirect |
| `CONTACT_COUNT` | suppress_small_cell | `IS_CONTACTS` | 🟡 Indirect |
| `LAB_ID` | pseudo | `LABID`, `REFID`, `XLABID` | 🟡 Indirect |
| `PHONE` | pseudo | `mobile_no`, `phone_number` | 🔴 Direct |
| `FREE_TEXT_PHI` | pseudo | `*COMMENT*`, `*REMARK*`, `WITHDRAWEXPLAIN` | 🟡 Variable |
| `TB_INCIDENCE_ID` | pseudo | `TBINCID` | 🟡 Indirect |
| `MEDICATION_ID` | pseudo | `ARTIDN`, `DIAIDN` | 🟡 Indirect |
| `FORM_ID` | pseudo | `FormID*`, `Form_Id` | 🟡 System |
| `CRF_TRACKING` | **drop** | `audit_trail`, `session_id`, `ip_address` | 🟡 System |
| `STUDY_ID` | pseudo | `COE_PROTOCOL`, `COE_SPONSOR` | 🟡 Indirect |
| `AADHAAR` (IN) | pseudo | Aadhaar number fields | 🔴 Direct |
| `PAN` (IN) | pseudo | PAN card fields | 🔴 Direct |
| `EPIC_VOTER_ID` (IN) | pseudo | Voter ID fields | 🔴 Direct |

**Clinical fields marked `keep`:** SEX, death indicators, ration category, TB site type, visit labels, age estimation, gestational age, dose grids, clinical lab values (CBC, CXR, ZN, CM, DST), medication fields, adverse events, specimen collection, and 100+ more.

---

## 19. De-Identification Technique Details

### 19.1 Pseudonymization Algorithm

```python
def _pseudo(value: str, phi_label: str, salt: str) -> str:
    digest = hashlib.sha256(
        f"{salt}:{phi_label}:{value}".encode()
    ).hexdigest()[:8].upper()
    return f"[{phi_label}-{digest}]"
```

**Properties:**
- **Deterministic:** Same (salt, label, value) → same pseudonym
- **Collision-resistant:** 8 hex chars = 32 bits = 1 in 4.3 billion collision probability
- **Category-tagged:** Output includes PHI type label for debugging
- **One-way:** SHA-256 cannot be reversed without brute-force

### 19.2 Date Jittering Algorithm

```python
def _compute_jitter_days(subject_id, salt, max_days=15):
    h = hashlib.sha256(f"{salt}:jitter:{subject_id}".encode()).hexdigest()
    raw = int(h[:8], 16)               # 32-bit integer
    offset = (raw % (2 * max_days + 1)) - max_days  # [-15, +15]
    return offset
```

**Properties:**
- **Per-subject consistency:** All dates for one subject shift by the same amount
- **Deterministic:** Same (salt, subject_id) → same offset
- **Uniform distribution:** Offset spans [-15, +15] with near-uniform probability
- **Analytical preservation:** Relative timing between events preserved exactly

### 19.3 Sequential Tokenization

```python
class _SequentialTokenizer:
    def tokenize(self, original: str) -> str:
        key = str(original).strip()
        if key not in self._map:
            self._counter += 1
            self._map[key] = f"{self._prefix}-{self._counter:04d}"
        return self._map[key]
```

**Properties:**
- **Consistent within run:** Same ID always maps to same token
- **Cross-reference preserved:** SUBJ-0001 appears in all forms for that subject
- **Two separate series:** SUBJ- for subjects, FAM- for families
- **Mapping encrypted:** Stored in keyvault for potential re-identification

---

## 20. Attack Surface & Threat Model

### 20.1 Threats Mitigated

| Threat | Mitigation |
|--------|------------|
| **LLM reads raw PHI** | Zone guard blocks raw data access; only clean index is queried |
| **PHI leaks into LLM prompt** | Dual PHI gate (question + evidence) blocks before LLM call |
| **PHI in version control** | `.gitignore` sections 10 & 14 block all PHI artifacts |
| **Re-identification via keyvault** | AES-256-GCM encryption; keyvault zone isolated from LLM runtime |
| **Re-identification via demographics** | Generalization (marital, education, income, occupation); small-cell suppression |
| **Re-identification via dates** | ±15 day jitter; DOB/death masked to year only |
| **Re-identification via age** | Ages >89 capped to "90+" |
| **Staff identity exposure** | Names, initials, signatures, IDs all **dropped** (columns removed entirely) |
| **Prompt injection with PHI** | PHI gate scans user input before processing |
| **False positive on clinical data** | Clinical allowlist with 200+ phrases + 700+ Indian/English names |
| **Logs leaking PHI** | Structured logging uses labels/hashes only, never raw values |
| **Cross-study linkage** | Per-run salt; sequential tokens reset per run |

### 20.2 Accepted Risks

```
┌────────────────────────────────────────────────────────────────┐
│  ACCEPTED RISKS — KNOWN VULNERABILITIES                        │
├────────────────────────────────────────────────────────────────┤
│                                                                │
│  1. PDF parser difference (pypdf vs PyMuPDF)                   │
│     - Impact: Potential parsing differences for PDF evidence    │
│     - Mitigation: Both libraries produce similar outputs;      │
│       manual spot-checks on critical PDFs                      │
│                                                                │
│  2. Legacy `deidentify.py` uses Fernet not AES-GCM             │
│     - Impact: Legacy code path not using current encryption    │
│     - Mitigation: This path is deprecated; all new work uses   │
│       the canonical AES-GCM path                              │
│                                                                │
│  3. Presidio not always available                              │
│     - Impact: Reduced PHI detection accuracy if regex-only    │
│     - Mitigation: Regex patterns cover 95%+ of cases;         │
│       Presidio adds additional safety net                     │
│                                                                │
└────────────────────────────────────────────────────────────────┘
```

## 21. Testing Coverage

### Test Files

| Test File | Focus |
|-----------|-------|
| `test_phi_pipeline.py` | Full end-to-end sanitization pipeline |
| `test_phi_jurisdiction.py` | Pattern registry per jurisdiction |
| `test_phi_indian_edge_cases.py` | India-specific: Aadhaar, PAN, voter ID, phone, PIN |
| `test_clinical_free_text.py` | Clinical allowlist correctness |
| `test_prompt_injection.py` | Adversarial prompt injection attacks |
| `test_zone_guard.py` | Zone boundary enforcement |
| `test_pipeline_e2e.py` | End-to-end pipeline including sanitization |

### What's Tested

- ✅ All PHI types correctly detected and handled
- ✅ All actions (tokenize, jitter, cap, generalize, pseudo, drop, keep) work correctly
- ✅ Jurisdiction-specific patterns (IN vs US) produce correct results
- ✅ Indian identifiers (Aadhaar 12-digit, PAN alphanumeric, etc.) detected
- ✅ Clinical vocabulary NOT falsely flagged
- ✅ Zone violations correctly raise `ZoneViolationError`
- ✅ Keyvault encryption/decryption round-trips
- ✅ Prompt injection attempts blocked
- ✅ Audit reports contain correct counts and hashes (never raw values)

---

## 22. Appendix: File-by-File Reference

### `scripts/security/phi_rules.py` (1,034 lines)
- Lines 1–56: Module docstring with complete variable classification table
- Lines 57–81: Exports and type aliases
- Lines 82–100: Global parameters (DATE_JITTER_DAYS, AGE_CAP_THRESHOLD)
- Lines 101–134: File exclusion patterns
- Lines 134–245: Column drop patterns (policy: most commented out, keep + mask)
- Lines 246–280: Common blocking + warn-only regex patterns
- Lines 280–700: Common field rules (~200+ entries, first-match-wins)
- Lines 700–800: Broad catch-all clinical keep rules
- Lines 800–840: India-specific blocking/warn/field patterns
- Lines 840–870: US-specific blocking/warn/field patterns
- Lines 870–980: Generalization maps (marital, education, occupation, income, facility)
- Lines 980–1034: Accessor functions

### `scripts/security/phi_sanitizer.py` (955 lines)
- Lines 1–35: Module docstring with 13-phase overview
- Lines 36–100: Imports, constants, jurisdiction resolution
- Lines 100–140: Metadata passthrough keys, small-cell threshold
- Lines 140–220: `_pseudo()`, `_field_action()`, `_compute_jitter_days()`
- Lines 220–350: `_jitter_date()`, `_mask_to_year()`, `_cap_age()`, `_generalize_value()`, `_SequentialTokenizer`
- Lines 350–460: Column drop/file exclusion checks, `_redact_text()` (regex + Presidio)
- Lines 460–700: `_sanitize_record()` — the core 13-layer record processor
- Lines 700–940: `sanitize_raw_jsonl()` — main entry point, file processing, audit
- Lines 940–955: `_find_subject_id_key()` helper

### `scripts/security/phi_gate.py` (216 lines)
- Lines 1–18: Module docstring
- Lines 19–70: Imports, backward-compatible pattern lists, optional Presidio
- Lines 70–115: `PHIGateResult`, input normalization functions
- Lines 115–145: `_scan_regex()`, `_scan_presidio()`
- Lines 146–216: `phi_gate_check()` — main entry point

### `scripts/security/keyvault.py` (169 lines)
- Lines 1–30: Module docstring, design rules
- Lines 30–80: `Keyvault.__init__()` — key generation/loading, zone guards
- Lines 80–130: Path validation, permission setting, atomic writes
- Lines 130–169: `save()` (encrypt + persist), `load()` (decrypt + validate)

### `scripts/security/zone_guard.py` (194 lines)
- Lines 1–55: Module docstring, zone markers from config
- Lines 55–90: `_is_within()`, `_resolve()`, `ZoneViolationError`
- Lines 90–160: Individual guard functions (`assert_not_raw`, `assert_clean_zone`, etc.)
- Lines 160–194: `validate_paths()` batch validator

### `scripts/security/clinical_allowlist.py` (788 lines)
- Lines 1–28: Module docstring
- Lines 28–260: `CLINICAL_PHRASES` frozenset (~200+ entries)
- Lines 260–400: `CLINICAL_SINGLE_WORDS` frozenset (~400+ entries)
- Lines 400–600: `COMMON_FIRST_NAMES_INDIAN` frozenset (~500 names)
- Lines 600–700: `COMMON_FIRST_NAMES_ENGLISH` frozenset (~200+ names)
- Lines 700–788: `is_clinical_phrase()`, `is_clinical_free_text()`, `looks_like_real_name()` functions

---

## 23. PHI Access Control — Who Can and Cannot Access PHI

### 23.0 Design Philosophy: The "Owner-Key-Home" Model

The guiding principle for PHI access in RePORTaLiN is:

> **"Only the owner has the key, and only the key opens the home.  
> If the key is lost, the home is sealed forever."**

This is analogous to **blockchain-level immutability**: the encrypted PHI vault is useless without its AES-256 key, and the AES-256 keyspace (2²⁵⁶ possibilities) makes brute-force computationally impossible. There is **no backdoor, no master key, no recovery mechanism**. Loss of the key means permanent, irreversible loss of all PHI mapping data.

The system is designed so that:
- **All users** interact with de-identified data only — through the Streamlit UI or API.
- **One privileged role ("Rectifier")** is the sole entity that *could* access PHI mappings, and only through a secure offline channel that requires possession of the cryptographic key.
- The **codebase is open-source safe**: it contains the PHI handling *system* but never retains any actual raw data, mappings, or keys in version control.

### 23.1 Access Control Architecture

PHI access is controlled through **four independent layers**: filesystem zone guards, role-based authentication, AES-256-GCM encryption, and key separation.

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                        PHI ACCESS CONTROL LAYERS                             │
├──────────────────────────────────────────────────────────────────────────────┤
│  Layer 1: Filesystem Zone Guards                                             │
│    ► Zone guard prevents LLM/retrieval/query code from reading raw data     │
│    ► Zone guard prevents any code outside keyvault.py from writing to vault │
│    ► Enforced at runtime by assert_not_raw(), assert_clean_zone(), etc.     │
├──────────────────────────────────────────────────────────────────────────────┤
│  Layer 2: RBAC (Role-Based Access Control)                                   │
│    ► Roles: rectifier (disguised admin), analyst, clinician                  │
│    ► API and Streamlit UI enforce per-role permissions                       │
│    ► No role — including rectifier — has a UI/API code path to raw PHI      │
│    ► The "rectifier" name is intentionally non-obvious (security by naming) │
├──────────────────────────────────────────────────────────────────────────────┤
│  Layer 3: AES-256-GCM Encryption at Rest (PHI Vault)                         │
│    ► All PHI mappings encrypted with AES-256-GCM before touching disk       │
│    ► Fresh 12-byte nonce per save operation (replay-proof)                  │
│    ► Authenticated encryption prevents tampering (AEAD)                     │
│    ► No plaintext PHI mapping ever written to disk                          │
├──────────────────────────────────────────────────────────────────────────────┤
│  Layer 4: Key Separation & "Lost Key = Lost Data"                            │
│    ► The .vault_key (32-byte AES key) is the SOLE means of decryption      │
│    ► Key is written chmod 0600 (owner-only); excluded from version control  │
│    ► No recovery mechanism exists — by design                               │
│    ► Key must be extracted and stored EXTERNALLY by the Rectifier           │
│    ► If key is lost, ALL PHI mappings are permanently irrecoverable         │
└──────────────────────────────────────────────────────────────────────────────┘
```

### 23.2 The Rectifier Role — Design Intent

The term **"Rectifier"** is used instead of "admin" to:
1. **Prevent guessability** — attackers probing login forms will try `admin`/`administrator` first; `rectifier` is non-obvious.
2. **Signal a specific responsibility** — the Rectifier is the code author / data steward who bears sole responsibility for PHI access decisions.
3. **Enforce single-person custody** — only the Rectifier possesses the vault key; no other role or person can access PHI mappings.

| Property | Current State (`admin`) | Target State (`rectifier`) |
|----------|------------------------|---------------------------|
| Role name in `users.json` | `"role": "admin"` | **Must change to** `"role": "rectifier"` |
| Username in `users.json` | `"username": "admin"` | **Must change to** a non-guessable username |
| Role registry in `auth.py` | `ROLES["admin"]` | **Must change to** `ROLES["rectifier"]` |
| Role alias | `{"data_scientist": "analyst"}` | **Must add** `{"admin": "rectifier"}` for backward compatibility |
| PHI vault access | No UI/API path (✅ correct) | Add secure offline CLI with audit (see §24) |

### 23.3 Role Definitions and PHI Relationship

| Role | Permissions | PHI Access | Study Data Access |
|------|------------|------------|-------------------|
| **rectifier** | `view_all_data`, `run_code`, `export_data`, `modify_config`, `view_raw_schema`, `run_pipeline`, `access_analyst_tools`, `manage_users`, `view_audit_logs`, `access_phi_vault` | ✅ **Only via secure offline channel** (see §24). Never through UI/API. Requires possession of the AES vault key. | De-identified data only through UI/API. Raw data only via direct filesystem access. |
| **analyst** | `view_all_data`, `run_code`, `export_data`, `modify_config`, `view_raw_schema`, `run_pipeline`, `access_analyst_tools` | ❌ **No PHI access.** Works only with de-identified data. Cannot access keyvault, raw data, or PHI mappings. | De-identified data only. |
| **clinician** | `view_summarized_data`, `export_reports`, `chat_query` | ❌ **No PHI access.** Read-only access to summarized results and chat. PHI gate scans all LLM I/O. | Summarized/aggregated data only. |

> **Key insight:** Even the Rectifier has NO PHI access through the application UI or API. The `access_phi_vault` permission is a **marker only** — it authorizes use of the offline secure CLI tool, not any web-based access.

### 23.4 Who CAN Access PHI — And How

| Actor | Access Method | Required Credentials | When |
|-------|--------------|---------------------|------|
| **Rectifier (code author)** | Offline secure CLI (`phi_vault_access` tool — see §24) | (1) OS filesystem access, (2) the `.vault_key` 32-byte AES key, (3) Python + `cryptography` lib | Only when regulatory/clinical need requires re-identification |
| **Rectifier (code author)** | Direct filesystem access to `data/raw/` | OS-level read access to the server's raw data directory | During initial data ingestion only; raw data is deleted after sanitization |

### 23.5 Who CANNOT Access PHI — And Why

| Actor | Blocked By | Additional Detail |
|-------|-----------|-------------------|
| **Analyst user (UI/API)** | Zone guard + RBAC | Works only with clean (de-identified) outputs; zone guard blocks raw data paths; no permission grants PHI access |
| **Clinician user (UI/API)** | Zone guard + RBAC + PHI gate | Only sees summarized data and chat responses; PHI gate scans all LLM I/O; most restrictive permission set |
| **Any UI/API user (including Rectifier logged into UI)** | No UI/API endpoint exists | No code path in the entire application exposes `Keyvault.load()`, raw data reading, or PHI mapping retrieval to any web request |
| **LLM (local or remote)** | Zone guard + PHI gate | Zone guard blocks raw data; PHI gate scans question + evidence before LLM call; LLM never sees raw PHI |
| **Vector store / retriever** | Zone guard | Only indexes clean data; `assert_not_raw()` and `assert_not_keyvault()` enforced on every indexing path |
| **Git / version control** | `.gitignore` rules | `data/raw/**`, `output/`, `*.enc`, `.vault_key` — all excluded; no PHI or keys can be committed |
| **Audit logs** | Logging architecture | Structured logging uses labels, SHA-256 hashes, and counts — never raw PHI values |
| **External network** | Local-first architecture | System runs entirely locally; no raw data, keyvault, or keys are transmitted externally |
| **Someone who has the source code only** | No data in source | The repository contains the PHI handling *system* only — no raw data, no keys, no encrypted artifacts, no mappings. Open-sourcing the code reveals zero PHI. |
| **Someone who has the encrypted vault only (no key)** | AES-256-GCM encryption | 2²⁵⁶ keyspace brute-force is computationally infeasible; authenticated encryption prevents partial decryption or tampering |

### 23.6 Authentication Flow and Session Security

```
User → Login Page → argon2id verify (with transparent SHA-256 auto-upgrade)
                  → Rate limiting (exponential back-off after 5 failures)
                  → Role resolved from users.json (rectifier/analyst/clinician)
                  → Session state populated (authenticated, role, display name)
                  → API auth token = Base64(username:password) — raw password NOT stored
                  → Role permissions checked on every protected action
                  → Session timeout enforced (30 min idle auto-logout)
                  → PHI vault access: ONLY via offline CLI, never via session
```

**Security properties:**
- Passwords stored as argon2id hashes in `config/users.json` (auto-upgraded from legacy SHA-256 on first login)
- Timing-safe comparison via argon2-cffi (constant-time internally) and `hmac.compare_digest()` fallback
- Login rate limiting: exponential back-off lockout after 5 consecutive failures
- Session timeout: 30-minute idle auto-logout prevents stale sessions on shared workstations
- Legacy role aliases resolved transparently (`"admin" → "rectifier"`, `"data_scientist" → "analyst"`)
- Plaintext password never persisted in session state
- The Rectifier's UI session grants the same de-identified data view as any admin — PHI access is ONLY through the separate offline CLI

---

## 24. PHI Re-Identification — The Secure Vault Model

### 24.0 Core Principle: The Vault Analogy

```
┌────────────────────────────────────────────────────────────────────────┐
│                                                                        │
│   🏠 THE PHI VAULT                                                    │
│                                                                        │
│   ┌──────────────┐     ┌──────────┐     ┌──────────────────────┐      │
│   │ Encrypted    │     │ AES-256  │     │ Rectifier            │      │
│   │ PHI Mappings │ ←── │ Vault Key│ ←── │ (Sole Key Holder)   │      │
│   │ (.enc files) │     │ (32 bytes)│     │                      │      │
│   └──────────────┘     └──────────┘     └──────────────────────┘      │
│         ▲                    ▲                    ▲                    │
│         │                    │                    │                    │
│   Useless without      Lost key =          Only person who           │
│   the key              lost data forever    can unlock the vault      │
│                                                                        │
│   🔒 No backdoor. No master key. No recovery. No exceptions.          │
│                                                                        │
└────────────────────────────────────────────────────────────────────────┘
```

This is comparable to **blockchain-level security**:
- **Immutability**: Once encrypted, artifacts cannot be modified without the key (AEAD authentication tag prevents tampering)
- **Sole ownership**: Only the key holder can decrypt — there is no "forgot password" flow
- **Irreversibility on key loss**: Like losing a private key to a crypto wallet, the data is mathematically inaccessible

### 24.1 What Is Stored in the PHI Vault

The PHI Vault (`output/{study}/keyvault/`) stores AES-256-GCM encrypted JSON mapping artifacts that collectively form the **complete decode table** for reversing sanitization:

| Artifact | Contents | Re-Identification Purpose |
|----------|----------|--------------------------|
| `phi_mapping.enc` → `salt_hash` | SHA-256 hash of the per-run pseudonymization salt | Identifies which run produced the sanitized data; the salt itself is needed to reverse pseudonyms |
| `phi_mapping.enc` → `mappings` | `{redaction_1: sha256_hash_of_original_value}` | Audit trail of every redaction; hashes only (NOT reversible without brute-force) |
| `phi_mapping.enc` → `subject_token_mapping` | `{sha256(original_id)[:12]: "SUBJ-0001"}` | Maps hashed original subject IDs to sequential tokens. **Critical gap**: original IDs are hashed, not stored in plaintext — see §26 |
| `phi_mapping.enc` → `family_token_mapping` | `{sha256(original_id)[:12]: "FAM-0001"}` | Maps hashed original family IDs to sequential tokens. Same hashing limitation. |

**Current gap (see §26):** The subject and family token mappings store `sha256(original_id)` as keys — NOT the original IDs themselves. This means even with the vault key, re-identification requires brute-forcing the SHA-256 hash of each original ID. For true re-identification capability, the forward mapping `{original_id: token}` should be stored (encrypted, so it's still protected by AES-256).

### 24.2 Re-Identification Procedure (Offline, Secure Channel Only)

Re-identification requires **ALL THREE** of the following — missing any one makes it impossible:

```
┌─────────────────────────────────────────────────────────────────┐
│                  THREE KEYS TO THE VAULT                         │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  1. 🗂️  ENCRYPTED ARTIFACTS                                     │
│     Location: output/{study}/keyvault/*.enc                     │
│     Contains: All PHI mappings, encrypted                       │
│     Without this: Nothing to decrypt                            │
│                                                                  │
│  2. 🔑 THE AES-256 VAULT KEY                                    │
│     Location: output/{study}/keyvault/.vault_key (32 bytes)     │
│     Permissions: chmod 0600 (owner-only)                        │
│     Without this: Decryption is mathematically impossible       │
│     ⚠️  MUST be extracted & stored separately by Rectifier      │
│                                                                  │
│  3. 🧑‍💻 PYTHON + CRYPTOGRAPHY LIBRARY                           │
│     The Rectifier must run the secure CLI tool                  │
│     Without this: Cannot invoke the decryption API              │
│                                                                  │
│  Missing ANY ONE = No access. Period.                           │
└─────────────────────────────────────────────────────────────────┘
```

**Example re-identification flow (what SHOULD exist as a secure CLI tool — see §26, §27):**

```python
# THIS TOOL DOES NOT YET EXIST — it is a RECOMMENDED addition (see §26)
# It would be invoked ONLY by the Rectifier, ONLY on the local machine,
# with mandatory audit logging.

# Step 1: Rectifier provides the vault key (from their secure storage)
# Step 2: Tool decrypts the PHI mapping artifact
# Step 3: Tool displays the mapping and logs the access event
# Step 4: Rectifier uses the mapping for the specific regulatory/clinical need
# Step 5: Audit log records who accessed what and when

from scripts.security.keyvault import Keyvault

vault = Keyvault("output/Indo-VAP/keyvault/")
phi_data = vault.load("phi_mapping")

# Subject token mapping (currently stores hashed keys — see §26 for gap)
subject_map = phi_data.get("subject_token_mapping", {})
# Returns: {"a1b2c3d4e5f6": "SUBJ-0001", ...}  ← hashed keys, not originals
```

### 24.3 Barriers to Unauthorized Re-Identification

| Barrier | Protection Level | Description |
|---------|-----------------|-------------|
| **No API/UI endpoint** | Application-level | No code path in the entire application exposes `Keyvault.load()` to any web request, for any role |
| **AES-256-GCM encryption** | Cryptographic | 2²⁵⁶ keyspace; brute-force would take longer than the age of the universe on any conceivable hardware |
| **Authenticated encryption (AEAD)** | Cryptographic | Tampering with ciphertext is detected; partial decryption is impossible |
| **File permissions (0600)** | OS-level | `.vault_key` is readable only by the OS user who created it |
| **Zone guard** | Runtime code-level | `assert_not_keyvault()` prevents any query-time, LLM, or retrieval code from reading keyvault directory |
| **Per-run salt** | Algorithm-level | Pseudonym hashes use a per-run salt; without the salt, SHA-256 pseudonyms cannot be reversed by dictionary attack |
| **No network exposure** | Architecture-level | Keyvault files are never served via API, never included in responses, never transmitted |
| **Someone who has the source code only** | No data in source | The repository contains the PHI handling *system* only — no raw data, no keys, no encrypted artifacts, no mappings. Open-sourcing the code reveals zero PHI. |
| **Someone who has the encrypted vault only (no key)** | AES-256-GCM encryption | 2²⁵⁶ keyspace brute-force is computationally infeasible; authenticated encryption prevents partial decryption or tampering |

### 24.4 The "Lost Key = Lost Data" Guarantee

```
┌────────────────────────────────────────────────────────────────┐
│  SCENARIO: Vault key is lost or destroyed                      │
├────────────────────────────────────────────────────────────────┤
│                                                                │
│  Q: Can the encrypted PHI mappings be recovered?               │
│  A: NO. Mathematically impossible.                             │
│                                                                │
│  Q: Can anyone (developer, sysadmin, cloud provider) help?     │
│  A: NO. There is no backdoor, no master key, no escrow.        │
│                                                                │
│  Q: Is this like losing a Bitcoin private key?                  │
│  A: YES. Exactly the same principle. AES-256 is the lock;      │
│     the 32-byte key is the only key. Lose it, and the data     │
│     is sealed in a mathematically impenetrable vault forever.  │
│                                                                │
│  Q: What about the de-identified (sanitized) data?             │
│  A: Still fully usable. Only RE-IDENTIFICATION is lost.        │
│     The clean data continues to serve all research queries.    │
│                                                                │
│  IMPLICATION FOR THE RECTIFIER:                                │
│  ► Extract .vault_key immediately after pipeline run           │
│  ► Store it in a physically separate secure location           │
│  ► (e.g., hardware security module, encrypted USB, safe)       │
│  ► Delete the on-disk copy if maximum security is desired      │
│                                                                │
└────────────────────────────────────────────────────────────────┘
```

### 24.5 What Cannot Be Re-Identified (Even With the Key)

Some de-identification techniques are **irreversible by design** — not even the Rectifier with full vault access can recover the original values:

| Technique | Reversible? | Why |
|-----------|------------|-----|
| Sequential tokenization (SUBJ-0001) | ✅ **Yes** | Vault stores full forward mapping `{original_id: token}` encrypted with AES-256-GCM |
| Column drop (names, initials, signatures, staff) | ❌ **No** | Dropped columns are not stored anywhere in the output — permanently destroyed |
| Pseudonymization ([LABEL-A1B2C3D4]) | ❌ **No** | Only the SHA-256 hash of the original value is stored; one-way function |
| Date jittering (±15 days) | ✅ **Yes** | Jitter is deterministic from (salt, subject_id); with the salt, the offset can be recomputed |
| Age capping (>89 → "90+") | ❌ **No** | Original age above 89 is destroyed; only "90+" remains |
| Generalization (marital → broad category) | ❌ **No** | "Married" and "Remarried" both map to "Married/Partnered"; original granularity lost |
| Small-cell suppression | ❌ **No** | Values capped to threshold; originals not retained |

### 24.6 Open Source Safety

The codebase is designed to be **safely open-sourceable**:

| What's in the repository | What's NOT in the repository |
|--------------------------|-------------------------------|
| ✅ PHI handling system code | ❌ Raw study data (`data/raw/` is gitignored) |
| ✅ De-identification pipeline | ❌ Encrypted PHI mappings (`output/` is gitignored) |
| ✅ Keyvault encryption code | ❌ Vault key (`.vault_key` is never committed) |
| ✅ Zone guard enforcement | ❌ `config/users.json` password hashes (should be gitignored) |
| ✅ PHI rules and patterns | ❌ Audit reports with hash data |
| ✅ Test suite (uses synthetic data) | ❌ Any real patient data, identifiers, or mappings |

> **The code is the system. The data is never in the code.** Even a complete source code leak reveals zero PHI.

---

## 25. Redundancy Analysis

### 25.1 Active Redundancy (Defence-in-Depth — Intentional, KEEP)

These overlapping protections are **by design** and must be retained:

| Redundancy | Components | Justification |
|-----------|------------|---------------|
| Dual PHI scanning | `phi_gate.py` scans both user question AND retrieved evidence | A single miss on one side is caught on the other |
| Regex + Presidio | PHI gate uses regex patterns first, then Presidio (if available) | Regex is fast and guaranteed; Presidio catches patterns regex misses (ML-based NER) |
| Zone guard + encryption | Filesystem boundaries AND AES-256 on keyvault | Zone guard prevents code-level access; encryption prevents OS-level snooping |
| .gitignore + zone guard | Git exclusion AND runtime boundary checks | Belt-and-suspenders: even if zone guard has a bug, PHI won't reach the repo |
| Clinical allowlist + regex | Allowlist suppresses false positives on clinical terms that regex might flag | Avoids blocking legitimate clinical queries while maintaining PHI detection |

### 25.2 What STAYS (Core Architecture — No Changes Needed)

| Component | File | Verdict | Reason |
|-----------|------|---------|--------|
| 13-phase sanitization pipeline | `phi_sanitizer.py` | ✅ **STAYS** | Core PHI de-identification; comprehensive and well-tested |
| PHI rules registry | `phi_rules.py` | ✅ **STAYS** | Centralized, jurisdiction-aware; 1,000+ field rules |
| AES-256-GCM keyvault | `keyvault.py` | ✅ **STAYS** | Correct cryptographic foundation; needs enhancements (§26) but architecture is sound |
| Zone guard | `zone_guard.py` | ✅ **STAYS** | Critical boundary enforcement; prevents code-level PHI leakage |
| PHI gate (query-time) | `phi_gate.py` | ✅ **STAYS** | Dual scanning (regex + Presidio) at query time |
| Clinical allowlist | `clinical_allowlist.py` | ✅ **STAYS** | Prevents false positives; 700+ curated entries |
| Audit logging | `logging_system.py` | ✅ **STAYS** | Never logs raw PHI; structured events |
| .gitignore PHI rules | `.gitignore` | ✅ **STAYS** | Prevents PHI in version control |

### 25.3 What Has Been REMOVED or REWRITTEN

| Component | File | Verdict | Status |
|-----------|------|---------|--------|
| `"admin"` role name | `auth.py`, `users.json` | 🔴 **REWRITTEN** | ✅ Renamed to `"rectifier"` with backward-compatibility alias |
| `"admin"` username | `users.json` | 🔴 **REWRITTEN** | ✅ Changed to `"rectifier"` (non-guessable) |
| Role registry in `auth.py` | `ROLES["admin"]` | 🔴 **REWRITTEN** | ✅ Changed to `ROLES["rectifier"]` |
| Role alias | `{"data_scientist": "analyst"}` | 🔴 **REWRITTEN** | ✅ Added `{"admin": "rectifier"}` for backward compatibility |
| PHI vault access | No UI/API path (✅ correct) | Add secure offline CLI with audit (see §24) |
| SHA-256 password hashing | `auth.py` | 🟡 **REWRITTEN** | ✅ Migrated to argon2id with transparent auto-upgrade |
| Vault key stored alongside vault | `keyvault.py` | 🟡 **REWRITTEN** | ✅ Supports `REPORTALIN_VAULT_KEY` env var; on-disk key deletable |
| No `access_phi_vault` permission | `auth.py` ROLES | 🔴 **ADDED** | ✅ Rectifier role has `access_phi_vault` permission |
| Legacy `data_scientist` alias | `auth.py` | 🟢 **UPDATED** | ✅ Both `"admin"→"rectifier"` and `"data_scientist"→"analyst"` aliases added |
| No session timeout | `auth.py` | 🟡 **ADDED** | ✅ 30-minute idle auto-logout enforced |
| No login rate limiting | `auth.py` | 🟡 **ADDED** | ✅ Exponential back-off after 5 failures |
| Presidio optional | `pyproject.toml` | 🟡 **UPDATED** | ✅ Now a required production dependency |
| No `.gitignore` integrity check | `.pre-commit-config.yaml` | 🟡 **ADDED** | ✅ Pre-commit hook verifies critical patterns |

### 25.4 Legacy Redundancy (Can Be Cleaned Up)

| Item | Location | Status | Recommendation |
|------|----------|--------|----------------|
| **Legacy `deidentify.py` Fernet path** | Referenced in threat model (§20.2) | Legacy path | **Medium priority.** Remove or deprecate. |
| **Backward-compatible pattern lists in `phi_gate.py`** | `phi_gate.py` lines 19–70 | Old-style flat lists | **Low priority.** Remove when all consumers migrate. |
| **Role alias `data_scientist` → `analyst`** | `auth.py` line 73 | Legacy alias | **Keep** — harmless backward compatibility. |

---

## 26. Gap Analysis — What Is Missing

### 26.0 Gap Summary Against "Rectifier Vault" Requirements

| Requirement | Current State | Gap? | Severity |
|-------------|--------------|------|----------|
| Non-guessable admin role name | Uses `"admin"` | 🔴 **YES** | High |
| Only Rectifier can access PHI vault | No UI/API path exists (good), but no secure CLI exists either | 🟡 **Partial** | High |
| Vault stores complete decode table | ✅ Stores full forward mapping `{original_id: token}` inside AES-256-GCM encrypted vault | ✅ **Met** | — |
| Key loss = data loss | Key stored ON DISK alongside vault (`.vault_key` in keyvault dir) | 🟡 **Partial** | High |
| Secure channel for vault access | No secure CLI tool exists; only raw Python scripting | 🔴 **YES** | High |
| Open source safety (no raw data in code) | ✅ `.gitignore` blocks all PHI artifacts | ✅ **Met** | — |
| Blockchain-level security | AES-256-GCM is strong, but key management needs improvement | 🟡 **Partial** | Medium |
| Audit trail for vault access | No audit logging on `Keyvault.load()` | 🔴 **YES** | Medium |

### 26.1 Critical Gaps

#### Gap C1: Vault Stores Hashed Keys — ✅ RESOLVED

**Previous code** stored `sha256(original_subject_id)[:12] → "SUBJ-0001"`, making re-identification impossible even with the vault key.

**Fixed:** The sanitizer now stores the full forward mapping `{original_id: token}` inside the AES-256-GCM encrypted vault artifact. Since the entire artifact is encrypted before touching disk, plaintext original IDs are protected by the vault key:

```python
# CURRENT (fixed): Store original IDs (encrypted inside the vault)
vault_data["subject_token_mapping"] = dict(subject_tokenizer.mapping)
# Safe because the entire vault_data dict is AES-256-GCM encrypted.
# Without the vault key, decryption is mathematically impossible.
```

#### Gap C2: No Secure CLI Tool for Vault Access

Currently, the only way to access the PHI vault is to write ad-hoc Python code. There is no:
- Dedicated CLI tool with mandatory audit logging
- Authentication check (anyone with filesystem access can run `Keyvault.load()`)
- Access justification recording
- Rate limiting or access alerting

**Fix required:** Build a `phi_vault_access` CLI tool that:
1. Requires the Rectifier to authenticate (separate from UI auth)
2. Requires specifying an access justification (regulatory reason)
3. Logs every access event to the structured audit log
4. Supports key injection via environment variable (not just on-disk file)
5. Displays mappings in a controlled manner (no bulk export without explicit flag)

#### Gap C3: Role Name Is "admin" — ✅ RESOLVED

The `admin` username and role have been renamed to `rectifier` across:
- `config/users.json` (role + username) — ✅
- `app/components/auth.py` (ROLES registry, role bypass in `require_role()`) — ✅
- All tests that reference the `admin` role — ✅
- Backward-compatibility alias `"admin" → "rectifier"` added — ✅

### 26.2 High-Priority Gaps

| # | Gap | Severity | Current State | Status |
|---|-----|----------|---------------|--------|
| H1 | **Vault key stored alongside vault** | High | Key injectable via `REPORTALIN_VAULT_KEY` env var; on-disk key deletable | ✅ **RESOLVED** |
| H2 | **No keyvault access audit logging** | High | Every `load()` and `save()` emits structured audit event | ✅ **RESOLVED** |
| H3 | **Password hashing uses SHA-256** | High | Migrated to argon2id with transparent auto-upgrade on login | ✅ **RESOLVED** |
| H4 | **No key rotation mechanism** | High | `Keyvault.rotate_key()` decrypts all → re-encrypts with fresh key | ✅ **RESOLVED** |
| H5 | **Pseudonym mappings store hashes, not originals** | High | Full forward mappings stored encrypted in vault | ✅ **RESOLVED** |

### 26.3 Medium-Priority Gaps

| # | Gap | Severity | Impact | Status |
|---|-----|----------|--------|--------|
| M1 | **No session expiration** | Medium | 30-minute idle timeout now enforced via `_check_session_timeout()` | ✅ **RESOLVED** |
| M2 | **No login rate limiting** | Medium | Exponential back-off lockout after 5 failures | ✅ **RESOLVED** |
| M3 | **Presidio is optional** | Medium | Now a required dependency in `pyproject.toml` | ✅ **RESOLVED** |
| M4 | **No `.gitignore` integrity check** | Medium | Pre-commit hook verifies all critical PHI patterns | ✅ **RESOLVED** |
| M5 | **No automated compliance reporting** | Medium | No documentary evidence for auditors | 🔲 **PENDING** |

### 26.4 Gap Severity Matrix

```
              CRITICAL    HIGH      MEDIUM     LOW
            ┌──────────┬─────────┬──────────┬─────────┐
  DATA      │ C1: ✅   │ H5: ✅  │          │         │
  INTEGRITY │ Resolved │ Resolved│          │         │
            │          │         │          │         │
            ├──────────┼─────────┼──────────┼─────────┤
  ACCESS    │ C2: ✅   │ H1: ✅  │ M1: ✅   │         │
  CONTROL   │ CLI built│ Env var │ Timeout  │         │
            │ C3: ✅   │ H2: ✅  │ M2: ✅   │         │
            │ Rectifier│ Audit   │ Rate     │         │
            │          │ H3: ✅  │ limit    │         │
            │          │ H4: ✅  │          │         │
            ├──────────┼─────────┼──────────┼─────────┤
  COMPLIANCE│          │         │ M3: ✅   │         │
            │          │         │ M4: ✅   │         │
            │          │         │ M5: 🔲   │         │
            └──────────┴─────────┴──────────┴─────────┘
```

---

## 27. Recommendations for Improvement

### 27.0 Roadmap: Implementation Status

All critical, high, and medium-priority items have been implemented:

```
PREVIOUS STATE                          IMPLEMENTED STATE
──────────────                          ─────────────────
"admin" role name         ──────►       ✅ "rectifier" (non-guessable) + alias
No secure vault CLI       ──────►       ✅ Audited phi_vault_cli.py
Hashed keys in vault      ──────►       ✅ Full forward mappings (encrypted)
Key on disk alongside     ──────►       ✅ Key injectable via env var / HSM;
  vault artifacts                          on-disk deletable
SHA-256 passwords         ──────►       ✅ argon2id hashing (auto-rehash)       │
No vault access audit     ──────►       ✅ Every load/save emits structured audit event
No key rotation           ──────►       ✅ rotate_key() method + CLI
No session timeout        ──────►       ✅ 30-minute idle timeout
No rate limiting          ──────►       ✅ Exponential back-off lockout
Presidio optional         ──────►       ✅ Required production dependency
No .gitignore integrity check       ──────►       ✅ Pre-commit integrity hook
```

### 27.1 Critical Priority (Must-Do)

| # | Recommendation | Files to Change | Effort | Status |
|---|---------------|-----------------|--------|--------|
| 1 | **Rename "admin" role to "rectifier"** everywhere | `auth.py`, `users.json`, tests | Small | ✅ **DONE** — Role renamed, alias added, tests updated |
| 2 | **Store full forward mappings in vault** (not hashed keys) | `phi_sanitizer.py` lines 860–870 | Small | ✅ **DONE** — Original IDs stored encrypted in vault |
| 3 | **Build `phi_vault_access` secure CLI** | New file: `scripts/security/phi_vault_cli.py` | Medium | ✅ **DONE** — CLI supports list, decode, reverse, rotate, export-key |

### 27.2 High Priority

| # | Recommendation | Files to Change | Effort | Status |
|---|---------------|-----------------|--------|--------|
| 4 | **Support vault key injection via env var** | `keyvault.py` `__init__()` | Small | ✅ **DONE** — `REPORTALIN_VAULT_KEY` env var supported |
| 5 | **Add audit logging to `Keyvault.load()`** | `keyvault.py` | Small | ✅ **DONE** — Every load/save emits structured audit event |
| 6 | **Implement `Keyvault.rotate_key()`** | `keyvault.py` | Medium | ✅ **DONE** — Re-encrypts all artifacts with a new key |
| 7 | **Migrate password hashing to argon2id** | `auth.py`, `users.json` | Medium | ✅ **DONE** — argon2id primary, SHA-256 auto-upgrade on login |

### 27.3 Medium Priority

| # | Recommendation | Effort | Status |
|---|---------------|--------|--------|
| 8 | **Add session timeout (30 min idle)** | Small | ✅ **DONE** — `SESSION_TIMEOUT_MINUTES` enforced in `require_auth()` |
| 9 | **Add login rate limiting** | Small | ✅ **DONE** — Exponential back-off after 5 failures |
| 10 | **Make Presidio a required production dependency** | Small | ✅ **DONE** — Added to `pyproject.toml` core dependencies |
| 11 | **Add pre-commit hook for `.gitignore` integrity** | Small | ✅ **DONE** — `check_gitignore_integrity.py` + `.pre-commit-config.yaml` |

### 27.4 Low Priority / Future Considerations

| # | Recommendation | Effort | Status |
|---|---------------|--------|--------|
| 12 | **Generate automated compliance reports** | Medium | 🔲 Pending — future sprint |
| 13 | **Add granular RBAC for Data Protection Officer role** | Large | 🔲 Pending — if requirements dictate |
| 14 | **Clean up legacy commented-out drop patterns** | Small | 🔲 Pending — low risk |
| 15 | **Remove or deprecate legacy `deidentify.py`** | Small | 🔲 Pending — low risk |

### 27.5 Implementation Roadmap

```
Phase 1 — COMPLETED: "Rectifier Identity"
  ┌─────────────────────────────────────────────────────┐
  │ ✅ Rename admin → rectifier in auth.py + users.json │
  │ ✅ Add "admin" → "rectifier" role alias             │
  │ ✅ Update all tests referencing "admin" role         │
  │ ✅ Add access_phi_vault permission to rectifier role │
  │ ✅ Session timeout (30 min idle auto-logout)         │
  │ ✅ Login rate limiting (exponential back-off)        │
  └─────────────────────────────────────────────────────┘

Phase 2 — COMPLETED: "Vault Hardening"
  ┌─────────────────────────────────────────────────────┐
  │ ✅ Store full forward mappings in vault (not hashes) │
  │ ✅ Support vault key via REPORTALIN_VAULT_KEY env var│
  │ ✅ Add audit logging to Keyvault.load() and save()   │
  │ ✅ Migrate passwords to argon2id (auto-rehash)       │
  │ ✅ Make Presidio required in production               │
  │ ✅ .gitignore integrity pre-commit hook               │
  └─────────────────────────────────────────────────────┘

Phase 3 — COMPLETED: "Secure Access CLI"
  ┌─────────────────────────────────────────────────────┐
  │ ✅ Build phi_vault_cli secure CLI tool               │
  │ ✅ Implement Keyvault.rotate_key()                   │
  │ ✅ Key rotation tests + CLI integration tests        │
  └─────────────────────────────────────────────────────┘

Phase 4 — FUTURE (as needed): "Compliance Automation"
  ┌─────────────────────────────────────────────────────┐
  │ 🔲 Automated compliance reporting                    │
  │ 🔲 Granular RBAC (Data Protection Officer role)      │
  │ 🔲 Legacy code cleanup                               │
  └─────────────────────────────────────────────────────┘
```

### 27.6 The Secure Vault CLI — Specification

When built, the `phi_vault_access` CLI tool should enforce:

```
┌────────────────────────────────────────────────────────────────────┐
│  phi_vault_access — Secure PHI Re-Identification CLI               │
├────────────────────────────────────────────────────────────────────┤
│                                                                    │
│  AUTHENTICATION:                                                   │
│    ► Rectifier must provide vault key (env var or file path)       │
│    ► Separate from UI/API authentication                           │
│    ► Key verified against vault before any operation               │
│                                                                    │
│  AUTHORIZATION:                                                    │
│    ► Only callable by users with access_phi_vault permission       │
│    ► Must provide written justification (regulatory reason)        │
│    ► Justification recorded in audit log                           │
│                                                                    │
│  AUDIT:                                                            │
│    ► Every access logged: timestamp, operator, artifact, reason    │
│    ► Logs written to separate phi_vault_audit.log (append-only)    │
│    ► Failed attempts logged with full detail                       │
│                                                                    │
│  OPERATIONS:                                                       │
│    ► list    — list encrypted artifacts (names only, no content)   │
│    ► decode  — decrypt and display one mapping artifact            │
│    ► reverse — given a token (SUBJ-0001), return original ID       │
│    ► export  — export full mapping to encrypted file (new key)     │
│    ► rotate  — re-encrypt all artifacts with a new key             │
│                                                                    │
│  CONSTRAINTS:                                                      │
│    ► No bulk plaintext export (unless --force flag with extra auth)│
│    ► Output displayed to terminal only (not written to file by     │
│      default; piping detected and warned)                          │
│    ► Auto-clear terminal after configurable timeout                │
│                                                                    │
└────────────────────────────────────────────────────────────────────┘
```

---

## Summary

The RePORTaLiN PHI handling system is a **comprehensive, defence-in-depth architecture** built around the **"Rectifier Vault" security model**: only the code author (Rectifier) possesses the cryptographic key to the PHI vault, and loss of that key permanently seals all PHI mappings — like losing a blockchain private key.

**Core Architecture:**

1. **Classifies** 21+ PHI types using a centralized, jurisdiction-aware rules registry
2. **De-identifies** clinical data through a 13-phase offline pipeline with 10 distinct transformation techniques
3. **Encrypts** all re-identification mappings using AES-256-GCM at rest
4. **Enforces** filesystem boundaries through zone guards on every data access path
5. **Scans** runtime queries and evidence through dual PHI gates before any LLM access
6. **Prevents** false positives on clinical vocabulary through curated allowlists with 700+ name entries
7. **Audits** every PHI operation through structured JSON logging (never logging raw values)
8. **Blocks** PHI from version control through comprehensive `.gitignore` rules
9. **Supports** multiple jurisdictions (India DPDPA, US HIPAA) from a single codebase
10. **Verifies** all security invariants through 500+ dedicated security tests

**Rectifier Vault Model:**

11. **Restricts** PHI vault access to the Rectifier (sole key holder) only — no API, UI, or LLM path exposes raw PHI or keyvault mappings to any user
12. **Guarantees** "lost key = lost data" — the 32-byte AES-256 vault key is the sole means of decryption; no backdoor, no master key, no recovery mechanism
13. **Ensures open-source safety** — the codebase contains the PHI handling *system* only; no raw data, no keys, no encrypted artifacts are ever committed to version control

**Processing Model:**
- **Offline (batch):** The sanitizer transforms raw data → clean data before indexing; all PHI mappings encrypted and stored in the vault
- **Online (query-time):** The PHI gate scans user input and retrieved evidence before LLM access; all data is de-identified

No raw PHI ever reaches the LLM, the retriever, the indexer, the logs, or version control.

**For the complete access control model, re-identification procedures, gap analysis, and implementation roadmap, see sections 23–27.**

---

## 28. Change Log

### 2026-04-01 — Person Identification Hardening & Dead Code Removal

**Policy change:** All person-identifying fields must be **dropped entirely** (column removed from output), never pseudonymized. This applies to patient names, staff names, relative names, initials, signatures, collector IDs, lab technician names/IDs, facility/clinic names, and any field ending in `_NAME`.

#### Code Changes

| File | Change | Impact |
|------|--------|--------|
| `scripts/security/phi_rules.py` | Updated docstring classification table to reflect drop policy | Documentation accuracy |
| `scripts/security/phi_rules.py` | Changed all person-identifying field rules from `"pseudo"` to `"drop"` | Names, initials, signatures, staff IDs, lab tech, collector IDs, facility names, religion, caste, language, labour hours, place of death, system timestamps, CRF tracking — all dropped |
| `scripts/security/phi_rules.py` | Removed ~80 lines of stale commented-out drop patterns in `_DROP_COLUMNS_COMMON` | Dead code removal — these were redundant duplicates of active field rules |
| `scripts/security/phi_rules.py` | Fixed `INDIAN_DL` regex false positive: `(?:driv\|licen\|dl)` → `(?:driv\|licen\|(?:^\|[-_])dl(?:$\|[-_]))` | Bug fix — the `dl` substring in `middle_name` was matching as `INDIAN_DL`, preventing the name from being dropped |
| `scripts/security/phi_rules.py` | India-specific `RELATIVE_NAME` rule changed from `"pseudo"` to `"drop"` | Father/mother/spouse/guardian names dropped under IN jurisdiction |
| `tests/security/test_phi_pipeline.py` | Strengthened `test_name_pseudonymized` to assert columns are absent (not just values) | Test hardening |
| `tests/security/test_phi_pipeline.py` | Added `test_all_person_identifying_fields_dropped` covering 32 person-identifying field types | Comprehensive regression test |
| `.gitignore` | Removed `!.github/instructions/*.md` exception; added `.github/instructions/` ignore | Local copilot config excluded from version control |
| `data/raw/` | All files untracked via `git rm -r --cached` | Raw data never in version control |

#### Test Results

- **504 security tests**: ✅ All passed
- **141 PHI pipeline tests**: ✅ All passed (included in the 504)
- **New comprehensive drop test**: ✅ Validates 32 person-identifying field types are dropped

#### Fields Now Dropped (complete list)

| Category | Field Pattern Examples |
|----------|----------------------|
| `PERSON_NAME` | `patient_name`, `First_Name`, `last_name`, `middle_name`, `*_NAME` |
| `RELATIVE_NAME` | `father_name`, `mother_name`, `spouse_name`, `guardian_name`, `emergency_name` |
| `STAFF_NAME` | `SC_NAME` |
| `STAFF_ID` | `created_by`, `modified_by`, `investigator_name`, `nurse_name`, `staff_name` |
| `FACILITY_NAME` | `*CLINNAME*` |
| `PERSON_INITIALS` | `*_INIT*`, `HC_INIT`, `TC_INITIAL`, `HS_INITIALS` |
| `SIGNATURE` | `AE_SIGN`, `CC_SIGN`, `COLLSIGN`, `SC_*PROCSIG` |
| `LAB_TECH` | `LINTTECH`, `LOUTTECH`, `REPOSINTECH` |
| `COLLECTOR_ID` | `COLLTID`, `COLLTNUM`, `SC_PROCID` |
| `SITE_ID` | `*TUID*`, `*DMCID*` |
| `RELIGION` | `RELIG` |
| `CASTE` | `CASTE`, `TRIBE`, `COMMUNITY` |
| `LANGUAGE` | `IC_LANGUAGE`, `MOTHER_TONGUE` |
| `LABOUR_HOURS` | `IC_HOMEHOUR`, `IC_HOMETIME` |
| `DEATH_PLACE` | `PLACE_OF_DEATH` |
| `DEATH_SOURCE` | `DTHSRC`, `DTHCAUSSP` |
| `SYSTEM_TIMESTAMP` | `Time_Stamp`, `created_at`, `modified_date` |
| `CRF_TRACKING` | `audit_trail`, `session_id`, `ip_address` |
| `SPECIMEN_TIMESTAMP` | `LINTIM`, `COLLTIM` |
| `LAB_ACCESSION` | `LBACCID`, `ST_LACCNUM`, `chestxno` |
| `SUBJECT_ID` (duplicates) | `SUBJID2`, `SUBJID_1` |
