"""Canonical jurisdiction-aware PHI pattern registry for RePORTaLiN.

This module is the single supported regex registry for offline sanitization and
query-time PHI gating. It provides:

- **blocking patterns**: high-confidence PHI findings that should trigger blocking
- **warn-only patterns**: lower-confidence heuristics that should be logged
- **field-name rules**: schema-aware field detectors for structured clinical data
- **drop-column rules**: columns that must be removed entirely (staff/IT/timestamps)
- **file-exclusion patterns**: files that must never enter the pipeline
- **date-jitter config**: ±N day per-subject deterministic jitter for clinical dates
- **age-cap config**: ages above a threshold are capped (e.g. >89 → "90+")
- **mortality-mask config**: death dates → year-only
- **sequential-tokenization config**: IDs replaced with sequential tokens

Supported jurisdictions:
- ``IN``: India-oriented patterns used with the DPDPA-era local workflow
- ``US``: United States patterns aligned to HIPAA Safe Harbor-style identifiers
- ``COMMON``: shared cross-jurisdiction patterns merged into both registries

Design rules:
- This module is pure data plus deterministic accessors.
- Patterns are compiled once at import time.
- Jurisdiction-specific patterns take precedence over shared patterns.
- Unsupported jurisdictions fail fast with an explicit error.
- Field rules map column names to *actions*: ``"pseudo"``, ``"drop"``,
  ``"jitter"``, ``"cap"``, ``"mask"``, ``"tokenize"``.
"""

from __future__ import annotations

import re

from scripts.extraction.io.date_parse import DMY_VARIABLES as DMY_VARIABLES  # noqa: PLC0414

__all__ = [
    "SUPPORTED_JURISDICTIONS",
    "PHIRulesError",
    "get_blocking_patterns",
    "get_warn_patterns",
    "get_all_patterns",
    "get_field_rules",
    "get_drop_columns",
    "get_file_exclusions",
    "DATE_JITTER_DAYS",
    "AGE_CAP_THRESHOLD",
    "AGE_CAP_LABEL",
    "DMY_VARIABLES",
    "FieldAction",
]

PatternList = list[tuple[str, re.Pattern[str]]]
# Each field rule maps a column-name regex to (PHI category, action).
# Actions: "pseudo" | "drop" | "jitter" | "cap" | "mask_year" | "tokenize"
#         | "tokenize_family" | "suppress_small_cell" | "keep"
FieldAction = tuple[re.Pattern[str], str, str]
FieldRuleList = list[FieldAction]

SUPPORTED_JURISDICTIONS: tuple[str, ...] = ("IN", "US")


class PHIRulesError(ValueError):
    """Raised when an unsupported or malformed PHI-rule jurisdiction is requested."""


# ============================================================================
# Global de-identification parameters
# ============================================================================

DATE_JITTER_DAYS: int = 15
"""Maximum ± days for per-subject deterministic date jitter."""

AGE_CAP_THRESHOLD: int = 89
"""Ages strictly above this value are capped."""

AGE_CAP_LABEL: str = "90+"
"""Replacement label for capped ages."""

# ============================================================================
# Per-variable date order — re-exported from io.date_parse (canonical source)
# ============================================================================
# The import at the top of this file re-exports DMY_VARIABLES so that code
# doing ``from scripts.security.phi_rules import DMY_VARIABLES`` still works.
# The canonical definition lives in ``scripts.extraction.io.date_parse`` to
# avoid a circular import (extraction.io → security → extraction.io).

# ============================================================================
# File exclusion patterns — files that must NEVER enter the pipeline
# ============================================================================

_FILE_EXCLUSIONS: list[re.Pattern[str]] = [
    re.compile(r"~\$", re.I),                       # Excel lock files
    re.compile(r"\.DS_Store$", re.I),                # macOS junk
    re.compile(r"Thumbs\.db$", re.I),                # Windows junk
    re.compile(r"^\."),                               # hidden files
    re.compile(r"__MACOSX", re.I),                   # macOS archive junk
    re.compile(r"\.bak$", re.I),                     # backup files
    re.compile(r"\.tmp$", re.I),                     # temp files
    re.compile(r"staff|personnel|employee", re.I),   # staff data files
    re.compile(r"contact.*list|phone.*list", re.I),  # contact lists
    re.compile(r"password|credential", re.I),        # credential files
    re.compile(r"consent.*form.*signed", re.I),      # signed consent images
]


def get_file_exclusions() -> list[re.Pattern[str]]:
    """Return compiled patterns for files that must be excluded from extraction."""
    return list(_FILE_EXCLUSIONS)


# ============================================================================
# Columns to DROP entirely — staff/IT/system metadata
# ============================================================================
# These columns are removed wholesale before any pseudonymization because they
# contain staff identifiers, system timestamps, or internal tracking data that
# has no clinical value and must not leak into the clean output.

_DROP_COLUMNS_COMMON: list[re.Pattern[str]] = [
    # Staff / personnel identifiers
    re.compile(r"(?:created|modified|updated|entered|verified)[-_]?by", re.I),
    re.compile(r"(?:data[-_]?entry|crf)[-_]?(?:clerk|operator|tech|user)", re.I),
    re.compile(r"(?:monitor|auditor|reviewer)[-_]?(?:name|id|initials?)", re.I),
    re.compile(r"(?:site[-_]?)?(?:coordinator|investigator|pi)[-_]?(?:name|id|init)", re.I),
    re.compile(r"(?:interviewer|assessor|examiner)[-_]?(?:name|id|initials?)", re.I),
    re.compile(r"(?:nurse|physician|clinician|doctor)[-_]?(?:name|id|initials?)", re.I),
    re.compile(r"staff[-_]?(?:name|id|initials?)", re.I),
    re.compile(r"(?:lab|laboratory)[-_]?(?:tech|technician)[-_]?(?:name|id|initials?)", re.I),

    # System / IT timestamps and tracking
    re.compile(r"(?:created|modified|updated|entered|verified)[-_]?(?:at|on|date|time|ts|timestamp)", re.I),
    re.compile(r"(?:system|server|db|database)[-_]?(?:time|timestamp|date|ts)", re.I),
    re.compile(r"(?:upload|import|export)[-_]?(?:time|timestamp|date|ts)", re.I),
    re.compile(r"(?:last[-_]?)?(?:login|access|sync)[-_]?(?:time|timestamp|date|ts)", re.I),
    re.compile(r"(?:audit[-_]?)?trail", re.I),
    re.compile(r"^(?:row|record)[-_]?(?:id|num|number)$", re.I),
    re.compile(r"(?:session|transaction)[-_]?id", re.I),
    re.compile(r"(?:ip[-_]?address|user[-_]?agent|browser)", re.I),

    # Internal CRF workflow tracking
    re.compile(r"(?:query|discrepancy)[-_]?(?:status|note|comment)", re.I),
    re.compile(r"(?:lock|freeze|sign[-_]?off)[-_]?(?:status|date|by)", re.I),
    re.compile(r"(?:sdv|source[-_]?doc)[-_]?(?:status|date|by)", re.I),
]

_DROP_COLUMNS_IN: list[re.Pattern[str]] = [
    # India-specific staff/system columns
    re.compile(r"(?:asha|anm|anganwadi)[-_]?(?:name|id|worker)", re.I),
    re.compile(r"(?:phc|chc|sub[-_]?centre)[-_]?(?:name|code|id)", re.I),
]

_DROP_COLUMNS_US: list[re.Pattern[str]] = [
    # US-specific system columns
    re.compile(r"(?:ehr|emr)[-_]?(?:id|num|number)", re.I),
]


def get_drop_columns(jurisdiction: str = "IN") -> list[re.Pattern[str]]:
    """Return compiled patterns for columns that must be dropped entirely."""
    jur = _normalize_jurisdiction(jurisdiction)
    if jur == "IN":
        return [*_DROP_COLUMNS_IN, *_DROP_COLUMNS_COMMON]
    return [*_DROP_COLUMNS_US, *_DROP_COLUMNS_COMMON]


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

# ============================================================================
# COMMON field rules — shared across all jurisdictions
# ============================================================================
# Each entry: (column_name_pattern, phi_category, action)
# Actions:
#   "pseudo"     → deterministic pseudonym  [SUBJECT_ID-A1B2C3D4]
#   "drop"       → remove column entirely
#   "jitter"     → ± DATE_JITTER_DAYS per subject
#   "cap"        → if numeric > AGE_CAP_THRESHOLD → AGE_CAP_LABEL
#   "mask_year"  → keep year only (YYYY)
#   "tokenize"   → sequential token (SUBJ-001, SUBJ-002, …)
#   "flag_review" → keep but flag for human review (free-text)

_COMMON_FIELD_RULES: FieldRuleList = [
    # ── Subject / participant identifiers → sequential tokenization ──
    (re.compile(r"^SUBJID$", re.I), "SUBJECT_ID", "tokenize"),
    (re.compile(r"(?:patient|subject|participant)[-_]?(?:id|num|no)", re.I), "SUBJECT_ID", "tokenize"),

    # ── Redundant ID columns → drop ──
    # SUBJID2, SUBJID2_2, etc. are Excel artefacts (duplicate primary keys).
    # Drop them even if the extraction step missed them (defense-in-depth).
    (re.compile(r"^SUBJID\d+(?:_\d+)?$", re.I), "DUPLICATE_ID", "drop"),

    # ── Family / facility identifiers → sequential tokenization ──
    # FID (Family/Facility ID) links individuals into small groups.  A simple
    # hash is insufficient because grouping by FID reveals household
    # demographics that enable re-identification.  Sequential tokenization
    # (FAM-0001, FAM-0002, …) breaks the link to the original value while
    # preserving intra-study grouping for legitimate analysis.
    (re.compile(r"^FID$", re.I), "FAMILY_ID", "tokenize_family"),
    (re.compile(r"(?:family|household)[-_]?(?:id|num|no)", re.I), "FAMILY_ID", "tokenize_family"),
    (re.compile(r"^(?:PHCID|ICTC)$", re.I), "FACILITY_ID", "tokenize_family"),
    (re.compile(r"(?:facility|center|site|clinic|hospital)[-_]?(?:id|code|num|no)", re.I), "FACILITY_ID", "tokenize_family"),

    # ── Contact-count fields → suppress if small group (re-identification risk) ──
    # IS_CONTACTS (number of household contacts) creates a quasi-identifier
    # when combined with FID and demographic fields.  We suppress extreme
    # values (>5) to reduce re-identification risk while preserving analytic
    # utility for typical household sizes.
    (re.compile(r"(?:contacts?_?(?:total|count|6yrs)?$)", re.I), "CONTACT_COUNT", "suppress_small_cell"),

    # ── National identifiers → pseudonymize ──
    (re.compile(r"(?:ssn|social_?security)", re.I), "SSN", "pseudo"),
    (re.compile(r"(?:mrn|medical_?record)", re.I), "MRN", "pseudo"),

    # ── Person names → pseudonymize ──
    (re.compile(r"(?:patient|subject|participant)[-_]?name", re.I), "PERSON_NAME", "pseudo"),
    (re.compile(r"(?:first|last|middle|given|family|sur)[-_]?name", re.I), "PERSON_NAME", "pseudo"),
    (re.compile(r"(?:father|mother|spouse|guardian|next[-_]?of[-_]?kin|caregiver|relative)[-_]?name", re.I), "RELATIVE_NAME", "pseudo"),
    (re.compile(r"(?:emergency|contact)[-_]?(?:person|name)", re.I), "RELATIVE_NAME", "pseudo"),

    # ── Initials → pseudonymize ──
    # Covers: IS_INIT, IC_INIT, HC_INIT, ZN_INIT, CBC_INIT, HIV_INIT,
    #         CX_INIT, EE_INIT, FUA_INIT, FUB_INIT, TC_INITIAL, FC_INIT,
    #         HS_INITIALS, NC_INIT, FOA_INIT, FOB_INIT, FA_INIT, etc.
    (re.compile(r"^(?:[A-Z]{1,4}[-_])?INIT(?:IAL)?S?$", re.I), "INITIALS", "pseudo"),
    (re.compile(r"[-_]INIT(?:IAL)?S?$", re.I), "INITIALS", "pseudo"),
    (re.compile(r"^(?:IS_)?INIT(?:IALS?)?$", re.I), "INITIALS", "pseudo"),

    # ── Signatures → pseudonymize ──
    # Covers: IS_SIGN, IC_SIGN, HC_SIGN, ZN_SIGN, HIV_SIGN, CX_SIGN,
    #         EE_SIGN, FUA_SIGN, FUB_SIGN, SC_SIGN, SC_NAME, etc.
    (re.compile(r"[-_]SIGN$", re.I), "SIGNATURE", "pseudo"),
    (re.compile(r"^(?:[A-Z]{1,4}[-_])?SIGN(?:ATURE)?$", re.I), "SIGNATURE", "pseudo"),
    (re.compile(r"(?:SIGN|SIGNATURE)", re.I), "SIGNATURE", "pseudo"),
    (re.compile(r"^SC_NAME$", re.I), "SIGNATURE", "pseudo"),

    # ── DOB → jitter (same ±N day shift as clinical dates) ──
    # Birthdates are jittered using the same subject-specific offset as visit
    # dates, preserving relative age calculations while de-identifying.
    (re.compile(r"(?:IS_BIRTHDAT|IC_BIRTHDAT|HHC_BRTHDAT|HC_BRTHDAT)", re.I), "DOB", "jitter"),
    (re.compile(r"(?:birth|dob|bday|brthdat)", re.I), "DOB", "jitter"),

    # ── Age fields → cap at 89 ──
    (re.compile(r"^(?:[A-Z]{1,4}[-_])?AGE[YM]?$", re.I), "AGE", "cap"),
    (re.compile(r"^(?:IS_AGE|IS_AGEY|IC_AGE|HHC_AGE|HC_AGE|AE_AGE|CC_AGE)$", re.I), "AGE", "cap"),
    (re.compile(r"(?:^age$|[-_]age$|^age[-_])", re.I), "AGE", "cap"),

    # ── Age-estimate / age-related indicator fields → preserve as-is ──
    # IS_AGEEST = "Age Estimated" (Yes/No or text), IS_TXESTIMATE = "Doses Estimated"
    # These are categorical indicators, NOT names.  Action "keep" means pass-through.
    (re.compile(r"(?:AGEEST|TXESTIMATE)", re.I), "AGE_INDICATOR", "keep"),

    # ── Death dates → year only ──
    (re.compile(r"(?:DTH|DEATH)[-_]?(?:DAT|DATE)", re.I), "DEATH_DATE", "mask_year"),
    (re.compile(r"^(?:FA_DTHDAT|AE_DEATHDAT|EE_DIED)$", re.I), "DEATH_DATE", "mask_year"),

    # ── Clinical dates → jitter ──
    # Specific known clinical date fields across all study forms
    (
        re.compile(
            r"(?:VISDAT|ICFDT|COMPDAT|COMPDTE|TBTXDT|ENRDT|SCRDT|RANDDT|ONSDT|ENDDT"
            r"|ADMDT|DISDT|RXSTDT|RXENDT|FOLDT|VISTDAT|BLDDAT|RECDAT|HIVDAT|IGRADAT"
            r"|CXRDAT|PREGOUTDAT|MBDAT|STDAT|ENDAT|DSTDAT|GIVEDAT|ARTDAT|HBAND"
            r"|HBADAT|HEMDAT|EVENTDAT|AWAREDAT|WOUTDAT|WITHDAT|RLPSDAT|PREGDAT"
            r"|PROCD|MBRECDAT)",
            re.I,
        ),
        "DATE_CLINICAL",
        "jitter",
    ),
    # Generic date-suffix patterns
    (re.compile(r"(?:_DAT$|_DT$|DATE$|_date$)", re.I), "DATE_CLINICAL", "jitter"),
    # Time fields associated with clinical events
    (re.compile(r"(?:_TIM$|_TIME$|_TMON$|BLDTIM|MBTIM|STTIM|RCTIM|ENTIM)", re.I), "TIME_CLINICAL", "jitter"),

    # ── Location → NOT pseudonymized (per user requirement) ──
    # Location fields are kept as-is for analysis.
    # This is an explicit NO-OP entry; the sanitizer skips these.
    # (Documented here so reviewers know the decision was intentional.)

    # ── Lab reference / specimen IDs → pseudonymize ──
    (re.compile(r"(?:LABID|REFID|MBREFID|CX_LABID)", re.I), "LAB_ID", "pseudo"),
    (re.compile(r"(?:specimen|sample|accession)[-_]?(?:id|num|no|number)", re.I), "LAB_ID", "pseudo"),

    # ── Timestamps (system/CRF) → pseudonymize (hash) ──
    # CRF entry timestamps (e.g. Time_Stamp = "07/30/2014 10:10:41 AM") are
    # pseudonymized rather than dropped, so the column is retained with a
    # de-identified value.  System audit timestamps are also hashed.
    (re.compile(r"(?:time_?stamp|created_at|updated_at|modified_at)", re.I), "TIMESTAMP", "pseudo"),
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
    # INDIAN_PIN moved to context-aware pattern below.  The bare regex
    # \b[1-9]\d{5}\b is far too broad — it matches 6-digit clinical values
    # (dates as DDMMYY, dose counts, specimen codes) causing false positives.
    # PIN codes are still caught by the field-name rule for pin_code/postal/zip
    # columns and by the context-aware regex requiring a keyword prefix.
    (
        "INDIAN_PIN",
        re.compile(
            r"(?:pin\s*(?:code)?|postal\s*code|zip)\s*[:=\-]?\s*\b([1-9]\d{5})\b",
            re.I,
        ),
    ),
]

_IN_WARN: PatternList = [
    ("RATION_CARD", re.compile(r"\b\d{10,12}\b")),
]

_IN_FIELD_RULES: FieldRuleList = [
    # ── IS_CONTACTS / contact-count fields — must come BEFORE the phone rule ──
    # These are household contact *counts* (integers), NOT phone contact info.
    # suppress_small_cell caps extreme values; keep passes through.
    (re.compile(r"^IS_CONTACTS$", re.I), "CONTACT_COUNT", "suppress_small_cell"),
    (re.compile(r"^IS_CONTACTS_(?:TOTAL|6YRS)$", re.I), "CONTACT_COUNT", "suppress_small_cell"),

    (re.compile(r"(?:aadhaar|aadhar|uid_no)", re.I), "AADHAAR", "pseudo"),
    (re.compile(r"(?:^|[-_])pan(?:[-_]?(?:no|num|number|card))?(?:$|[-_])", re.I), "PAN", "pseudo"),
    (re.compile(r"(?:voter|epic|election)[-_]?(?:id|no|num|card)?", re.I), "EPIC_VOTER_ID", "pseudo"),
    (re.compile(r"(?:driv|licen|dl)[-_]?(?:no|num|number)?", re.I), "INDIAN_DL", "pseudo"),
    (re.compile(r"(?:passport)[-_]?(?:no|num|number)?", re.I), "INDIAN_PASSPORT", "pseudo"),
    # Phone / contact *info* — require an explicit suffix (no, num, number) or
    # match only "mobile"/"phone" to avoid false-positives on "IS_CONTACTS".
    (re.compile(r"(?:mobile|phone)[-_]?(?:no|num|number)?", re.I), "PHONE", "pseudo"),
    (re.compile(r"contact[-_](?:no|num|number)", re.I), "PHONE", "pseudo"),
    (re.compile(r"(?:pin_?code|postal|zip)", re.I), "INDIAN_PIN", "pseudo"),
    (re.compile(r"(?:father|mother|spouse|guardian)[-_]?name", re.I), "RELATIVE_NAME", "pseudo"),
    (re.compile(r"(?:caste|tribe|community|religion)", re.I), "SENSITIVE_CATEGORY", "pseudo"),
    (re.compile(r"(?:ration[-_]?card)[-_]?(?:no|num|number)?", re.I), "RATION_CARD", "pseudo"),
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
    (re.compile(r"(?:beneficiary|health_?plan|insurance)[-_]?(?:id|no|num)", re.I), "HEALTH_PLAN", "pseudo"),
    (re.compile(r"(?:account|certificate|license)[-_]?(?:no|num|number)", re.I), "ACCOUNT_NUMBER", "pseudo"),
    (re.compile(r"(?:vehicle|device|serial)[-_]?(?:id|no|num|number)", re.I), "DEVICE_ID", "pseudo"),
    (re.compile(r"(?:biometric|fingerprint|voiceprint)", re.I), "BIOMETRIC", "pseudo"),
    (re.compile(r"(?:photo|image|face)[-_]?(?:id|file|path|url)", re.I), "PHOTO_REFERENCE", "pseudo"),
    (re.compile(r"(?:phone|fax|telephone)[-_]?(?:no|num|number)?", re.I), "PHONE", "pseudo"),
    (re.compile(r"(?:zip_?code|postal)", re.I), "ZIP_CODE", "pseudo"),
]


# ============================================================================
# Accessors
# ============================================================================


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
    """Return field-name PHI rules for *jurisdiction* plus shared rules.

    Each rule is a 3-tuple: ``(column_pattern, phi_category, action)``.
    """
    jur = _normalize_jurisdiction(jurisdiction)
    if jur == "IN":
        return _merge_fields(_IN_FIELD_RULES, _COMMON_FIELD_RULES)
    return _merge_fields(_US_FIELD_RULES, _COMMON_FIELD_RULES)
