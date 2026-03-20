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

### Environment variable (highest priority)

```bash
export PHI_JURISDICTION=IN   # or US
```

### `config/config.yaml`

```yaml
security:
  phi:
    jurisdiction: IN            # ISO 3166-1 alpha-2 country code
    presidio_enabled: true      # optional Presidio NER layer
    presidio_threshold: 0.6     # minimum confidence
```

### `config.py` constants

| Constant | Default | Description |
|----------|---------|-------------|
| `PHI_JURISDICTION` | `"IN"` | Active jurisdiction code |
| `PHI_PRESIDIO_ENABLED` | `True` | Enable optional Presidio support layer |
| `PHI_PRESIDIO_THRESHOLD` | `0.6` | Presidio minimum score |

## Architecture

### Two-layer offline sanitization

1. **Layer 1 — Field-name-aware sanitization (authoritative):**
   The sanitizer matches field names against jurisdiction-specific rules.
   Example mappings include `aadhaar_no` → `AADHAAR` under `IN` and
   `ssn` → `SSN` under `US`. When matched, the full field value is
   pseudonymized or redacted according to the active sanitizer flow.

2. **Layer 2 — Regex + optional Presidio sweep:**
   Remaining string values are scanned with jurisdiction-specific blocking and
   warn-only regex patterns, followed optionally by Presidio NER when enabled.

### Online PHI gate (query-time)

The PHI gate applies jurisdiction-specific patterns to both:

- the user question, and
- retrieved evidence chunks,

before any LLM call is made.

Outcomes:

- **Blocking patterns** (for example Aadhaar under `IN`, SSN under `US`) block the request.
- **Warn-only patterns** (for example generic numeric identifiers) are recorded but do not block by themselves.

### Pattern registry (`scripts/security/phi_rules.py`)

All PHI patterns live in a single side-effect-free data module.
Each jurisdiction accessor returns its own rules merged with shared/common
patterns. Jurisdiction-specific patterns are evaluated first so they take
priority over broader common matches.

## PHI audit logging

A dedicated PHI audit logger writes structured JSON events to:

```text
.logs/RePORTaLiN/security/phi_audit.log
```

Logging behavior:

- **Default mode:** events are written to the file only.
- **Verbose/debug mode:** events are also emitted to the console with a `[PHI-AUDIT]` prefix.

### Event types

| Event | When emitted |
|-------|--------------|
| `sanitize_run` | After offline sanitization completes |
| `gate_block` | When the online PHI gate blocks a request |
| `gate_warn` | When the online PHI gate records warn-only findings |

### Example usage in code

```python
from scripts.utils.logging_system import phi_audit_event

phi_audit_event(
    "gate_block",
    jurisdiction="IN",
    blocked=True,
    findings=["AADHAAR", "EMAIL"],
)
```

## Extending to a new jurisdiction

1. Add blocking patterns, warn-only patterns, and field rules to `scripts/security/phi_rules.py`.
2. Update the `SUPPORTED_JURISDICTIONS` tuple.
3. Extend `get_blocking_patterns()`, `get_warn_patterns()`, and `get_field_rules()`.
4. Add or update tests in the security test suite.
5. Document the new jurisdiction in this file.

## Notes

- `IN` and `US` are ISO 3166-1 alpha-2 style country codes.
- The India row in this document refers to the Digital Personal Data Protection Act, 2023.
- The US row refers to the HIPAA Safe Harbor de-identification model and its identifier-based approach.
