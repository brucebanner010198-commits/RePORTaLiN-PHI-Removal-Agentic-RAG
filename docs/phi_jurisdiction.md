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

1. **Phase 1 — File exclusion:** Skip non-dataset files (PDFs, dictionaries)
   that should not be sanitized.

2. **Phase 2 — Column drops:** Remove high-risk columns entirely based on
   configurable regex patterns (e.g. `consent_.*`, `witness_.*`, `photograph`).

3. **Phase 3 — Sequential tokenization:** Subject IDs are mapped to stable
   sequential tokens (`SUBJ-0001`, `SUBJ-0002`, …) for consistent
   cross-reference without exposing real identifiers.

4. **Phase 4 — Field-name-aware pseudonymization (authoritative):** The
   sanitizer matches field names against jurisdiction-specific 3-tuple rules
   `(pattern, category, action)` from `phi_rules.py`. Actions include
   `pseudo` (pseudonymize), `drop` (remove entirely), `jitter` (date
   shifting), `cap` (age capping), and `mask_year` (year-only masking).

5. **Phase 5 — Date jittering, age capping, DOB/mortality masking:**
   - Date fields are shifted by a per-subject random offset (±configurable range).
   - Ages above the configured threshold (default 89) are capped to 90+.
   - DOB fields are masked to year-only; death/mortality flags are masked.

6. **Phase 6 — Regex + optional Presidio sweep:** Remaining string values
   are scanned with jurisdiction-specific blocking and warn-only regex
   patterns, followed optionally by Presidio NER when enabled.

All rules are defined centrally in `scripts/security/phi_rules.py` as a
single side-effect-free data module. Each jurisdiction accessor returns its
own rules merged with shared/common patterns (jurisdiction-specific patterns
evaluated first for higher priority).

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
