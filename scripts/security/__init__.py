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

from .phi_gate import PHIGateConfigError, PHIGateResult, phi_gate_check
from .phi_rules import (
    AGE_CAP_LABEL,
    AGE_CAP_THRESHOLD,
    DATE_JITTER_DAYS,
    FACILITY_GENERALIZATION,
    MARITAL_GENERALIZATION,
    SUPPORTED_JURISDICTIONS,
    PHIRulesError,
    get_all_patterns,
    get_blocking_patterns,
    get_drop_columns,
    get_field_rules,
    get_file_exclusions,
    get_warn_patterns,
    is_clinical_free_text,
    is_clinical_phrase,
    looks_like_real_name,
)
from .phi_sanitizer import PHISanitizerError, sanitize_raw_jsonl
from .secure_env import (
    ZoneViolationError,
    assert_clean_zone,
    assert_not_keyvault,
    assert_not_raw,
    assert_output_not_in_data,
    assert_output_zone,
    secure_cleanup_directory,
    secure_overwrite,
    validate_paths,
)
from .vault import Keyvault, KeyvaultError

__all__ = [
    "AGE_CAP_LABEL",
    "AGE_CAP_THRESHOLD",
    "DATE_JITTER_DAYS",
    "FACILITY_GENERALIZATION",
    "MARITAL_GENERALIZATION",
    "SUPPORTED_JURISDICTIONS",
    "Keyvault",
    "KeyvaultError",
    "PHIGateConfigError",
    "PHIGateResult",
    "PHIRulesError",
    "PHISanitizerError",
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
    "is_clinical_free_text",
    "is_clinical_phrase",
    "looks_like_real_name",
    "phi_gate_check",
    "sanitize_raw_jsonl",
    "secure_cleanup_directory",
    "secure_overwrite",
    "validate_paths",
]
