"""Canonical jurisdiction-aware PHI pattern registry for RePORTaLiN.

This module is the **single source of truth** for all PHI/PII detection
rules used by both the offline sanitizer and the query-time gate.

Variable classification (per user requirements, 2026-04-01):

    ┌─────────────────────────────────┬──────────┬────────────────────────────┐
    │ Variable type                   │ PHI?     │ Action                     │
    ├─────────────────────────────────┼──────────┼────────────────────────────┤
    │ Birthdate / DOB                 │ Direct   │ mask_year (YYYY only)      │
    │ Subject ID                      │ Direct   │ tokenize (SUBJ-0001)       │
    │ Family / Facility ID            │ Indirect │ tokenize (FAM-0001)        │
    │ Date of visit / any date        │ Indirect │ jitter ±15 days            │
    │ Name (patient/staff/any)        │ Direct   │ **drop** (column removed)  │
    │ Relative / guardian name        │ Direct   │ **drop** (column removed)  │
    │ Person initials (XX_INIT)       │ Direct   │ **drop** (column removed)  │
    │ Signatures / sign ID            │ Staff    │ **drop** (column removed)  │
    │ Collector / Investigator ID     │ Staff    │ **drop** (column removed)  │
    │ Lab technician name/ID          │ Staff    │ **drop** (column removed)  │
    │ Staff / personnel identifiers   │ Staff    │ **drop** (column removed)  │
    │ Facility / clinic name          │ Indirect │ **drop** (column removed)  │
    │ Marital status                  │ Sensitive│ generalize                 │
    │ Religion                        │ Sensitive│ **drop** (column removed)  │
    │ Caste / tribe / community       │ Sensitive│ **drop** (column removed)  │
    │ Language                        │ Sensitive│ **drop** (column removed)  │
    │ Education level                 │ Sensitive│ generalize                 │
    │ Job / occupation                │ Sensitive│ generalize                 │
    │ Income / wages                  │ Sensitive│ generalize (range)         │
    │ Hours of labour                 │ Sensitive│ **drop** (column removed)  │
    │ Hospital type (categorical)     │ Indirect │ generalize                 │
    │ System timestamps               │ System   │ **drop** (column removed)  │
    │ Death date                      │ Direct   │ mask_year (YYYY only)      │
    │ Place of death                  │ Indirect │ **drop** (column removed)  │
    │ Age                             │ Indirect │ cap at 89 → "90+"         │
    │ National IDs (Aadhaar/PAN/etc.) │ Direct   │ pseudo                     │
    │ Phone / email / IP              │ Direct   │ pseudo                     │
    │ Duplicate/redundant IDs         │ Direct   │ **drop** (column removed)  │
    └─────────────────────────────────┴──────────┴────────────────────────────┘

Actions:
    "drop"              Remove column entirely from output.
    "pseudo"            Deterministic pseudonym: [LABEL-A1B2C3D4].
    "tokenize"          Sequential token: SUBJ-0001, SUBJ-0002, …
    "tokenize_family"   Sequential token: FAM-0001, FAM-0002, …
    "jitter"            ± DATE_JITTER_DAYS per subject (deterministic).
    "mask_year"         Keep year only (YYYY).
    "cap"               Cap numeric age > AGE_CAP_THRESHOLD → AGE_CAP_LABEL.
    "generalize"        Map to broad category (sanitizer implements mapping).
    "suppress_small_cell"  Cap extreme counts that risk re-identification.
    "keep"              Pass through unchanged (clinical indicators).

Supported jurisdictions: IN, US.
Unsupported jurisdictions fail fast with PHIRulesError.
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
    "MARITAL_GENERALIZATION",
    "EDUCATION_GENERALIZATION",
    "OCCUPATION_GENERALIZATION",
    "INCOME_GENERALIZATION",
    "FACILITY_GENERALIZATION",
]

PatternList = list[tuple[str, re.Pattern[str]]]
# (column_name_pattern, PHI_category, action)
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
# Columns to DROP entirely
# ============================================================================
# POLICY (2026-04-01): All person-identifying columns (names, initials,
# signatures, staff IDs, lab tech names/IDs, etc.) are DROPPED entirely via
# field rules in _COMMON_FIELD_RULES.  The _DROP_COLUMNS lists below handle
# only batch/scan artefacts and person-identifier patterns that need to be
# caught at the column-name level before field rules are evaluated.

_DROP_COLUMNS_COMMON: list[re.Pattern[str]] = [
    # ── Batch/scan processing metadata (no clinical value, safe to drop) ──
    re.compile(r"^Batch", re.I),                     # BatchCust1-5, BatchDir, BatchNo, BatchPgCnt, etc.
    re.compile(r"^Verify_Wks$", re.I),
    re.compile(r"^Suspense_File$", re.I),
    re.compile(r"^Remote_(?:Cmp|Fax|Phn|User)$", re.I),  # scanning system remote fields
    re.compile(r"^Route_To$", re.I),                 # scanning workflow routing
    re.compile(r"^OrigPgSeq$", re.I),                # original page sequence (scan artefact)
    re.compile(r"^Orig_File$", re.I),                # original file path (may leak source info)

    # ── Person initials (XX_INIT) — staff identifiers ──
    re.compile(r"[-_]INIT(?:IAL)?S?(?:[-_]?\d+)?$", re.I),
    re.compile(r"^(?:[A-Z]{1,4}[-_])?INIT(?:IAL)?S?(?:[-_]?\d+)?$", re.I),
    re.compile(r"^TC_INITIAL(?:[-_]?\d+)?$", re.I),

    # ── Signatures / Sign ID — staff identifiers ──
    re.compile(r"[-_]SIGN(?:[-_]?\d+)?$", re.I),
    re.compile(r"^(?:[A-Z]{1,4}[-_])?SIGN(?:[-_]?\d+)?$", re.I),
    re.compile(r"COLLSIGN(?:[-_]?\d+)?$", re.I),
    re.compile(r"(?:COLLSIG|LINSIG|LOUTSIG|REPOSINSIG)(?:[-_]?\d+)?$", re.I),
]

_DROP_COLUMNS_IN: list[re.Pattern[str]] = [
    re.compile(r"(?:asha|anm|anganwadi)[-_]?(?:name|id|worker)", re.I),
    # TODO: PHCID drop commented out per user request — columns should be kept,
    # values masked/tokenized instead. PHCID contains 3-letter codes identifying
    # specific Primary Health Centers (e.g., "LPT", "VLR", "MPM").
    # Uncomment to drop the column entirely in the future:
    # re.compile(r"(?:phc|chc|sub[-_]?centre)[-_]?(?:name|code|id)", re.I),
]

_DROP_COLUMNS_US: list[re.Pattern[str]] = [
    re.compile(r"(?:ehr|emr)[-_]?(?:id|num|number)", re.I),
]


def get_drop_columns(jurisdiction: str = "IN") -> list[re.Pattern[str]]:
    """Return compiled patterns for columns that must be dropped entirely."""
    jur = _normalize_jurisdiction(jurisdiction)
    if jur == "IN":
        return [*_DROP_COLUMNS_IN, *_DROP_COLUMNS_COMMON]
    return [*_DROP_COLUMNS_US, *_DROP_COLUMNS_COMMON]


# ============================================================================
# COMMON blocking patterns — high-confidence PHI in free text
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
# COMMON field rules — applied to every jurisdiction
# ============================================================================
# Priority: rules are checked top-to-bottom; first match wins.

_COMMON_FIELD_RULES: FieldRuleList = [
    # ── Subject ID → sequential tokenization ──
    (re.compile(r"^SUBJID$", re.I), "SUBJECT_ID", "tokenize"),
    (re.compile(r"^NC_SUBJID$", re.I), "SUBJECT_ID", "tokenize"),
    (re.compile(r"(?:patient|subject|participant)[-_]?(?:id|num|no)", re.I), "SUBJECT_ID", "tokenize"),

    # ── Duplicate/redundant subject IDs — Excel artefacts → drop ──
    # SUBJID2, SUBJID3, SUBJID_1, SUBJID_2, SUBJID2_2, SUBJID4_2, etc.
    (re.compile(r"^SUBJID\d+(?:_\d+)?$", re.I), "SUBJECT_ID", "drop"),
    (re.compile(r"^SUBJID_\d+$", re.I), "SUBJECT_ID", "drop"),

    # ── Family / Facility ID → sequential tokenization ──
    (re.compile(r"^PHCID$", re.I), "FACILITY_ID", "tokenize_family"),
    (re.compile(r"^FID$", re.I), "FAMILY_ID", "tokenize_family"),
    # FID2, FID3, FID4, FID5 — variant/duplicate family IDs from different sheets
    (re.compile(r"^FID\d+$", re.I), "FAMILY_ID", "tokenize_family"),
    # CM_FID, NC_FID — prefixed family IDs in smear/non-consent forms
    (re.compile(r"^(?:[A-Z]{1,4}[-_])?FID\d*$", re.I), "FAMILY_ID", "tokenize_family"),
    (re.compile(r"(?:family|household)[-_]?(?:id|num|no)", re.I), "FAMILY_ID", "tokenize_family"),
    (re.compile(r"^ICTC$", re.I), "FACILITY_ID", "tokenize_family"),
    (re.compile(r"(?:facility|center|site|clinic|hospital)[-_]?(?:id|code|num|no)", re.I), "FACILITY_ID", "tokenize_family"),

    # ── Co-enrollment IDs → pseudonymize (cross-study identifiers) ──
    # COE_COENRLID, COE_COENRLID2, COE_COENRLID3
    (re.compile(r"COENRL(?:ID)?\d*$", re.I), "CO_ENROLL_ID", "pseudo"),

    # ── CSID — case/specimen tracking ID → pseudonymize ──
    (re.compile(r"^CSID$", re.I), "CASE_ID", "pseudo"),

    # ── Treatment Unit ID / DMC ID → drop (site identifiers) ──
    (re.compile(r"[-_]?TUID(?:CHG)?$", re.I), "SITE_ID", "drop"),
    (re.compile(r"[-_]?DMCID(?:CHG)?$", re.I), "SITE_ID", "drop"),

    # ── ID change tracking fields → pseudonymize (link to subject identity) ──
    # HC_IDNA, IC_IDNA, FUA_IDCHGNA, FUB_IDCHGNA — track subject ID changes
    (re.compile(r"[-_]IDNA$", re.I), "ID_CHANGE", "pseudo"),
    (re.compile(r"[-_]IDCHG(?:NA)?$", re.I), "ID_CHANGE", "pseudo"),

    # ── Form / CRF tracking IDs → pseudonymize ──
    # FormIDMthd, Form_Id — scanning/data-entry form IDs
    (re.compile(r"^Form[-_]?ID", re.I), "FORM_ID", "pseudo"),
    (re.compile(r"^Form_Id$", re.I), "FORM_ID", "pseudo"),

    # ── Remote bid/uid (system/scanning IDs) → pseudonymize ──
    (re.compile(r"^Remote[-_]?(?:Bid|Uid)$", re.I), "REMOTE_ID", "pseudo"),

    # ── National identifiers → pseudonymize ──
    (re.compile(r"(?:ssn|social_?security)", re.I), "SSN", "pseudo"),
    (re.compile(r"(?:mrn|medical_?record)", re.I), "MRN", "pseudo"),

    # ── Person names → drop (all name fields removed entirely) ──
    (re.compile(r"(?:patient|subject|participant)[-_]?name", re.I), "PERSON_NAME", "drop"),
    (re.compile(r"(?:first|last|middle|given|family|sur)[-_]?name", re.I), "PERSON_NAME", "drop"),
    (re.compile(r"^First_Name$", re.I), "PERSON_NAME", "drop"),
    (re.compile(r"(?:father|mother|spouse|guardian|next[-_]?of[-_]?kin|caregiver|relative)[-_]?name", re.I), "RELATIVE_NAME", "drop"),
    (re.compile(r"(?:emergency|contact)[-_]?(?:person|name)", re.I), "RELATIVE_NAME", "drop"),
    # SC_NAME — staff name (e.g. "G BABU")
    (re.compile(r"^SC_NAME$", re.I), "STAFF_NAME", "drop"),
    # RE_DOTSCLINNAME — DOTS clinic name (identifying facility location)
    (re.compile(r"CLINNAME", re.I), "FACILITY_NAME", "drop"),
    # Any field ending in _NAME that might contain a person/facility name
    (re.compile(r"[-_]NAME$", re.I), "PERSON_NAME", "drop"),

    # ── Person initials (XX_INIT) → drop (staff/collector identifiers) ──
    # IS_INIT, IC_INIT, HC_INIT, ZN_INIT, CBC_INIT, HIV_INIT, CX_INIT, EE_INIT,
    # FUA_INIT, FUB_INIT, FUB_INIT_2, TC_INITIAL, FC_INIT, HS_INITIALS, NC_INIT, etc.
    (re.compile(r"[-_]INIT(?:IAL)?S?(?:[-_]?\d+)?$", re.I), "PERSON_INITIALS", "drop"),
    (re.compile(r"^(?:[A-Z]{1,4}[-_])?INIT(?:IAL)?S?(?:[-_]?\d+)?$", re.I), "PERSON_INITIALS", "drop"),
    (re.compile(r"^TC_INITIAL(?:[-_]?\d+)?$", re.I), "PERSON_INITIALS", "drop"),

    # ── Signatures / Sign ID → drop (staff identifiers) ──
    # AE_SIGN, CC_SIGN, CX_SIGN, FUB_SIGN_2, etc.
    (re.compile(r"[-_]SIGN(?:[-_]?\d+)?$", re.I), "SIGNATURE", "drop"),
    (re.compile(r"^(?:[A-Z]{1,4}[-_])?SIGN(?:[-_]?\d+)?$", re.I), "SIGNATURE", "drop"),
    (re.compile(r"COLLSIGN(?:[-_]?\d+)?$", re.I), "SIGNATURE", "drop"),
    (re.compile(r"(?:COLLSIG|LINSIG|LOUTSIG|REPOSINSIG)(?:[-_]?\d+)?$", re.I), "SIGNATURE", "drop"),

    # ── Staff / personnel identifiers → drop ──
    (re.compile(r"(?:created|modified|updated|entered|verified)[-_]?by", re.I), "STAFF_ID", "drop"),
    (re.compile(r"(?:data[-_]?entry|crf)[-_]?(?:clerk|operator|tech|user)", re.I), "STAFF_ID", "drop"),
    (re.compile(r"(?:monitor|auditor|reviewer)[-_]?(?:name|id|initials?)", re.I), "STAFF_ID", "drop"),
    (re.compile(r"(?:site[-_]?)?(?:coordinator|investigator|pi)[-_]?(?:name|id|init)", re.I), "STAFF_ID", "drop"),
    (re.compile(r"(?:interviewer|assessor|examiner)[-_]?(?:name|id|initials?)", re.I), "STAFF_ID", "drop"),
    (re.compile(r"(?:nurse|physician|clinician|doctor)[-_]?(?:name|id|initials?)", re.I), "STAFF_ID", "drop"),
    (re.compile(r"staff[-_]?(?:name|id|initials?)", re.I), "STAFF_ID", "drop"),

    # ── Lab technician names/IDs → drop ──
    (re.compile(r"(?:lab|laboratory)[-_]?(?:tech|technician)[-_]?(?:name|id|initials?)", re.I), "LAB_TECH", "drop"),
    (re.compile(r"(?:LINTTECH|LOUTTECH|REPOSINTECH)", re.I), "LAB_TECH", "drop"),

    # ── Collector IDs → drop ──
    (re.compile(r"COLLTID", re.I), "COLLECTOR_ID", "drop"),
    (re.compile(r"COLLTNUM", re.I), "COLLECTOR_ID", "drop"),
    # COLLTMG — collector/collection method group (still linked to collector)
    (re.compile(r"COLLTMG", re.I), "COLLECTOR_ID", "drop"),
    # COLLTYP — collection type (clinical, keep as-is)
    (re.compile(r"COLLTYP", re.I), "COLLECTION_TYPE", "keep"),
    (re.compile(r"SC_.*PROCID", re.I), "COLLECTOR_ID", "drop"),
    (re.compile(r"^SC_PROCID$", re.I), "COLLECTOR_ID", "drop"),

    # ── TB incidence ID → pseudonymize (cross-references subjects) ──
    (re.compile(r"TBINCID", re.I), "TB_INCIDENCE_ID", "pseudo"),

    # ── Medication IDs (ARTIDN, DIAIDN, OCMIDN, TBPROIDN) → pseudonymize ──
    # These are coded medication identifiers that could cross-reference subjects
    (re.compile(r"(?:ARTIDN|DIAIDN|OCMIDN|TBPROIDN)", re.I), "MEDICATION_ID", "pseudo"),

    # ── Lab accession / tracking numbers → drop ──
    (re.compile(r"LBACCID$", re.I), "LAB_ACCESSION", "drop"),
    (re.compile(r"SC_.*LBACCID", re.I), "LAB_ACCESSION", "drop"),
    (re.compile(r"^ST_LACCNUM$", re.I), "LAB_ACCESSION", "drop"),
    (re.compile(r"^ST_LOUTTRAC$", re.I), "LAB_ACCESSION", "drop"),
    (re.compile(r"^chestxno$", re.I), "LAB_ACCESSION", "drop"),

    # ── DOB → mask to year only (YYYY) ──
    (re.compile(r"(?:IS_BIRTHDAT|IC_BIRTHDAT|HHC_BRTHDAT|HC_BRTHDAT)", re.I), "DOB", "mask_year"),
    (re.compile(r"(?:birth|dob|bday|brthdat)", re.I), "DOB", "mask_year"),

    # ── Age fields → cap at 89 ──
    (re.compile(r"^(?:IS_AGE|IC_AGE|HHC_AGE|HC_AGE|AE_AGE|CC_AGE|NC_AGE)$", re.I), "AGE", "cap"),
    (re.compile(r"^(?:[A-Z]{1,4}[-_])?AGE$", re.I), "AGE", "cap"),
    (re.compile(r"^Age$", re.I), "AGE", "cap"),

    # ── Age indicators → keep (categorical Yes/No, not numeric age) ──
    (re.compile(r"(?:AGEEST|AGEY|TXESTIMATE)", re.I), "AGE_INDICATOR", "keep"),

    # ── Gestational age → keep (clinical measure, not person age) ──
    # CC_GESTAGE, IC_GESTAGE, HC_GESTAGE, FUA_GESTAGE, FUA_GESTAGE_2, FUB_GESTAGE
    (re.compile(r"GESTAGE", re.I), "GESTATIONAL_AGE", "keep"),
    # CC_MENSESAGE — age at menarche (clinical)
    (re.compile(r"MENSESAGE", re.I), "CLINICAL_AGE", "keep"),

    # ── PTB age / PTB married — clinical case-definition flags → keep ──
    # HHC_PTBage, IS_PTBage — age of PTB case (clinical reference)
    # HHC_PTBmarried, IS_PTBmarried — married status of PTB case (binary flag)
    (re.compile(r"PTBage", re.I), "CLINICAL_AGE", "keep"),
    (re.compile(r"PTBmarried", re.I), "MARITAL_INDICATOR", "keep"),

    # ── Death dates → mask to year only ──
    (re.compile(r"(?:DTH|DEATH)[-_]?(?:DAT|DATE)", re.I), "DEATH_DATE", "mask_year"),
    (re.compile(r"^(?:FA_DTHDAT|FB_DTHDAT|AE_DEATHDAT)$", re.I), "DEATH_DATE", "mask_year"),

    # ── Death-related categorical indicators → keep (clinical value) ──
    (re.compile(r"^EE_DIED$", re.I), "DEATH_INDICATOR", "keep"),
    (re.compile(r"^EE_DIEDTB$", re.I), "DEATH_INDICATOR", "keep"),
    (re.compile(r"^EE_NUMDIED$", re.I), "DEATH_INDICATOR", "keep"),

    # ── Place of death / death source info → drop (identifying) ──
    (re.compile(r"(?:PLACE_?OF_?DEATH|DEATH_?PLACE)", re.I), "DEATH_PLACE", "drop"),
    (re.compile(r"(?:DTHSRC|DTHSRCSP|DTHCAUSSP)$", re.I), "DEATH_SOURCE", "drop"),

    # ── System timestamps → drop (keep column, mask value) ──
    # Time_Stamp / TIME_STAMP — CRF entry timestamps
    (re.compile(r"^time_?stamp$", re.I), "SYSTEM_TIMESTAMP", "drop"),
    (re.compile(r"(?:created|modified|updated|entered|verified)[-_]?(?:at|on|date|time|ts|timestamp)", re.I), "SYSTEM_TIMESTAMP", "drop"),
    (re.compile(r"(?:system|server|db|database)[-_]?(?:time|timestamp|date|ts)", re.I), "SYSTEM_TIMESTAMP", "drop"),
    (re.compile(r"(?:upload|import|export)[-_]?(?:time|timestamp|date|ts)", re.I), "SYSTEM_TIMESTAMP", "drop"),
    (re.compile(r"(?:last[-_]?)?(?:login|access|sync)[-_]?(?:time|timestamp|date|ts)", re.I), "SYSTEM_TIMESTAMP", "drop"),

    # ── Internal CRF workflow tracking → drop ──
    (re.compile(r"(?:audit[-_]?)?trail", re.I), "CRF_TRACKING", "drop"),
    (re.compile(r"^(?:row|record)[-_]?(?:id|num|number)$", re.I), "CRF_TRACKING", "drop"),
    (re.compile(r"(?:session|transaction)[-_]?id", re.I), "CRF_TRACKING", "drop"),
    (re.compile(r"(?:ip[-_]?address|user[-_]?agent|browser)", re.I), "CRF_TRACKING", "drop"),
    (re.compile(r"(?:query|discrepancy)[-_]?(?:status|note|comment)", re.I), "CRF_TRACKING", "drop"),
    (re.compile(r"(?:lock|freeze|sign[-_]?off)[-_]?(?:status|date|by)", re.I), "CRF_TRACKING", "drop"),
    (re.compile(r"(?:sdv|source[-_]?doc)[-_]?(?:status|date|by)", re.I), "CRF_TRACKING", "drop"),

    # ── Specimen tracking timestamps → drop ──
    (re.compile(r"(?:LINTIM|LOUTTIM|REPOSINTIM|COLLTIM)$", re.I), "SPECIMEN_TIMESTAMP", "drop"),
    (re.compile(r"^ST_RESPOSINDAT$", re.I), "SPECIMEN_TIMESTAMP", "drop"),

    # ── Clinical dates → jitter ──
    (
        re.compile(
            r"(?:VISDAT|ICFDT|COMPDAT|COMPDTE|TBTXDT|ENRDT|SCRDT|RANDDT|ONSDT|ENDDT"
            r"|ADMDT|DISDT|RXSTDT|RXENDT|FOLDT|VISTDAT|BLDDAT|RECDAT|HIVDAT|IGRADAT"
            r"|CXRDAT|PREGOUTDAT|MBDAT|STDAT|ENDAT|DSTDAT|GIVEDAT|ARTDAT|HBAND"
            r"|HBADAT|HEMDAT|EVENTDAT|AWAREDAT|WOUTDAT|WITHDAT|RLPSDAT|PREGDAT"
            r"|PROCD|MBRECDAT|PROCDAT|COLLDAT|LINDAT|LOUTDAT|GENOPROCDAT|GENORECDAT"
            r"|PAXPROCDAT|PAXRECDAT|PBMCPROCDAT|PBMCRECDAT|PLASMAPROCDAT|PLASMARECDAT"
            r"|QTFGITPROCDAT|QTFGITRECDAT|SLVPROCDAT|SLVRECDAT|URNPROCDAT|URNRECDAT"
            r"|ARTSTDAT|ARTENDAT|INHSTDAT|INHENDAT|RIFSTDAT|RIFENDAT"
            r"|PROPHSTDAT|PROPHENDAT|RPTSTDAT|RPTENDAT|COMPDATE|xraydat"
            r"|PREGOUTDAT_2|COMPDAT_2|MBDAT2|SC_URNPROC80DAT"
            r"|CAREDAT|TBDIAGDAT|ENROLLDAT|CD4DAT|LNDAT|LNDATND"
            r"|GENOPROC80DAT|PAXPROC80DAT|PBMCPROC80DAT|PLASMAPROC80DAT"
            r"|QTFGITPROC80DAT|SLVPROC80DAT|URNPROC80DAT"
            r"|LIQENDAT|LIQSTDAT|SOLENDAT|SOLSTDAT|MBDATNR|MBDATNR2|RECDAT2"
            r"|BatchRDate)",
            re.I,
        ),
        "DATE_CLINICAL",
        "jitter",
    ),
    # Generic date-suffix patterns (catch-all for any field ending in DAT/DATE/DT)
    (re.compile(r"(?:_?DAT\d*$|_DT$|DATE\d*$|_date$)", re.I), "DATE_CLINICAL", "jitter"),
    (re.compile(r"^TST_DAT\d+$", re.I), "DATE_CLINICAL", "jitter"),
    (re.compile(r"^TST_ENDAT\d+$", re.I), "DATE_CLINICAL", "jitter"),
    # DATND suffix — date fields with "not done" variant (still dates when populated)
    (re.compile(r"DATND\d*$", re.I), "DATE_CLINICAL", "jitter"),

    # ── Clinical time fields → keep (time-of-day for specimen collection) ──
    # SC_BLDTIM, CX_MBTIM, CX_STTIM, etc. — time-of-day only (HH:MM or HHMM)
    # Comprehensive pattern: any field ending in TIM, TIMA, TIMB, TIME, TMON
    # plus specific receipt/processing times (RECTIM, RECTIMA, etc.)
    (re.compile(r"(?:_TIM\d*$|_TIME$|_TMON$|BLDTIM|MBTIM|STTIM|RCTIM|ENTIM)", re.I), "TIME_CLINICAL", "keep"),
    # Additional specimen time patterns: SC_*TIMA, SC_*TIMB, SC_*TIMb (lowercase b)
    (re.compile(r"(?:TIMA$|TIMB$|TIMb$)", re.I), "TIME_CLINICAL", "keep"),
    # Specific receipt/processing time fields (RECTIM, RECTIM variants)
    (re.compile(r"RECTIM", re.I), "TIME_CLINICAL", "keep"),
    # SC_SPUTIMA/B, SC_WBTIMA/B, sc_WBTIMB, sc_cbctimA, SC_helmtima, SC_CBCTIMB
    (re.compile(r"(?:SPUTIM|WBTIM|cbctim|helmtim|HELMTIM|QUANTIM)", re.I), "TIME_CLINICAL", "keep"),
    # CC_TRVTIM — travel time to clinic (clinical)
    (re.compile(r"TRVTIM", re.I), "TIME_CLINICAL", "keep"),
    # IC_HHTBTIME — household TB contact time (clinical)
    (re.compile(r"HHTBTIME", re.I), "TIME_CLINICAL", "keep"),
    # NC_NDREATIM — not-done reason time (clinical)
    (re.compile(r"NDREATIM", re.I), "TIME_CLINICAL", "keep"),
    # DST/CX_MBRECTIM — microbe receipt time (clinical time-of-day)
    (re.compile(r"MBRECTIM", re.I), "TIME_CLINICAL", "keep"),

    # ── Marital status → generalize (Married / Single / Widowed / Divorced / Unspecified) ──
    (re.compile(r"(?:MARISTAT|MARIT|MARITAL)", re.I), "MARITAL_STATUS", "generalize"),
    # CC_EVRMARRIED, IS_PTBmarried — binary clinical indicators (Yes/No), keep as-is
    (re.compile(r"(?:EVRMARRIED)", re.I), "MARITAL_INDICATOR", "keep"),

    # ── Religion → drop (sensitive attribute) ──
    (re.compile(r"RELIG", re.I), "RELIGION", "drop"),

    # ── Caste / tribe / community → drop (extremely sensitive) ──
    (re.compile(r"(?:CASTE|TRIBE|COMMUNITY)", re.I), "CASTE", "drop"),

    # ── Language / mother tongue → drop (indirect identifier) ──
    (re.compile(r"(?:^IC_LANGUAGE$|LANGUAGESP$|MOTHER_?TONGUE)", re.I), "LANGUAGE", "drop"),
    # Catch broader language patterns: IC_LANGUAGE, etc.
    (re.compile(r"(?:^[A-Z]{1,4}[-_]LANGUAGE$)", re.I), "LANGUAGE", "drop"),

    # ── Education level → generalize (years → bands) ──
    # IC_SCHOOLDU / IC_MASCHOOLDU / HC_SCHOOLDU: years of schooling → None/Primary/Secondary/Higher
    # IC_SCHOOLDK / IC_MASCHOOLDK / HC_SCHOOLDK: "Don't know" / "Refused" → Unknown
    # IC_SCHOOLINF: "Non-formal education?" (Yes/No) → keep as-is (binary flag)
    # EE_SCHOOL: school access (categorical indicator) → generalize
    (re.compile(r"(?:SCHOOLINF)$", re.I), "EDUCATION_FLAG", "keep"),
    (re.compile(r"(?:SCHOOL|EDUC|LITERACY)", re.I), "EDUCATION", "generalize"),

    # ── Job / occupation → generalize ──
    # IC_JOB: coded category ("Employed", "Unemployed", etc.) → broad band
    # IC_JOBSP: specific title ("AGRICULTURAL LABOURER") → broad band
    (re.compile(r"(?:IC_JOB$|IC_JOBSP$)", re.I), "OCCUPATION", "generalize"),
    (re.compile(r"(?:OCCUP|EMPLOY|PROFESSION|DESIGNATION)", re.I), "OCCUPATION", "generalize"),

    # ── Income → generalize ──
    (re.compile(r"(?:IC_HHINCOME)", re.I), "INCOME", "generalize"),
    (re.compile(r"(?:INCOME|SALARY|EARNING)", re.I), "INCOME", "generalize"),
    # EE_WAGE: coded values (1-6 = wage band indicator), generalize as income
    (re.compile(r"^EE_WAGE$", re.I), "INCOME", "generalize"),

    # ── Hours of labour → drop ──
    (re.compile(r"(?:IC_HOMEHOUR|IC_HOMETIME|IC_HOMETIME_MONTHS)", re.I), "LABOUR_HOURS", "drop"),
    (re.compile(r"(?:LABOUR_?HOUR|LABOR_?HOUR|HRS_?WORK)", re.I), "LABOUR_HOURS", "drop"),

    # ── Hospital / facility type / clinic name → generalize ──
    # These contain specific facility names ("Government Chest Clinic", "IGMCRI",
    # "JIPMER", "PHC Lawspet") that can identify the treatment location.
    (re.compile(r"(?:IC_CLINIC$|IC_CLINICSP$|IC_HIVLOC$|IC_HIVLOCSP$)", re.I), "FACILITY_TYPE", "generalize"),
    (re.compile(r"(?:RE_CLINIC$|RE_CLINICNAME$|RE_CLINICOTH$|RE_DOTSCLINIC$)", re.I), "FACILITY_TYPE", "generalize"),
    (re.compile(r"(?:TC_CENTER$|TC_CENTERSP$)", re.I), "FACILITY_TYPE", "generalize"),
    (re.compile(r"(?:CC_HIVLOC$|CC_HIVLOCSP$|HC_HIVLOC$|HC_HIVLOCSP$)", re.I), "FACILITY_TYPE", "generalize"),
    (re.compile(r"(?:HOSP_?TYPE|HOSPITAL_?TYPE|FACIL_?TYPE|SITE_?TYPE|CENTER_?TYPE|CLINIC_?TYPE)", re.I), "FACILITY_TYPE", "generalize"),
    # Standalone hospital-type indicator columns from Indo-VAP (Govthosp, Munhosp, CareOther)
    # These are binary 0/1 flags per hospital type — column name itself reveals facility type
    (re.compile(r"^(?:Govthosp|Munhosp|MedColl|Medshop|Nonallo|CareOther)$", re.I), "FACILITY_TYPE", "generalize"),

    # ── Municipality / location → pseudonymize ──
    (re.compile(r"^IS_MUNIC$", re.I), "LOCATION", "pseudo"),
    (re.compile(r"(?:VILLAGE|CITY|TOWN|DISTRICT|TALUK|BLOCK|WARD|LOCALITY|PANCHAYAT|MANDAL|TEHSIL|STATE|PROVINCE|REGION|AREA|ZONE)", re.I), "LOCATION", "pseudo"),
    (re.compile(r"(?:ADDR|ADDRESS|RESIDENCE)", re.I), "LOCATION", "pseudo"),

    # ── Contact-count fields → suppress extreme values ──
    (re.compile(r"^IS_CONTACTS$", re.I), "CONTACT_COUNT", "suppress_small_cell"),
    (re.compile(r"(?:contacts?_?(?:total|count|6yrs)?$)", re.I), "CONTACT_COUNT", "suppress_small_cell"),

    # ── Lab specimen count indicators → keep (small integers, not actual IDs) ──
    (re.compile(r"^(?:CX_LABID|ZN_MBLABID\d*|CM_MBLABID\d*|DST_XLABID\d*)$", re.I), "LAB_COUNT_INDICATOR", "keep"),

    # ── Lab reference / specimen IDs → pseudonymize (actual accession numbers) ──
    (re.compile(r"(?:LABID|REFID|MBREFID|CX_LABID|XLABID|MBLABID)", re.I), "LAB_ID", "pseudo"),
    (re.compile(r"(?:specimen|sample|accession)[-_]?(?:id|num|no|number)", re.I), "LAB_ID", "pseudo"),

    # ── Phone → pseudonymize (except coded indicators) ──
    (re.compile(r"(?:mobile|phone)[-_]?(?:no|num|number)?$", re.I), "PHONE", "pseudo"),
    (re.compile(r"contact[-_](?:no|num|number)", re.I), "PHONE", "pseudo"),

    # ── Visit labels → keep (categorical, clinical value) ──
    (re.compile(r"[-_]VISIT", re.I), "VISIT_LABEL", "keep"),
    (re.compile(r"^VISIT$", re.I), "VISIT_LABEL", "keep"),

    # ── Sex → keep (essential clinical variable) ──
    (re.compile(r"(?:^IS_SEX$|^HHC_SEX$|^HC_SEX$|^IC_SEX$|_SEX$)", re.I), "SEX", "keep"),
    # SexContact — sexual contact (clinical risk factor)
    (re.compile(r"^SexContact$", re.I), "SEX", "keep"),

    # ── Ration card category (categorical, not the actual number) → keep ──
    (re.compile(r"^IC_RATION$", re.I), "RATION_CATEGORY", "keep"),

    # ── TB treatment site type (categorical, not identifying) → keep ──
    (re.compile(r"^TC_ETBSITE$", re.I), "TB_SITE_TYPE", "keep"),

    # ── TB card location → keep (clinical: where TB card is kept) ──
    # TC_CARDLOC: "DOTS Provider", "Block PHC", "Anganwadi" (categorical)
    (re.compile(r"^TC_CARDLOC$", re.I), "TB_CARD_LOCATION", "keep"),

    # ── Treatment compliance dosing grids → keep (clinical outcome data) ──
    (re.compile(r"^TC_[CI]DOSES\d*$", re.I), "DOSE_GRID", "keep"),
    (re.compile(r"(?:DOSES|DOSAGE|COMPLIANCE)[-_]?\d*$", re.I), "DOSE_GRID", "keep"),

    # ── PHC indicator (binary 0/1, not the ID) → keep ──
    (re.compile(r"^PHC$", re.I), "PHC_INDICATOR", "keep"),

    # ── Weight estimate fields (clinical, not PHI) → keep ──
    # FUA_WEIGHT_ESTIMATE, FUB_WEIGHT_ESTIMATE, HC_WEIGHTESTIMATE
    (re.compile(r"WEIGHT_?ESTIMATE", re.I), "CLINICAL_INDICATOR", "keep"),

    # ── Image_Seq (scanning artefact, not PHI) → keep ──
    (re.compile(r"^Image_Seq$", re.I), "SCAN_ARTEFACT", "keep"),

    # ── Storage fields (specimen storage info, clinical) → keep ──
    # HHC_STORAGE1, HHC_STORAGE2, IS_STORAGE1, IS_STORAGE2
    (re.compile(r"STORAGE\d*$", re.I), "CLINICAL_INDICATOR", "keep"),

    # ── Tobacco / beedi usage fields (clinical lifestyle data, not PHI) → keep ──
    (re.compile(r"BIDI", re.I), "CLINICAL_INDICATOR", "keep"),
    (re.compile(r"PRIORBID", re.I), "CLINICAL_INDICATOR", "keep"),

    # ── Steroid usage fields (clinical medication, not PHI) → keep ──
    (re.compile(r"STEROID", re.I), "CLINICAL_INDICATOR", "keep"),

    # ── Antacid usage (clinical medication, not PHI) → keep ──
    (re.compile(r"ANTACID", re.I), "CLINICAL_INDICATOR", "keep"),

    # ── COE protocol/sponsor (co-enrollment metadata) → pseudo ──
    # COE_PROTOCOL, COE_SPONSOR — study protocol/sponsor names
    (re.compile(r"COE_(?:PROTOCOL|SPONSOR)\d*$", re.I), "STUDY_ID", "pseudo"),

    # ── Kidney fail, COPD, Asthma, Cancer etc. — clinical diagnoses → keep ──
    (re.compile(r"^(?:Kidneyfail|COPD|Asthma|Cancer|Cough|Diet)$", re.I), "CLINICAL_INDICATOR", "keep"),

    # ── Fridge (environmental evaluation) → keep ──
    (re.compile(r"^EE_FRIDGE$", re.I), "CLINICAL_INDICATOR", "keep"),

    # ═══════════════════════════════════════════════════════════════════════
    # COMPREHENSIVE CATCH-ALL RULES (2026-03-31)
    # These ensure EVERY possible PHI-suspect field is handled, even if
    # not explicitly named above.  Ordered by PHI type.
    # ═══════════════════════════════════════════════════════════════════════

    # ── Children's birth years (CC_CHILDY1-8) → jitter (indirect DOB) ──
    # These contain years like "1997", "1990" — birth years of children.
    # Even year-only values are indirect identifiers when combined with
    # other demographics.  Jitter shifts them ±15 days as integer years.
    (re.compile(r"(?:CHILDY|CHILD_?YEAR|CHILD_?BIRTH)", re.I), "DOB_CHILD", "jitter"),

    # ── TB diagnosis location → pseudonymize (identifying facility/place) ──
    (re.compile(r"(?:TBDIAGLOC|TB_?DIAG_?LOC)", re.I), "FACILITY_TYPE", "pseudo"),

    # ── DOTS location / other treatment location → pseudonymize ──
    (re.compile(r"(?:OTDOTSLOC|DOTSLOC)", re.I), "FACILITY_TYPE", "pseudo"),
    (re.compile(r"^TC_OTDOTSLOC$", re.I), "FACILITY_TYPE", "pseudo"),

    # ── EE_LOC — geographic location type ("Town", "Rural") → pseudo ──
    (re.compile(r"^EE_LOC$", re.I), "LOCATION", "pseudo"),

    # ── Free-text "specify" / "other" fields that may contain names or ──
    # identifying details (facility names, reasons with patient info, etc.)
    # These are open-ended text fields where respondents write in answers.
    # FA_FUCOMPADCSP: "NOT ABLE TO LOCATE THE PATIENT", "Death"
    # FA_WITHDRAWEXPLAIN: "GOT PREGNANT DUE TO THAT WITHD"
    # CC_NOPREGTESTSP: "FAMILY PLANNING CLINIC"
    # CC_CNCTNDSP: "UNABLE TO LOCATE", "REFUSED"
    # Any field ending in SP (specify) could contain identifying free text.
    # The regex sweep will catch most, but explicit rules ensure nothing leaks.
    (re.compile(r"(?:WITHDRAWEXPLAIN|WITHDRAW_?EXPLAIN)", re.I), "FREE_TEXT_PHI", "pseudo"),
    (re.compile(r"^FA_FUCOMPADCSP$", re.I), "FREE_TEXT_PHI", "pseudo"),
    (re.compile(r"^CC_NOPREGTESTSP$", re.I), "FREE_TEXT_PHI", "pseudo"),
    (re.compile(r"^CC_CNCTNDSP$", re.I), "FREE_TEXT_PHI", "pseudo"),

    # ── Comments / free-text notes (may contain names, locations) → pseudo ──
    (re.compile(r"(?:^ST_COMMENT$|^sc_COMMENT$)", re.I), "FREE_TEXT_PHI", "pseudo"),
    (re.compile(r"(?:COMMENT|REMARK|NOTE)$", re.I), "FREE_TEXT_PHI", "pseudo"),

    # ── TST PPD source / skin-test placement → keep (clinical, not identifying) ──
    (re.compile(r"^TST_PPDSOURCE$", re.I), "CLINICAL_INDICATOR", "keep"),
    (re.compile(r"^TST_SPLACE\d+$", re.I), "CLINICAL_INDICATOR", "keep"),
    (re.compile(r"^TST_(?:BLIST|COUGH|INDUR|STREN|STRENOTH|SUBST|ND|PPDOTHER|TU)\d*$", re.I), "CLINICAL_INDICATOR", "keep"),
    (re.compile(r"^TST_TUOTHER$", re.I), "CLINICAL_INDICATOR", "keep"),

    # ── EE_SCLDK (education "don't know" / "refused") → generalize ──
    (re.compile(r"^EE_SCLDK$", re.I), "EDUCATION", "generalize"),

    # ── Constr_3 (treatment compliance construction field) → keep ──
    (re.compile(r"^Constr_\d+$", re.I), "CLINICAL_INDICATOR", "keep"),

    # ── RE_ (recurrence) fields — clinical indicators → keep ──
    (re.compile(r"^RE_(?:CXR|HHTB|SPUTUM|TBDIAG|TBMED|TBSYMP|SEEKCARE|SEEKCARENA|DOTSNA|DOTSOTH)$", re.I), "CLINICAL_INDICATOR", "keep"),

    # ── Broad catch-alls: any remaining fields by prefix → keep (clinical) ──
    # These are large blocks of pure clinical measurement / lab / medication fields
    # that have no PHI value whatsoever.  By marking them "keep" explicitly,
    # we prevent false-positive matching by broader patterns (like LOCATION
    # matching "CCBLOCK" via BLOCK keyword).

    # CBC (Complete Blood Count) lab values
    (re.compile(r"^CBC_", re.I), "CLINICAL_LAB", "keep"),
    # CXR (Chest X-Ray) findings
    (re.compile(r"^CXR_", re.I), "CLINICAL_IMAGING", "keep"),
    (re.compile(r"^cxr_", re.I), "CLINICAL_IMAGING", "keep"),
    # CX_ (Culture) results (excluding already-handled date/ID/tech fields)
    (re.compile(r"^CX_(?:DST|GROWTH|ISOLATE|LALIQUOT|LIQTTD|LRECON|MB(?:ND|SPMETH|SPSETT)|MEDIA|MTB|ND|PROCVOL|REASON|RECREFR|SOL|COLLVOL)", re.I), "CLINICAL_LAB", "keep"),
    # DST (Drug Susceptibility Testing) results
    (re.compile(r"^DST_(?:DST|ALI|ISOLATE|MB(?:ND|SPMETH|SPSETT)|XVISIT)", re.I), "CLINICAL_LAB", "keep"),
    # ZN (Ziehl-Neelsen stain) results
    (re.compile(r"^ZN_(?:AFB|LIQ(?:CONTM|MTBNEG|MTBPOS|ND|NMTBPOS|TTDD)|MB(?:ND|SPMETH)|SOL(?:CONTM|MTBNEG|MTBPOS|ND|NMTBPOS|QNCAT|QNND|QUAN)|SPMETH)", re.I), "CLINICAL_LAB", "keep"),
    # CM_ (Smear) clinical results
    (re.compile(r"^CM_(?:AFB|FEVER|MBND|SVOLM)", re.I), "CLINICAL_LAB", "keep"),
    # CC_ (Case-Control) clinical measurements & questionnaire items
    (re.compile(r"^CC_(?:ALC|ARM|ARRACK|CGR|CHDRN|CIG|CNCT|CURV|DEP|DIET|DM|DRNK|DRRH|FRST|HEIGHT|HELM|HIV|HNDWSH|HOO|KNEE|LMBS|LST|LUMPS|MED|MENSES|MNET|NAUS|NOPREG|NOPRGTEST|OBS|PREG|RBS|RSH|SHOES|SMK|SWL|THRST|TOILET|TRV|URINE|VIST|WEIGHT|WHZNG|WORMS|WSH|WTR|ABDISC)", re.I), "CLINICAL_INDICATOR", "keep"),
    # EE_ (Environmental Evaluation) housing/asset fields
    (re.compile(r"^EE_(?:ACRES|AGLAND|AIRFLOW|BATH|BEDRM|BEDS|BICYCLE|BOAT|BULL|BWTV|CAR|CENTS|CHAIR|CK|CLOCK|COLOR|COOKER|COT|DIN|DOORS|DPW|EFAN|EX(?:DOOR|WALL|WND)|FLOOR|FUEL|KIT|LEFT|LIGHT|LIV|LRG|MATTRESS|MDW|MOPED|MOTOR|MULTI|NEW|NUM|OPEN|OTHER(?:LAND|UNITS)|OTH?RM|OWN|PUMP|RADIO|RES|ROOF|ROOMS|RUP|SCL|SCOOTER|SEW|SMK|SML|TABLE|THRESH|TOIL|TOT|TRACTOR|TYP|WATER|WIND|WND)", re.I), "CLINICAL_INDICATOR", "keep"),
    # MED / MEDF (Medication) fields — drug names, dosing, compliance
    (re.compile(r"^MEDF?_(?:ART(?:MED|ONGO|STUNK|CURR|ND)|BDIOLAT|DIA(?:CHG|ND|OTHSP|CURR)|DXYCYCL|FLRQNLN|H2RANT|INH(?:CURR|ENUNK|ONGO|STUNK)|INSULIN|METFORM|OCM(?:CHG|ND|CURR)|PPUMP|PROPH(?:ENUNK|ONGO|OTSP|STUNK)|RIF(?:CURR|ENUNK|ONGO|STUNK)|RPT(?:CURR|ENUNK|ONGO|STUNK)|STATIN|SULFON|TBPRO(?:ND|TOCHG|CURR)|THIOGLIT|VITD|WARFN)", re.I), "CLINICAL_MEDICATION", "keep"),
    # AE (Adverse Event) clinical fields
    (re.compile(r"^AE_(?:EVENT|RELATION|SEVERITY|SEVERITYO|STATUS|SUMMARY|TMAWARE)", re.I), "CLINICAL_INDICATOR", "keep"),
    # EC (Eligibility Confirmation) fields
    (re.compile(r"^EC_(?:AINCLR|ELIG|ELIGCONF)", re.I), "CLINICAL_INDICATOR", "keep"),
    # COE (Co-Enrollment) approval/enrollment fields
    (re.compile(r"^COE_(?:APPROVE|COENROLL|PROTCOL)", re.I), "CLINICAL_INDICATOR", "keep"),
    # FA/FB (Follow-up) clinical fields
    (re.compile(r"^FA_(?:FUCOMPA(?:DC)?|TBALT|TBALTDIAGSP)$", re.I), "CLINICAL_INDICATOR", "keep"),
    (re.compile(r"^FB_(?:ENRCOHA(?:SP|SPO)?|FUCOMPB)$", re.I), "CLINICAL_INDICATOR", "keep"),
    # NC (Non-Consent) clinical fields
    (re.compile(r"^NC_(?:COLLND|NDREA|REASON)(?:SP)?", re.I), "CLINICAL_INDICATOR", "keep"),
    # SC (Specimen Collection) processing fields (non-identifying)
    (re.compile(r"^SC_(?:BLD(?:DRW)|CBC|GENO(?:REC(?:GOOD)?|STOR|TYP)|HHCVST|HLMNTH|ICVST|NODRW|PAX(?:CP|GENE|REC(?:GOOD)?|STOR)|PBMC(?:REC(?:GOOD)?|STOR|TOT|VIAB|VOL)|PLASMA(?:REC(?:GOOD)?|STOR)|PROCSIG|PTCPT|QTF(?:REC(?:GOOD)?|STOR)|RECGOOD|SALIVA|SLV(?:REC(?:GOOD)?|STOR)|STORALIQ|Sputum|URINE|URN(?:REC(?:GOOD)?|STOR))", re.I), "CLINICAL_SPECIMEN", "keep"),
    # ST (Specimen Tracking) processing fields
    (re.compile(r"^ST_(?:COMMENT|LALIQUOT|LINPRESV|LOUTPRESV|LRECON|LRECVIAL|PBMC|QUANT|REPOSCOND|shipvial)", re.I), "CLINICAL_SPECIMEN", "keep"),
    # TBE (TB Evaluation) fields
    (re.compile(r"^TBE_(?:ND|OTHLIV|OTHWHN|SPDAYS|TBTREAT)", re.I), "CLINICAL_INDICATOR", "keep"),
    # TC (Treatment Compliance) fields (non-date/non-ID)
    (re.compile(r"^TC_(?:CARD|CHANGE(?:SP)?|CMONTH|DOSEFREQ|DOSNUM|EXTROT|EXTRPULM|MONTH|NOCARD|NOCARDSP|PHASE|WEIGHT|chestxna)", re.I), "CLINICAL_INDICATOR", "keep"),
    # Tobacco/lifestyle indicators
    (re.compile(r"^(?:CGRYN|CHEWING|CIGYN|SMOYN|SNUFF|OSMOYN)$", re.I), "CLINICAL_INDICATOR", "keep"),
    (re.compile(r"^(?:Cigarettes|Clothes|Mosquito|Oinject|Oralmed|Other|Private|Removstom|Shortbreath|Silicosis|Touch|Unknown|Utensils)$", re.I), "CLINICAL_INDICATOR", "keep"),
    # TBKNOW (TB knowledge) fields
    (re.compile(r"^TBKNOW", re.I), "CLINICAL_INDICATOR", "keep"),
    # EXTR (Extrapulmonary TB sites) fields
    (re.compile(r"^EXTR", re.I), "CLINICAL_INDICATOR", "keep"),
    # F1 (Paste Errors remnant) → keep
    (re.compile(r"^F1$", re.I), "CLINICAL_INDICATOR", "keep"),
    # Scan/processing artefact
    (re.compile(r"^Remote_Cmp$", re.I), "SCAN_ARTEFACT", "keep"),

    # ── SC_ signature fields (specimen collection processing sigs) → drop ──
    # SC_PAXPROCSIG, SC_PBMCPROCSIG, SC_PLASMAPROCSIG, SC_PROCSIG,
    # SC_QTFGITPROCSIG, SC_SLVPROCSIG, SC_URNPROCSIG
    (re.compile(r"^SC_.*PROCSIG$", re.I), "SIGNATURE", "drop"),
]


# ============================================================================
# INDIA (IN) — jurisdiction-specific patterns
# ============================================================================

_IN_BLOCKING: PatternList = [
    ("AADHAAR", re.compile(r"\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("EPIC_VOTER_ID", re.compile(r"\b[A-Z]{3}\d{7}\b")),
    ("INDIAN_DL", re.compile(r"\b[A-Z]{2}\d{2}\s?\d{4}\d{7}\b")),
    ("INDIAN_PASSPORT", re.compile(r"\b[A-Z]\d{7}\b")),
    ("INDIAN_PHONE", re.compile(r"\b(?:\+91[\s-]?)?[6-9]\d{9}\b")),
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
    # ── False-positive guards (must appear BEFORE broad patterns) ──
    # TC_CARDLOC — where TB card is kept ("DOTS Provider", "Block PHC") — keep
    (re.compile(r"^TC_CARDLOC$", re.I), "TB_CARD_LOCATION", "keep"),
    # MEDF_CCBLOCK / MED_CCBLOCK — clinical "CC block" (medication block), not geographic
    (re.compile(r"^(?:MEDF?_)?CCBLOCK$", re.I), "CLINICAL_INDICATOR", "keep"),

    # SexContact — binary clinical risk factor (0/1), not a household contact count
    (re.compile(r"^SexContact$", re.I), "CLINICAL_INDICATOR", "keep"),

    # Contact count must come before phone rule to avoid false-positive
    (re.compile(r"^IS_CONTACTS$", re.I), "CONTACT_COUNT", "suppress_small_cell"),
    (re.compile(r"^IS_CONTACTS_(?:TOTAL|6YRS)$", re.I), "CONTACT_COUNT", "suppress_small_cell"),

    (re.compile(r"(?:aadhaar|aadhar|uid_no)", re.I), "AADHAAR", "pseudo"),
    (re.compile(r"(?:^|[-_])pan(?:[-_]?(?:no|num|number|card))?(?:$|[-_])", re.I), "PAN", "pseudo"),
    (re.compile(r"(?:voter|epic|election)[-_]?(?:id|no|num|card)?", re.I), "EPIC_VOTER_ID", "pseudo"),
    (re.compile(r"(?:driv|licen|(?:^|[-_])dl(?:$|[-_]))[-_]?(?:no|num|number)?", re.I), "INDIAN_DL", "pseudo"),
    (re.compile(r"(?:passport)[-_]?(?:no|num|number)?", re.I), "INDIAN_PASSPORT", "pseudo"),
    (re.compile(r"(?:mobile|phone)[-_]?(?:no|num|number)?", re.I), "PHONE", "pseudo"),
    (re.compile(r"contact[-_](?:no|num|number)", re.I), "PHONE", "pseudo"),
    (re.compile(r"(?:pin_?code|postal|zip)", re.I), "INDIAN_PIN", "pseudo"),
    (re.compile(r"(?:father|mother|spouse|guardian)[-_]?name", re.I), "RELATIVE_NAME", "drop"),
    (re.compile(r"(?:ration[-_]?card)[-_]?(?:no|num|number)?", re.I), "RATION_CARD", "pseudo"),
]


# ============================================================================
# UNITED STATES (US) — jurisdiction-specific patterns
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
# Generalization mappings — used by sanitizer for "generalize" action
# ============================================================================

MARITAL_GENERALIZATION: dict[str, str] = {
    # Exact values from Indo-VAP dataset (compound labels)
    "married/living together": "Married",
    "never married": "Single",
    "widowed": "Other",
    "separated/divorced": "Other",
    "not applicable (child)": "Other",
    # Standard single-word labels (for other datasets / tests)
    "married": "Married",
    "single": "Single",
    "unmarried": "Single",
    "divorced": "Other",
    "separated": "Other",
    "widow": "Other",
    "widower": "Other",
    "living together": "Married",
    "cohabiting": "Married",
}
"""Marital status → 3 broad categories: Married, Single, Other."""

EDUCATION_GENERALIZATION: dict[str, str] = {
    # Numeric years of schooling → broad bands
    "0": "None",
    "1": "Primary", "2": "Primary", "3": "Primary", "4": "Primary", "5": "Primary",
    "6": "Secondary", "7": "Secondary", "8": "Secondary", "9": "Secondary", "10": "Secondary",
    "11": "Higher", "12": "Higher",
    # Text labels
    "none": "None",
    "no formal education": "None",
    "illiterate": "None",
    "primary": "Primary",
    "elementary": "Primary",
    "middle": "Secondary",
    "secondary": "Secondary",
    "high school": "Secondary",
    "higher secondary": "Higher",
    "college": "Higher",
    "university": "Higher",
    "graduate": "Higher",
    "post graduate": "Higher",
    "postgraduate": "Higher",
    "professional": "Higher",
    "don't know": "Unknown",
    "refused to answer": "Unknown",
    "unknown": "Unknown",
}
"""Education level → 4 broad bands: None, Primary, Secondary, Higher, Unknown."""

OCCUPATION_GENERALIZATION: dict[str, str] = {
    "employed": "Employed",
    "unemployed": "Unemployed",
    "self-employed": "Self-employed",
    "self employed": "Self-employed",
    "retired": "Not-working",
    "student": "Not-working",
    "homemaker": "Not-working",
    "housewife": "Not-working",
    "housework": "Not-working",
    "dependent": "Not-working",
    "disabled": "Not-working",
    "not working": "Not-working",
}
"""Occupation → 4 broad categories: Employed, Self-employed, Unemployed, Not-working.
Specific job titles (IC_JOBSP) are mapped to the category of the parent IC_JOB value
or dropped if they contain identifying detail."""

INCOME_GENERALIZATION: dict[str, str] = {
    # Numeric codes (common CRF coding schemes for income bands)
    "1": "Low",
    "2": "Low-Medium",
    "3": "Medium",
    "4": "Medium-High",
    "5": "High",
    # Indo-VAP dataset exact text labels (rupee-based bands)
    "< 3000 rupees": "Low",
    "3000-5000 rupees": "Low-Medium",
    "5001-10000 rupees": "Medium",
    "> 10000 rupees": "High",
    # Substring / keyword matching (used by sanitizer fallback)
    "below poverty line": "Low",
    "bpl": "Low",
    "low": "Low",
    "lower": "Low",
    "low-medium": "Low-Medium",
    "lower middle": "Low-Medium",
    "medium": "Medium",
    "middle": "Medium",
    "upper middle": "Medium-High",
    "medium-high": "Medium-High",
    "high": "High",
    "upper": "High",
    "above poverty line": "Medium",
    "apl": "Medium",
    "no income": "Low",
    "nil": "Low",
    "none": "Low",
    "don't know": "Unknown",
    "refused": "Unknown",
    "refused to answer": "Unknown",
    "unknown": "Unknown",
    "not applicable": "Unknown",
    # Rupee keyword fallback (catches any "X rupees" variant)
    "rupees": "Medium",
    "rupee": "Medium",
}
"""Income / wages → 5 broad bands: Low, Low-Medium, Medium, Medium-High, High, Unknown.
Exact rupee-based band labels from Indo-VAP are matched first. Numeric CRF codes
(1–5) are mapped to their corresponding band. Substring matching catches variants."""

FACILITY_GENERALIZATION: dict[str, str] = {
    # Indo-VAP dataset exact coded values
    "govthosp": "Government",
    "phc": "Government",
    "medcoll": "Government",
    "munhosp": "Government",
    "private": "Private",
    "medshop": "Private",
    "nonallo": "Other",
    "careother": "Other",
    # Standard text labels (for other datasets / tests)
    "government": "Government",
    "govt": "Government",
    "public": "Government",
    "chc": "Government",
    "district hospital": "Government",
    "sub centre": "Government",
    "block phc": "Government",
    "ngo": "Other",
    "other": "Other",
}
"""Facility/hospital type → 3 broad categories: Government, Private, Other.
Includes Indo-VAP coded values (Govthosp, MedColl, PHC, Medshop, Nonallo,
CareOther, Munhosp) plus standard text labels. Specific facility names
(IC_CLINICSP, TC_CENTERSP) are generalized to remove identifying location."""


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
    return [*jurisdiction_specific, *common]


def _merge_fields(jurisdiction_specific: FieldRuleList, common: FieldRuleList) -> FieldRuleList:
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
