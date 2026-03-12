"""
Security Module

Security components for RePORTaLiN: data-zone enforcement,
PHI sanitization, AES-GCM keyvault, query-time PHI gate,
and jurisdiction-aware PHI pattern registry.
"""

from .keyvault import Keyvault
from .phi_gate import PHIGateResult, phi_gate_check
from .phi_rules import (
    SUPPORTED_JURISDICTIONS,
    get_all_patterns,
    get_blocking_patterns,
    get_field_rules,
    get_warn_patterns,
)
from .phi_sanitizer import sanitize_raw_jsonl
from .zone_guard import (
    ZoneViolationError,
    assert_clean_zone,
    assert_not_keyvault,
    assert_not_raw,
    validate_paths,
)

__all__ = [
    "Keyvault",
    "PHIGateResult",
    "SUPPORTED_JURISDICTIONS",
    "ZoneViolationError",
    "assert_clean_zone",
    "assert_not_keyvault",
    "assert_not_raw",
    "get_all_patterns",
    "get_blocking_patterns",
    "get_field_rules",
    "get_warn_patterns",
    "phi_gate_check",
    "sanitize_raw_jsonl",
    "validate_paths",
]
