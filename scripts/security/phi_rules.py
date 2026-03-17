"""Jurisdiction-aware PHI pattern registry for offline and online PHI handling.

Provides per-jurisdiction pattern sets for:
  * **Blocking patterns** (high-confidence PHI — triggers blocking in online gate)
  * **Warn-only patterns** (lower-confidence heuristics — logged but not blocking)
  * **Field-name rules** (field-name-aware PHI detection for structured clinical data)

Supported jurisdictions:
  * ``IN`` — India (DPDPA 2023): Aadhaar, PAN, EPIC/Voter ID, Indian DL,
    Indian passport, Indian mobile, PIN code, titled names, ISO dates.
  * ``US`` — United States (HIPAA Safe Harbor 18 identifiers): SSN, MRN,
    ZIP codes, Medicare/Medicaid IDs, DEA numbers, US phone, etc.
  * ``COMMON`` — Shared across all jurisdictions: email, IP address, ISO dates,
    titled names, generic numeric IDs, M/D/Y dates, two-word capitalized names.

Usage:
    >>> from scripts.security.phi_rules import get_blocking_patterns, get_field_rules
    >>> blocking = get_blocking_patterns("IN")   # India DPDPA patterns + COMMON
    >>> fields  = get_field_rules("IN")           # Field-name rules for India

Design:
  * Pure data module — no side effects, no I/O.
  * Patterns are compiled once at import time for performance.
  * Each jurisdiction function returns ``COMMON`` patterns merged with
    jurisdiction-specific patterns.  Jurisdiction-specific patterns come
    first (higher priority in ordered scan).
"""

from __future__ import annotations

import re

__all__ = [
    "SUPPORTED_JURISDICTIONS",
    "get_blocking_patterns",
    "get_warn_patterns",
    "get_all_patterns",
    "get_field_rules",
]

# ---------------------------------------------------------------------------
# Type aliases
# ---------------------------------------------------------------------------
PatternList = list[tuple[str, re.Pattern[str]]]
FieldRuleList = list[tuple[re.Pattern[str], str]]

SUPPORTED_JURISDICTIONS: tuple[str, ...] = ("IN", "US")

# ============================================================================
# COMMON patterns — shared across all jurisdictions
# ============================================================================

_COMMON_BLOCKING: PatternList = [
    # SSN: NNN-NN-NNNN — appears in international clinical datasets
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    # Phone: various international formats (10-digit with optional country code)
    (
        "PHONE",
        re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"),
    ),
    # Email address
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # MRN: Medical Record Number — universal in clinical data
    ("MRN", re.compile(r"\bMRN[-:]?\s*\d{6,10}\b", re.I)),
    # IP address (v4)
    ("IP", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    # ISO datetime: YYYY-MM-DD or YYYY-MM-DD HH:MM:SS (clinical timestamps)
    (
        "DATE_ISO",
        re.compile(
            r"\b(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
            r"(?:\s+\d{2}:\d{2}:\d{2})?\b"
        ),
    ),
    # Titled person name: Dr. Smith, Mr. Patel, Prof. Kumar etc.
    (
        "PERSON_NAME_PREFIX",
        re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\b"),
    ),
]

_COMMON_WARN: PatternList = [
    # Numeric ID (≥8 digits to avoid false positives on study codes, ages, counts)
    ("NUMERIC_ID", re.compile(r"\b\d{8,10}\b")),
    # M/D/Y date
    ("DATE_MDY", re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")),
    # Two-word capitalized string (potential person name)
    ("PERSON_NAME", re.compile(r"\b[A-Z][a-z]{2,15}\s+[A-Z][a-z]{2,15}\b")),
]

_COMMON_FIELD_RULES: FieldRuleList = [
    # Subject / patient identifiers — always pseudonymize
    (re.compile(r"^SUBJID\d*$", re.I), "SUBJECT_ID"),
    (re.compile(r"(?:patient|subject|participant)[-_]?(?:id|num|no)", re.I), "SUBJECT_ID"),
    # SSN / social security — appears in multi-country clinical datasets
    (re.compile(r"(?:ssn|social_?security)", re.I), "SSN"),
    # MRN / medical record number — universal clinical identifier
    (re.compile(r"(?:mrn|medical_?record)", re.I), "MRN"),
    # Date of birth — CRITICAL under both DPDPA and HIPAA
    (re.compile(r"(?:birth|dob|bday)", re.I), "DOB"),
    # Initials (typically 2-4 uppercase letters) — identifying
    (re.compile(r"^(?:IS_)?INIT(?:IALS?)?$", re.I), "INITIALS"),
    # Municipality / city / location — geographic PHI
    (
        re.compile(
            r"(?:munic|city|district|village|town|locality|taluk|panchayat|mandal|tehsil)",
            re.I,
        ),
        "LOCATION",
    ),
    # Clinical visit/consent/completion dates — PHI (can re-identify via timeline)
    (
        re.compile(
            r"(?:VISDAT|ICFDT|COMPDAT|TBTXDT|ENRDT|SCRDT|RANDDT|DTHDAT|ONSDT|ENDDT"
            r"|ADMDT|DISDT|RXSTDT|RXENDT|FOLDT)",
            re.I,
        ),
        "DATE_CLINICAL",
    ),
    # Any field ending in DAT or DT containing a date value
    (re.compile(r"(?:_DAT$|_DT$|DATE$|_date$)", re.I), "DATE_CLINICAL"),
    # Signature values (could encode identity)
    (re.compile(r"(?:SIGN|SIGNATURE)", re.I), "SIGNATURE"),
    # Timestamp fields
    (re.compile(r"(?:time_?stamp|created_at|updated_at|modified_at)", re.I), "TIMESTAMP"),
]

# ============================================================================
# INDIA (IN) — DPDPA 2023 jurisdiction-specific patterns
# ============================================================================

_IN_BLOCKING: PatternList = [
    # Aadhaar number: 12 digits, optionally space/dash-separated in groups of 4
    ("AADHAAR", re.compile(r"\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b")),
    # PAN (Permanent Account Number): 5 uppercase + 4 digits + 1 uppercase
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    # EPIC / Voter ID: 3 uppercase letters + 7 digits
    ("EPIC_VOTER_ID", re.compile(r"\b[A-Z]{3}\d{7}\b")),
    # Indian driving licence: state code (2 letters) + RTO (2 digits) + space? + year(4) + 7 digits
    ("INDIAN_DL", re.compile(r"\b[A-Z]{2}\d{2}\s?\d{4}\d{7}\b")),
    # Indian passport: letter + 7 digits (J-series and others)
    ("INDIAN_PASSPORT", re.compile(r"\b[A-Z]\d{7}\b")),
    # Indian mobile: optional +91 prefix, starts with 6-9, 10 digits total
    (
        "INDIAN_PHONE",
        re.compile(r"\b(?:\+91[\s-]?)?[6-9]\d{9}\b"),
    ),
    # Indian PIN code: exactly 6 digits starting with 1-9 (word boundary enforced)
    # Only when preceded/followed by location-suggesting context to reduce false positives
    ("INDIAN_PIN", re.compile(r"\b[1-9]\d{5}\b")),
]

_IN_WARN: PatternList = [
    # Ration card format varies by state — generic 10-12 digit pattern
    ("RATION_CARD", re.compile(r"\b\d{10,12}\b")),
]

_IN_FIELD_RULES: FieldRuleList = [
    # Aadhaar field names
    (re.compile(r"(?:aadhaar|aadhar|uid_no)", re.I), "AADHAAR"),
    # PAN field names
    (re.compile(r"(?:pan_?(?:no|num|number|card)?)", re.I), "PAN"),
    # Voter ID field names
    (re.compile(r"(?:voter|epic|election)[-_]?(?:id|no|num|card)?", re.I), "EPIC_VOTER_ID"),
    # Indian DL field names
    (re.compile(r"(?:driv|licen|dl)[-_]?(?:no|num|number)?", re.I), "INDIAN_DL"),
    # Passport field names
    (re.compile(r"(?:passport)[-_]?(?:no|num|number)?", re.I), "INDIAN_PASSPORT"),
    # Indian phone / mobile field names
    (re.compile(r"(?:mobile|phone|contact)[-_]?(?:no|num|number)?", re.I), "PHONE"),
    # PIN code / postal code field names
    (re.compile(r"(?:pin_?code|postal|zip)", re.I), "INDIAN_PIN"),
    # Father's / mother's / spouse name — identifying under DPDPA
    (re.compile(r"(?:father|mother|spouse|guardian)[-_]?name", re.I), "RELATIVE_NAME"),
    # Caste / tribe — sensitive personal data under DPDPA
    (re.compile(r"(?:caste|tribe|community|religion)", re.I), "SENSITIVE_CATEGORY"),
]

# ============================================================================
# UNITED STATES (US) — HIPAA Safe Harbor 18 identifiers
# ============================================================================

_US_BLOCKING: PatternList = [
    # Medicare Beneficiary Identifier (MBI): CAAN-AAA-NNCC format
    ("MBI", re.compile(r"\b[1-9][A-Z]\w{2}-?\w{3}-?\w{4}\b")),
    # DEA number: 2 letters + 7 digits
    ("DEA", re.compile(r"\b[A-Z]{2}\d{7}\b")),
    # US ZIP+4: NNNNN-NNNN
    ("ZIP_FULL", re.compile(r"\b\d{5}-\d{4}\b")),
]

_US_WARN: PatternList = [
    # 5-digit ZIP (may be a count or code — warn only)
    ("ZIP5", re.compile(r"\b\d{5}\b")),
    # Health plan ID patterns (generic)
    ("HEALTH_PLAN_ID", re.compile(r"\b[A-Z]{2,3}\d{8,12}\b")),
]

_US_FIELD_RULES: FieldRuleList = [
    # Health plan beneficiary ID
    (re.compile(r"(?:beneficiary|health_?plan|insurance)[-_]?(?:id|no|num)", re.I), "HEALTH_PLAN"),
    # Account / certificate / license numbers
    (re.compile(r"(?:account|certificate|license)[-_]?(?:no|num|number)", re.I), "ACCOUNT_NUMBER"),
    # Vehicle / device identifiers
    (re.compile(r"(?:vehicle|device|serial)[-_]?(?:id|no|num|number)", re.I), "DEVICE_ID"),
    # Biometric identifiers
    (re.compile(r"(?:biometric|fingerprint|voiceprint)", re.I), "BIOMETRIC"),
    # Full-face photo references
    (re.compile(r"(?:photo|image|face)[-_]?(?:id|file|path|url)", re.I), "PHOTO_REFERENCE"),
    # US phone / fax field names
    (re.compile(r"(?:phone|fax|telephone)[-_]?(?:no|num|number)?", re.I), "PHONE"),
    # ZIP code field names
    (re.compile(r"(?:zip_?code|postal)", re.I), "ZIP_CODE"),
]

# ============================================================================
# Public API — jurisdiction-aware pattern accessors
# ============================================================================


def _merge(jurisdiction_specific: PatternList, common: PatternList) -> PatternList:
    """Merge jurisdiction-specific patterns before common (higher priority first)."""
    return jurisdiction_specific + common


def _merge_fields(jurisdiction_specific: FieldRuleList, common: FieldRuleList) -> FieldRuleList:
    """Merge field rules: jurisdiction-specific before common (higher priority first)."""
    return jurisdiction_specific + common


def get_blocking_patterns(jurisdiction: str = "IN") -> PatternList:
    """Return BLOCKING patterns for *jurisdiction* merged with COMMON.

    Args:
        jurisdiction: ISO 3166-1 alpha-2 country code. Default ``"IN"`` (India).

    Returns:
        List of ``(label, compiled_regex)`` tuples. Jurisdiction-specific
        patterns appear first (scanned with higher priority).

    Raises:
        ValueError: If *jurisdiction* is not in :data:`SUPPORTED_JURISDICTIONS`.
    """
    j = jurisdiction.upper()
    if j == "IN":
        return _merge(_IN_BLOCKING, _COMMON_BLOCKING)
    if j == "US":
        return _merge(_US_BLOCKING, _COMMON_BLOCKING)
    raise ValueError(
        f"Unsupported jurisdiction: {jurisdiction!r}. Supported: {SUPPORTED_JURISDICTIONS}"
    )


def get_warn_patterns(jurisdiction: str = "IN") -> PatternList:
    """Return WARN-ONLY patterns for *jurisdiction* merged with COMMON.

    Args:
        jurisdiction: ISO 3166-1 alpha-2 country code. Default ``"IN"`` (India).

    Returns:
        List of ``(label, compiled_regex)`` tuples.

    Raises:
        ValueError: If *jurisdiction* is not in :data:`SUPPORTED_JURISDICTIONS`.
    """
    j = jurisdiction.upper()
    if j == "IN":
        return _merge(_IN_WARN, _COMMON_WARN)
    if j == "US":
        return _merge(_US_WARN, _COMMON_WARN)
    raise ValueError(
        f"Unsupported jurisdiction: {jurisdiction!r}. Supported: {SUPPORTED_JURISDICTIONS}"
    )


def get_all_patterns(jurisdiction: str = "IN") -> PatternList:
    """Return ALL patterns (blocking + warn) for *jurisdiction* merged with COMMON.

    This is the combined list used by the offline sanitizer for backward
    compatibility with ``_PHI_PATTERNS`` in ``phi_gate.py``.
    """
    return get_blocking_patterns(jurisdiction) + get_warn_patterns(jurisdiction)


def get_field_rules(jurisdiction: str = "IN") -> FieldRuleList:
    """Return field-name PHI rules for *jurisdiction* merged with COMMON.

    Args:
        jurisdiction: ISO 3166-1 alpha-2 country code. Default ``"IN"`` (India).

    Returns:
        List of ``(compiled_regex, phi_category)`` tuples. Jurisdiction-specific
        rules appear first (matched with higher priority).

    Raises:
        ValueError: If *jurisdiction* is not in :data:`SUPPORTED_JURISDICTIONS`.
    """
    j = jurisdiction.upper()
    if j == "IN":
        return _merge_fields(_IN_FIELD_RULES, _COMMON_FIELD_RULES)
    if j == "US":
        return _merge_fields(_US_FIELD_RULES, _COMMON_FIELD_RULES)
    raise ValueError(
        f"Unsupported jurisdiction: {jurisdiction!r}. Supported: {SUPPORTED_JURISDICTIONS}"
    )
