"""Canonical security package for RePORTaLiN.

This package exposes the active security boundary for the single-study,
privacy-first, local-first runtime. Its public surface includes:

- zone enforcement helpers for raw, clean, output, and keyvault boundaries
- the offline dataset PHI sanitizer
- the query-time PHI gate
- the jurisdiction-aware PHI regex registry
- the AES-GCM keyvault used only for encrypted mapping artifacts

Design rules:
- This package must reflect only the current runtime security contract.
- Query and retrieval code must never rely on keyvault artifacts.
- Package exports should expose the explicit security boundary, not legacy phase names.
"""

from .keyvault import Keyvault, KeyvaultError
from .phi_gate import PHIGateConfigError, PHIGateResult, phi_gate_check
from .phi_rules import (
    AGE_CAP_LABEL,
    AGE_CAP_THRESHOLD,
    DATE_JITTER_DAYS,
    EDUCATION_GENERALIZATION,
    FACILITY_GENERALIZATION,
    INCOME_GENERALIZATION,
    MARITAL_GENERALIZATION,
    OCCUPATION_GENERALIZATION,
    SUPPORTED_JURISDICTIONS,
    PHIRulesError,
    get_all_patterns,
    get_blocking_patterns,
    get_drop_columns,
    get_field_rules,
    get_file_exclusions,
    get_warn_patterns,
)
from .phi_sanitizer import PHISanitizerError, sanitize_raw_jsonl
from .zone_guard import (
    ZoneViolationError,
    assert_clean_zone,
    assert_not_keyvault,
    assert_not_raw,
    assert_output_not_in_data,
    assert_output_zone,
    validate_paths,
)

__all__ = [
    "AGE_CAP_LABEL",
    "AGE_CAP_THRESHOLD",
    "DATE_JITTER_DAYS",
    "EDUCATION_GENERALIZATION",
    "FACILITY_GENERALIZATION",
    "INCOME_GENERALIZATION",
    "Keyvault",
    "KeyvaultError",
    "MARITAL_GENERALIZATION",
    "OCCUPATION_GENERALIZATION",
    "PHIGateConfigError",
    "PHIGateResult",
    "PHIRulesError",
    "PHISanitizerError",
    "SUPPORTED_JURISDICTIONS",
    "ZoneViolationError",
    "assert_clean_zone",
    "assert_not_keyvault",
    "assert_not_raw",
    "assert_output_not_in_data",
    "assert_output_zone",
    "get_all_patterns",
    "get_blocking_patterns",
    "get_drop_columns",
    "get_field_rules",
    "get_file_exclusions",
    "get_warn_patterns",
    "phi_gate_check",
    "sanitize_raw_jsonl",
    "validate_paths",
]
