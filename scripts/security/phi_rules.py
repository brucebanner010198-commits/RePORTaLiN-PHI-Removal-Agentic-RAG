"""Canonical jurisdiction-aware PHI pattern registry for RePORTaLiN.

This module is the single supported regex registry for offline sanitization and
query-time PHI gating. It provides three pattern families per jurisdiction:

- blocking patterns: high-confidence PHI findings that should trigger blocking
- warn-only patterns: lower-confidence heuristics that should be logged but not block
- field-name rules: schema-aware field detectors for structured clinical data

Supported jurisdictions:
- ``IN``: India-oriented patterns used with the DPDPA-era local workflow
- ``US``: United States patterns aligned to HIPAA Safe Harbor-style identifiers
- ``COMMON``: shared cross-jurisdiction patterns merged into both registries

Design rules:
- This module is pure data plus deterministic accessors.
- Patterns are compiled once at import time.
- Jurisdiction-specific patterns take precedence over shared patterns.
- Unsupported jurisdictions fail fast with an explicit error.
"""

from __future__ import annotations

import re

__all__ = [
    "SUPPORTED_JURISDICTIONS",
    "PHIRulesError",
    "get_blocking_patterns",
    "get_warn_patterns",
    "get_all_patterns",
    "get_field_rules",
]

PatternList = list[tuple[str, re.Pattern[str]]]
FieldRuleList = list[tuple[re.Pattern[str], str]]

SUPPORTED_JURISDICTIONS: tuple[str, ...] = ("IN", "US")


class PHIRulesError(ValueError):
    """Raised when an unsupported or malformed PHI-rule jurisdiction is requested."""


# ============================================================================
# COMMON patterns — shared across all jurisdictions
# ============================================================================

_COMMON_BLOCKING: PatternList = [
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    (
        "PHONE",
        re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"),
    ),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("URL", re.compile(r"\bhttps?://[^\s/$.?#].[^\s]*\b", re.I)),
    ("MRN", re.compile(r"\bMRN[-:]?\s*\d{6,10}\b", re.I)),
    ("IP", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    (
        "DATE_ISO",
        re.compile(
            r"\b(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
            r"(?:\s+\d{2}:\d{2}:\d{2})?\b"
        ),
    ),
    (
        "PERSON_NAME_PREFIX",
        re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\b"),
    ),
]

_COMMON_WARN: PatternList = [
    ("NUMERIC_ID", re.compile(r"\b\d{8,10}\b")),
    ("DATE_MDY", re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")),
    ("PERSON_NAME", re.compile(r"\b[A-Z][a-z]{2,15}\s+[A-Z][a-z]{2,15}\b")),
]

_COMMON_FIELD_RULES: FieldRuleList = [
    (re.compile(r"^SUBJID\d*$", re.I), "SUBJECT_ID"),
    (re.compile(r"(?:patient|subject|participant)[-_]?(?:id|num|no)", re.I), "SUBJECT_ID"),
    (re.compile(r"(?:ssn|social_?security)", re.I), "SSN"),
    (re.compile(r"(?:mrn|medical_?record)", re.I), "MRN"),
    (re.compile(r"(?:birth|dob|bday)", re.I), "DOB"),
    (re.compile(r"^(?:IS_)?INIT(?:IALS?)?$", re.I), "INITIALS"),
    (
        re.compile(
            r"(?:munic|city|district|village|town|locality|taluk|panchayat|mandal|tehsil)",
            re.I,
        ),
        "LOCATION",
    ),
    (
        re.compile(
            r"(?:VISDAT|ICFDT|COMPDAT|TBTXDT|ENRDT|SCRDT|RANDDT|DTHDAT|ONSDT|ENDDT"
            r"|ADMDT|DISDT|RXSTDT|RXENDT|FOLDT)",
            re.I,
        ),
        "DATE_CLINICAL",
    ),
    (re.compile(r"(?:_DAT$|_DT$|DATE$|_date$)", re.I), "DATE_CLINICAL"),
    (re.compile(r"(?:SIGN|SIGNATURE)", re.I), "SIGNATURE"),
    (re.compile(r"(?:time_?stamp|created_at|updated_at|modified_at)", re.I), "TIMESTAMP"),
]

# ============================================================================
# INDIA (IN)
# ============================================================================

_IN_BLOCKING: PatternList = [
    ("AADHAAR", re.compile(r"\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("EPIC_VOTER_ID", re.compile(r"\b[A-Z]{3}\d{7}\b")),
    ("INDIAN_DL", re.compile(r"\b[A-Z]{2}\d{2}\s?\d{4}\d{7}\b")),
    ("INDIAN_PASSPORT", re.compile(r"\b[A-Z]\d{7}\b")),
    ("INDIAN_PHONE", re.compile(r"\b(?:\+91[\s-]?)?[6-9]\d{9}\b")),
    ("INDIAN_PIN", re.compile(r"\b[1-9]\d{5}\b")),
]

_IN_WARN: PatternList = [
    ("RATION_CARD", re.compile(r"\b\d{10,12}\b")),
]

_IN_FIELD_RULES: FieldRuleList = [
    (re.compile(r"(?:aadhaar|aadhar|uid_no)", re.I), "AADHAAR"),
    (re.compile(r"(?:pan_?(?:no|num|number|card)?)", re.I), "PAN"),
    (re.compile(r"(?:voter|epic|election)[-_]?(?:id|no|num|card)?", re.I), "EPIC_VOTER_ID"),
    (re.compile(r"(?:driv|licen|dl)[-_]?(?:no|num|number)?", re.I), "INDIAN_DL"),
    (re.compile(r"(?:passport)[-_]?(?:no|num|number)?", re.I), "INDIAN_PASSPORT"),
    (re.compile(r"(?:mobile|phone|contact)[-_]?(?:no|num|number)?", re.I), "PHONE"),
    (re.compile(r"(?:pin_?code|postal|zip)", re.I), "INDIAN_PIN"),
    (re.compile(r"(?:father|mother|spouse|guardian)[-_]?name", re.I), "RELATIVE_NAME"),
    (re.compile(r"(?:caste|tribe|community|religion)", re.I), "SENSITIVE_CATEGORY"),
]

# ============================================================================
# UNITED STATES (US)
# ============================================================================

_US_BLOCKING: PatternList = [
    ("MBI", re.compile(r"\b[1-9][A-Z]\w{2}-?\w{3}-?\w{4}\b")),
    ("DEA", re.compile(r"\b[A-Z]{2}\d{7}\b")),
    ("ZIP_FULL", re.compile(r"\b\d{5}-\d{4}\b")),
]

_US_WARN: PatternList = [
    ("ZIP5", re.compile(r"\b\d{5}\b")),
    ("HEALTH_PLAN_ID", re.compile(r"\b[A-Z]{2,3}\d{8,12}\b")),
]

_US_FIELD_RULES: FieldRuleList = [
    (re.compile(r"(?:beneficiary|health_?plan|insurance)[-_]?(?:id|no|num)", re.I), "HEALTH_PLAN"),
    (re.compile(r"(?:account|certificate|license)[-_]?(?:no|num|number)", re.I), "ACCOUNT_NUMBER"),
    (re.compile(r"(?:vehicle|device|serial)[-_]?(?:id|no|num|number)", re.I), "DEVICE_ID"),
    (re.compile(r"(?:biometric|fingerprint|voiceprint)", re.I), "BIOMETRIC"),
    (re.compile(r"(?:photo|image|face)[-_]?(?:id|file|path|url)", re.I), "PHOTO_REFERENCE"),
    (re.compile(r"(?:phone|fax|telephone)[-_]?(?:no|num|number)?", re.I), "PHONE"),
    (re.compile(r"(?:zip_?code|postal)", re.I), "ZIP_CODE"),
]


def _normalize_jurisdiction(jurisdiction: str) -> str:
    """Normalize and validate a jurisdiction code."""
    if not isinstance(jurisdiction, str):
        raise PHIRulesError("jurisdiction must be a string")
    normalized = jurisdiction.strip().upper()
    if normalized not in SUPPORTED_JURISDICTIONS:
        raise PHIRulesError(
            f"Unsupported jurisdiction: {jurisdiction!r}. Supported: {SUPPORTED_JURISDICTIONS}"
        )
    return normalized


def _merge(jurisdiction_specific: PatternList, common: PatternList) -> PatternList:
    """Merge jurisdiction-specific patterns before common patterns."""
    return [*jurisdiction_specific, *common]


def _merge_fields(jurisdiction_specific: FieldRuleList, common: FieldRuleList) -> FieldRuleList:
    """Merge jurisdiction-specific field rules before common field rules."""
    return [*jurisdiction_specific, *common]


def get_blocking_patterns(jurisdiction: str = "IN") -> PatternList:
    """Return blocking PHI patterns for *jurisdiction* plus shared patterns."""
    jur = _normalize_jurisdiction(jurisdiction)
    if jur == "IN":
        return _merge(_IN_BLOCKING, _COMMON_BLOCKING)
    return _merge(_US_BLOCKING, _COMMON_BLOCKING)


def get_warn_patterns(jurisdiction: str = "IN") -> PatternList:
    """Return warn-only PHI patterns for *jurisdiction* plus shared patterns."""
    jur = _normalize_jurisdiction(jurisdiction)
    if jur == "IN":
        return _merge(_IN_WARN, _COMMON_WARN)
    return _merge(_US_WARN, _COMMON_WARN)


def get_all_patterns(jurisdiction: str = "IN") -> PatternList:
    """Return blocking and warn-only patterns for *jurisdiction*."""
    return [*get_blocking_patterns(jurisdiction), *get_warn_patterns(jurisdiction)]


def get_field_rules(jurisdiction: str = "IN") -> FieldRuleList:
    """Return field-name PHI rules for *jurisdiction* plus shared rules."""
    jur = _normalize_jurisdiction(jurisdiction)
    if jur == "IN":
        return _merge_fields(_IN_FIELD_RULES, _COMMON_FIELD_RULES)
    return _merge_fields(_US_FIELD_RULES, _COMMON_FIELD_RULES)
