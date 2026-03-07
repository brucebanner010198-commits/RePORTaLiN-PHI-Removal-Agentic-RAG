"""
Security Module

Security components for RePORTaLiN v2.0 including encrypted logging,
nuclear clean, RBAC, variable guardrails, data-zone enforcement,
PHI sanitization, AES-GCM keyvault, and query-time PHI gate.
"""

from .encrypted_logging import EncryptedLogger, LogEncryption
from .keyvault import Keyvault
from .nuclear_clean import NuclearClean, SecureFileHandler
from .phi_gate import PHIGateResult, phi_gate_check
from .phi_sanitizer import sanitize_raw_jsonl
from .rbac import RBAC, Permission, Role, User
from .zone_guard import (
    ZoneViolationError,
    assert_clean_zone,
    assert_not_keyvault,
    assert_not_raw,
    validate_paths,
)

__all__ = [
    "EncryptedLogger",
    "Keyvault",
    "LogEncryption",
    "NuclearClean",
    "PHIGateResult",
    "SecureFileHandler",
    "RBAC",
    "Role",
    "Permission",
    "User",
    "ZoneViolationError",
    "assert_not_raw",
    "assert_clean_zone",
    "assert_not_keyvault",
    "phi_gate_check",
    "sanitize_raw_jsonl",
    "validate_paths",
]
