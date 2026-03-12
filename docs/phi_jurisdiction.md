# PHI Jurisdiction Configuration

RePORTaLiN supports jurisdiction-aware PHI (Protected Health Information)
detection and redaction to comply with different national privacy frameworks.

## Supported Jurisdictions

| Code | Framework | Key Identifiers |
|------|-----------|-----------------|
| `IN` | India DPDPA 2023 | Aadhaar, PAN, EPIC/Voter ID, Indian DL, passport, mobile, PIN code, caste/tribe |
| `US` | HIPAA Safe Harbor | SSN, MRN, MBI, DEA, ZIP+4, health plan ID, biometric, device/serial IDs |
| (shared) | COMMON | Email, IP address, ISO dates, titled names, numeric IDs, M/D/Y dates |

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

### Two-Layer Sanitization (offline, Phase 6)

1. **Layer 1 — Field-name-aware** (authoritative): The sanitizer matches
   field names against jurisdiction-specific rules (e.g. `aadhaar_no` →
   `AADHAAR` under IN, `ssn` → `SSN` under US) and pseudonymizes the
   entire value.

2. **Layer 2 — Regex + Presidio** (sweep): Remaining string values are
   scanned with jurisdiction-specific blocking and warn-only regex
   patterns, then optionally with Presidio NER.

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
