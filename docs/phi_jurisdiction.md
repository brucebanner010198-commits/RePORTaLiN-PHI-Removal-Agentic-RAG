# PHI Jurisdiction Configuration

RePORTaLiN supports jurisdiction-aware PHI detection and redaction so the
active security runtime can apply different blocking, warning, and field-level
sanitization rules by country code.

## Supported Jurisdictions

| Code | Framework / Basis | Examples of jurisdiction-specific identifiers |
|------|-------------------|-----------------------------------------------|
| `IN` | India Digital Personal Data Protection Act, 2023 | Aadhaar, PAN, EPIC/Voter ID, Indian driving licence, passport, Indian mobile numbers, PIN code, caste/tribe indicators |
| `US` | HIPAA de-identification Safe Harbor model | SSN, MRN, MBI, DEA, ZIP+4, health plan beneficiary number, biometric identifiers, device/serial identifiers |
| `(shared)` | Common cross-jurisdiction patterns | Email, IP address, dates, titled names, numeric IDs, and other shared warning/blocking patterns |

## Configuration

### Environment Variable (highest priority)

```bash
export PHI_JURISDICTION=IN   # or US
```

### config/config.yaml

```yaml
security:
  phi:
    jurisdiction: IN            # ISO 3166-1 alpha-2
    presidio_enabled: true      # optional Presidio NER layer
    presidio_threshold: 0.6     # minimum confidence
```

### config.py Constants

| Constant | Default | Description |
|----------|---------|-------------|
| `PHI_JURISDICTION` | `"IN"` | Active jurisdiction code |
| `PHI_PRESIDIO_ENABLED` | `True` | Enable Presidio support layer |
| `PHI_PRESIDIO_THRESHOLD` | `0.6` | Presidio minimum score |

## Architecture

### Multi-Phase Offline Sanitization

The sanitizer (`scripts/security/phi_sanitizer.py`) applies the following phases
to dataset-derived JSONL records:

1. **File exclusion:** Skip non-dataset files (PDFs, dictionaries), staff
   roster files, system lock files, and credential files.

2. **Column drops:** Remove high-risk columns entirely based on configurable
   regex patterns. This includes:
   - **Staff/personnel identifiers:** created_by, modified_by, interviewer,
     coordinator, investigator, nurse, physician, assessor names/IDs/initials
   - **Lab technician names/IDs:** ST_LINTTECH, ST_LOUTTECH, ST_REPOSINTECH,
     lab_tech_name, laboratory_technician_id
   - **Signatures/sign IDs:** IS_SIGN, IC_SIGN, ST_COLLSIG, ST_LINSIG,
     ST_LOUTSIG, ST_REPOSINSIG, COLLSIGN
   - **Person initials:** IS_INIT, IC_INIT, HC_INIT, TC_INITIAL, HS_INITIALS
     (direct staff identifiers; abbreviations like TB, HIV are not affected)
   - **Collector IDs:** ST_COLLTID, DST_COLLTID, SC_URNPROCID, COLLTNUM
   - **System/IT timestamps:** Time_Stamp, created_at, modified_by, upload_time,
     session_id, ip_address, audit trails
   - **Sensitive demographics (no clinical value):** religion, caste/tribe/
     community, language/mother tongue, hours of labour (IC_HOMEHOUR)
   - **Place of death:** PLACE_OF_DEATH, DTHSRC, DTHSRCSP, DTHCAUSSP
   - **Lab accession/tracking:** LBACCID, ST_LACCNUM, chestxno, ST_LOUTTRAC
   - **Specimen timestamps:** LINTIM, LOUTTIM, COLLTIM, REPOSINTIM
   - **Batch/scan metadata:** Batch, Verify_Wks, Suspense_File
   - **Duplicate/redundant IDs:** SUBJID2, SUBJID_1, etc.

3. **Sequential tokenization:** Subject IDs → `SUBJ-0001`, `SUBJ-0002`, …
   Family/facility IDs → `FAM-0001`, `FAM-0002`, … for consistent cross-
   reference without exposing real identifiers.

4. **Date jittering:** All clinical dates (visit dates, enrollment, lab,
   treatment, procedure dates) shifted by ±15 days per subject. The offset
   is deterministic (same subject always gets the same shift). Spurious
   midnight timestamps are stripped.

5. **Age capping:** Ages > 89 → "90+" to prevent re-identification of
   elderly participants.

6. **DOB/death-date masking:** Birthdate and death date reduced to year
   only (YYYY). Year preserves age-at-enrollment for analysis without
   enabling exact-date re-identification.

7. **Generalization:** Sensitive demographics are mapped to broad categories:
   - **Marital status** → Married, Single, Other
   - **Education level** → None, Primary, Secondary, Higher, Unknown
   - **Job/occupation** → Employed, Self-employed, Unemployed, Not-working
   - **Income/wages** → Low, Low-Medium, Medium, Medium-High, High, Unknown
   - **Hospital/facility type** → Government, Private, Other
   - **Location** (municipality, village, district, etc.) → generalized

8. **Small-cell suppression:** Contact/household counts above threshold
   are capped to prevent re-identification via unique demographics.

9. **Pseudonymization:** Names (patient, relative), lab IDs, national IDs
   (Aadhaar, PAN, voter ID), phone numbers → deterministic `[LABEL-HASH]`
   pseudonyms.

10. **Regex + optional Presidio sweep:** Remaining string values scanned
    with jurisdiction-specific blocking and warn-only regex patterns,
    followed optionally by Presidio NER.

11. **Clinical keep-list:** Sex, death indicators (EE_DIED, EE_DIEDTB),
    ration card category, TB site type, PHC indicator, visit labels, and
    age estimation indicators are preserved unchanged as clinically essential.

All rules are defined centrally in `scripts/security/phi_rules.py` as a
single side-effect-free data module. Each jurisdiction accessor returns its
own rules merged with shared/common patterns.

### Online PHI Gate (query-time)

The PHI gate applies jurisdiction-specific patterns to user questions and
retrieved evidence chunks before any LLM call:

- **BLOCKING** patterns (e.g. Aadhaar under IN, SSN under US) → request blocked.
- **WARN-ONLY** patterns (e.g. bare numeric IDs) → logged but not blocked.

### Pattern Registry (`scripts/security/phi_rules.py`)

All patterns are defined in a single pure-data module with no side effects.
Each jurisdiction accessor returns its own patterns merged with COMMON
patterns (jurisdiction-specific patterns scanned first for higher priority).

## PHI Audit Logging

A dedicated PHI audit logger writes structured JSON events to
`.logs/RePORTaLiN/security/phi_audit.log`:

- **Default mode**: Events written only to the file (no console noise).
- **Verbose/debug mode**: Events also appear on the console prefixed with
  `[PHI-AUDIT]`.

### Event Types

| Event | When |
|-------|------|
| `sanitize_run` | After offline sanitization completes |
| `gate_block` | When the online gate blocks a request |
| `gate_warn` | When the online gate detects warn-only findings |

### Usage in Code

```python
from scripts.utils.logging_system import phi_audit_event

phi_audit_event(
    "gate_block",
    jurisdiction="IN",
    blocked=True,
    findings=["AADHAAR", "EMAIL"],
)
```

## Extending to a New Jurisdiction

1. Add patterns and field rules to `scripts/security/phi_rules.py`.
2. Update `SUPPORTED_JURISDICTIONS` tuple.
3. Add `elif` branches in `get_blocking_patterns()`, `get_warn_patterns()`,
   and `get_field_rules()`.
4. Add tests in `tests/security/test_phi_pipeline.py`.
5. Document the new jurisdiction in this file.

## Notes

- `IN` and `US` are ISO 3166-1 alpha-2 style country codes.
- The India row in this document refers to the Digital Personal Data Protection Act, 2023.
- The US row refers to the HIPAA Safe Harbor de-identification model and its identifier-based approach.
