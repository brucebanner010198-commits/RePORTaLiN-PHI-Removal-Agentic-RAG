"""Canonical jurisdiction-aware PHI pattern registry for RePORTaLiN.

This module is the **single source of truth** for all PHI/PII detection
rules used by both the offline sanitizer and the query-time gate.

Variable classification (per user requirements, 2026-04-01):

    ┌─────────────────────────────────┬──────────┬────────────────────────────┐
    │ Variable type                   │ PHI?     │ Action                     │
    ├─────────────────────────────────┼──────────┼────────────────────────────┤
    │ Birthdate / DOB                 │ Direct   │ **drop** (column removed)  │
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
    │ Education level                 │ Sensitive│ **drop** (column removed)  │
    │ Job / occupation                │ Sensitive│ **drop** (column removed)  │
    │ Income / wages                  │ Sensitive│ **drop** (column removed)  │
    │ Hours of labour                 │ Sensitive│ **drop** (column removed)  │
    │ Hospital type (categorical)     │ Indirect │ generalize                 │
    │ System timestamps               │ System   │ **drop** (column removed)  │
    │ Death date                      │ Direct   │ **drop** (column removed)  │
    │ Place of death                  │ Indirect │ **drop** (column removed)  │
    │ Age                             │ Indirect │ cap at 89 → "90+"         │
    │ National IDs (Aadhaar/PAN/etc.) │ Direct   │ **drop** (column removed)  │
    │ Phone / email / IP              │ Direct   │ **drop** (column removed)  │
    │ Duplicate/redundant IDs         │ Direct   │ **drop** (column removed)  │
    └─────────────────────────────────┴──────────┴────────────────────────────┘

Actions:
    "drop"              Remove column entirely from output.
    "pseudo"            Deterministic pseudonym: [LABEL-A1B2C3D4].
    "tokenize"          Sequential token: SUBJ-0001, SUBJ-0002, …
    "tokenize_family"   Sequential token: FAM-0001, FAM-0002, …
    "jitter"            ± DATE_JITTER_DAYS per subject (deterministic).
    "cap"               Cap numeric age > AGE_CAP_THRESHOLD → AGE_CAP_LABEL.
    "generalize"        Map to broad category (sanitizer implements mapping).
    "suppress_small_cell"  Cap extreme counts that risk re-identification.
    "keep"              Pass through unchanged (clinical indicators).

Supported jurisdictions: IN, US.
Unsupported jurisdictions fail fast with PHIRulesError.
"""

from __future__ import annotations

import re

from scripts.extraction.io.clinical_dates import DMY_VARIABLES as DMY_VARIABLES

__all__ = [
    "AGE_CAP_LABEL",
    "AGE_CAP_THRESHOLD",
    "CLINICAL_PHRASES",
    "CLINICAL_SINGLE_WORDS",
    "COMMON_FIRST_NAMES",
    "COMMON_FIRST_NAMES_ENGLISH",
    "COMMON_FIRST_NAMES_INDIAN",
    "DATE_JITTER_DAYS",
    "DMY_VARIABLES",
    "FACILITY_GENERALIZATION",
    "MARITAL_GENERALIZATION",
    "SUPPORTED_JURISDICTIONS",
    "FieldAction",
    "PHIRulesError",
    "get_all_patterns",
    "get_blocking_patterns",
    "get_drop_columns",
    "get_field_rules",
    "get_file_exclusions",
    "get_warn_patterns",
    "is_clinical_free_text",
    "is_clinical_phrase",
    "looks_like_real_name",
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
    re.compile(r"~\$", re.I),  # Excel lock files
    re.compile(r"\.DS_Store$", re.I),  # macOS junk
    re.compile(r"Thumbs\.db$", re.I),  # Windows junk
    re.compile(r"^\."),  # hidden files
    re.compile(r"__MACOSX", re.I),  # macOS archive junk
    re.compile(r"\.bak$", re.I),  # backup files
    re.compile(r"\.tmp$", re.I),  # temp files
    re.compile(r"staff|personnel|employee", re.I),  # staff data files
    re.compile(r"contact.*list|phone.*list", re.I),  # contact lists
    re.compile(r"password|credential", re.I),  # credential files
    re.compile(r"consent.*form.*signed", re.I),  # signed consent images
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
    re.compile(r"^Batch", re.I),  # BatchCust1-5, BatchDir, BatchNo, BatchPgCnt, etc.
    re.compile(r"^Verify_Wks$", re.I),
    re.compile(r"^Suspense_File$", re.I),
    re.compile(r"^Remote_(?:Cmp|Fax|Phn|User)$", re.I),  # scanning system remote fields
    re.compile(r"^Route_To$", re.I),  # scanning workflow routing
    re.compile(r"^OrigPgSeq$", re.I),  # original page sequence (scan artefact)
    re.compile(r"^Orig_File$", re.I),  # original file path (may leak source info)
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
    # ── Promoted from warn-only (2026-04-03): HIPAA identifiers must block ──
    ("NUMERIC_ID", re.compile(r"\b\d{8,10}\b")),  # HIPAA #7/#8/#10: SSN, MRN, account numbers
    ("DATE_MDY", re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")),  # HIPAA #3: dates
    ("PERSON_NAME", re.compile(r"\b[A-Z][a-z]{2,15}\s+[A-Z][a-z]{2,15}\b")),  # HIPAA #1: names
]

_COMMON_WARN: PatternList = [
    # All former warn patterns promoted to blocking (2026-04-03).
    # Kept empty for future low-confidence heuristics that are genuinely non-PHI.
]


# ============================================================================
# COMMON field rules — applied to every jurisdiction
# ============================================================================
# Priority: rules are checked top-to-bottom; first match wins.

_COMMON_FIELD_RULES: FieldRuleList = [
    # ── Subject ID → sequential tokenization ──
    (re.compile(r"^SUBJID$", re.I), "SUBJECT_ID", "tokenize"),
    (re.compile(r"^NC_SUBJID$", re.I), "SUBJECT_ID", "tokenize"),
    (
        re.compile(r"(?:patient|subject|participant)[-_]?(?:id|num|no)", re.I),
        "SUBJECT_ID",
        "tokenize",
    ),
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
    (
        re.compile(r"(?:facility|center|site|clinic|hospital)[-_]?(?:id|code|num|no)", re.I),
        "FACILITY_ID",
        "tokenize_family",
    ),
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
    # ── National identifiers → drop (traceable to individual) ──
    (re.compile(r"(?:ssn|social_?security)", re.I), "SSN", "drop"),
    (re.compile(r"(?:mrn|medical_?record)", re.I), "MRN", "drop"),
    # ── Person names → drop (all name fields removed entirely) ──
    (re.compile(r"(?:patient|subject|participant)[-_]?name", re.I), "PERSON_NAME", "drop"),
    (re.compile(r"(?:first|last|middle|given|family|sur)[-_]?name", re.I), "PERSON_NAME", "drop"),
    (re.compile(r"^First_Name$", re.I), "PERSON_NAME", "drop"),
    (
        re.compile(
            r"(?:father|mother|spouse|guardian|next[-_]?of[-_]?kin|caregiver|relative)[-_]?name",
            re.I,
        ),
        "RELATIVE_NAME",
        "drop",
    ),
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
    (
        re.compile(r"^(?:[A-Z]{1,4}[-_])?INIT(?:IAL)?S?(?:[-_]?\d+)?$", re.I),
        "PERSON_INITIALS",
        "drop",
    ),
    (re.compile(r"^TC_INITIAL(?:[-_]?\d+)?$", re.I), "PERSON_INITIALS", "drop"),
    # ── Signatures / Sign ID → drop (staff identifiers) ──
    # AE_SIGN, CC_SIGN, CX_SIGN, FUB_SIGN_2, etc.
    (re.compile(r"[-_]SIGN(?:[-_]?\d+)?$", re.I), "SIGNATURE", "drop"),
    (re.compile(r"^(?:[A-Z]{1,4}[-_])?SIGN(?:[-_]?\d+)?$", re.I), "SIGNATURE", "drop"),
    (re.compile(r"COLLSIGN(?:[-_]?\d+)?$", re.I), "SIGNATURE", "drop"),
    (re.compile(r"(?:COLLSIG|LINSIG|LOUTSIG|REPOSINSIG)(?:[-_]?\d+)?$", re.I), "SIGNATURE", "drop"),
    # ── Staff / personnel identifiers → drop ──
    (re.compile(r"(?:created|modified|updated|entered|verified)[-_]?by", re.I), "STAFF_ID", "drop"),
    (
        re.compile(r"(?:data[-_]?entry|crf)[-_]?(?:clerk|operator|tech|user)", re.I),
        "STAFF_ID",
        "drop",
    ),
    (
        re.compile(r"(?:monitor|auditor|reviewer)[-_]?(?:name|id|initials?)", re.I),
        "STAFF_ID",
        "drop",
    ),
    (
        re.compile(r"(?:site[-_]?)?(?:coordinator|investigator|pi)[-_]?(?:name|id|init)", re.I),
        "STAFF_ID",
        "drop",
    ),
    (
        re.compile(r"(?:interviewer|assessor|examiner)[-_]?(?:name|id|initials?)", re.I),
        "STAFF_ID",
        "drop",
    ),
    (
        re.compile(r"(?:nurse|physician|clinician|doctor)[-_]?(?:name|id|initials?)", re.I),
        "STAFF_ID",
        "drop",
    ),
    (re.compile(r"staff[-_]?(?:name|id|initials?)", re.I), "STAFF_ID", "drop"),
    # ── Lab technician names/IDs → drop ──
    (
        re.compile(r"(?:lab|laboratory)[-_]?(?:tech|technician)[-_]?(?:name|id|initials?)", re.I),
        "LAB_TECH",
        "drop",
    ),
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
    # ── DOB → drop (HIPAA Safe Harbor + DPDPA: all birth dates removed) ──
    (re.compile(r"(?:IS_BIRTHDAT|IC_BIRTHDAT|HHC_BRTHDAT|HC_BRTHDAT)", re.I), "DOB", "drop"),
    (re.compile(r"(?:birth|dob|bday|brthdat)", re.I), "DOB", "drop"),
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
    # ── Death dates → drop (HIPAA Safe Harbor + DPDPA: all death dates removed) ──
    (re.compile(r"(?:DTH|DEATH)[-_]?(?:DAT|DATE)", re.I), "DEATH_DATE", "drop"),
    (re.compile(r"^(?:FA_DTHDAT|FB_DTHDAT|AE_DEATHDAT)$", re.I), "DEATH_DATE", "drop"),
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
    (
        re.compile(
            r"(?:created|modified|updated|entered|verified)[-_]?(?:at|on|date|time|ts|timestamp)",
            re.I,
        ),
        "SYSTEM_TIMESTAMP",
        "drop",
    ),
    (
        re.compile(r"(?:system|server|db|database)[-_]?(?:time|timestamp|date|ts)", re.I),
        "SYSTEM_TIMESTAMP",
        "drop",
    ),
    (
        re.compile(r"(?:upload|import|export)[-_]?(?:time|timestamp|date|ts)", re.I),
        "SYSTEM_TIMESTAMP",
        "drop",
    ),
    (
        re.compile(r"(?:last[-_]?)?(?:login|access|sync)[-_]?(?:time|timestamp|date|ts)", re.I),
        "SYSTEM_TIMESTAMP",
        "drop",
    ),
    # ── Internal CRF workflow tracking → drop ──
    (re.compile(r"(?:audit[-_]?)?trail", re.I), "CRF_TRACKING", "drop"),
    (re.compile(r"^(?:row|record)[-_]?(?:id|num|number)$", re.I), "CRF_TRACKING", "drop"),
    (re.compile(r"(?:session|transaction)[-_]?id", re.I), "CRF_TRACKING", "drop"),
    (re.compile(r"(?:ip[-_]?address|user[-_]?agent|browser)", re.I), "CRF_TRACKING", "drop"),
    (
        re.compile(r"(?:query|discrepancy)[-_]?(?:status|note|comment)", re.I),
        "CRF_TRACKING",
        "drop",
    ),
    (
        re.compile(r"(?:lock|freeze|sign[-_]?off)[-_]?(?:status|date|by)", re.I),
        "CRF_TRACKING",
        "drop",
    ),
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
    (
        re.compile(r"(?:_TIM\d*$|_TIME$|_TMON$|BLDTIM|MBTIM|STTIM|RCTIM|ENTIM)", re.I),
        "TIME_CLINICAL",
        "keep",
    ),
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
    # ── Education level → drop (HIPAA+DPDPA: education records are identifiers) ──
    # IC_SCHOOLDU / IC_MASCHOOLDU / HC_SCHOOLDU: years of schooling → drop
    # IC_SCHOOLDK / IC_MASCHOOLDK / HC_SCHOOLDK: "Don't know" / "Refused" → drop
    # IC_SCHOOLINF: "Non-formal education?" (Yes/No) → drop
    # EE_SCHOOL: school access (categorical indicator) → drop
    (re.compile(r"(?:SCHOOLINF)$", re.I), "EDUCATION", "drop"),
    (re.compile(r"(?:SCHOOL|EDUC|LITERACY)", re.I), "EDUCATION", "drop"),
    # ── Job / occupation → drop (HIPAA+DPDPA: employment records are identifiers) ──
    # IC_JOB: coded category ("Employed", "Unemployed", etc.) → drop
    # IC_JOBSP: specific title ("AGRICULTURAL LABOURER") → drop
    (re.compile(r"(?:IC_JOB$|IC_JOBSP$)", re.I), "OCCUPATION", "drop"),
    (re.compile(r"(?:OCCUP|EMPLOY|PROFESSION|DESIGNATION)", re.I), "OCCUPATION", "drop"),
    # ── Income → drop (HIPAA+DPDPA: income/financial records are identifiers) ──
    (re.compile(r"(?:IC_HHINCOME)", re.I), "INCOME", "drop"),
    (re.compile(r"(?:INCOME|SALARY|EARNING)", re.I), "INCOME", "drop"),
    # EE_WAGE: coded values (1-6 = wage band indicator) → drop
    (re.compile(r"^EE_WAGE$", re.I), "INCOME", "drop"),
    # ── Hours of labour → drop (HIPAA+DPDPA: employment details are identifiers) ──
    (re.compile(r"(?:IC_HOMEHOUR|IC_HOMETIME|IC_HOMETIME_MONTHS)", re.I), "LABOUR_HOURS", "drop"),
    (re.compile(r"(?:LABOUR_?HOUR|LABOR_?HOUR|HRS_?WORK)", re.I), "LABOUR_HOURS", "drop"),
    # ── Facility / clinic NAMES → drop (identifying location) ──
    # These contain specific facility names ("Government Chest Clinic", "IGMCRI",
    # "JIPMER", "PHC Lawspet") that can identify the treatment location.
    # Per ground-truth PHI table: facility NAMES are dropped; facility TYPE is generalized.
    (
        re.compile(r"(?:IC_CLINIC$|IC_CLINICSP$|IC_HIVLOC$|IC_HIVLOCSP$)", re.I),
        "FACILITY_NAME",
        "drop",
    ),
    (
        re.compile(r"(?:RE_CLINIC$|RE_CLINICNAME$|RE_CLINICOTH$|RE_DOTSCLINIC$)", re.I),
        "FACILITY_NAME",
        "drop",
    ),
    (re.compile(r"(?:TC_CENTER$|TC_CENTERSP$)", re.I), "FACILITY_NAME", "drop"),
    (
        re.compile(r"(?:CC_HIVLOC$|CC_HIVLOCSP$|HC_HIVLOC$|HC_HIVLOCSP$)", re.I),
        "FACILITY_NAME",
        "drop",
    ),
    # ── Hospital / facility TYPE (categorical) → generalize ──
    (
        re.compile(
            r"(?:HOSP_?TYPE|HOSPITAL_?TYPE|FACIL_?TYPE|SITE_?TYPE|CENTER_?TYPE|CLINIC_?TYPE)", re.I
        ),
        "FACILITY_TYPE",
        "generalize",
    ),
    # Standalone hospital-type indicator columns from Indo-VAP (Govthosp, Munhosp, CareOther)
    # These are binary 0/1 flags per hospital type — column name itself reveals facility type
    (
        re.compile(r"^(?:Govthosp|Munhosp|MedColl|Medshop|Nonallo|CareOther)$", re.I),
        "FACILITY_TYPE",
        "generalize",
    ),
    # ── Municipality / location → drop (HIPAA+DPDPA: geographic < state is identifying) ──
    (re.compile(r"^IS_MUNIC$", re.I), "LOCATION", "drop"),
    (
        re.compile(
            r"(?:VILLAGE|CITY|TOWN|DISTRICT|TALUK|BLOCK|WARD|LOCALITY|PANCHAYAT|MANDAL|TEHSIL|STATE|PROVINCE|REGION|AREA|ZONE)",
            re.I,
        ),
        "LOCATION",
        "drop",
    ),
    (re.compile(r"(?:ADDR|ADDRESS|RESIDENCE)", re.I), "LOCATION", "drop"),
    # ── Contact-count fields → suppress extreme values ──
    (re.compile(r"^IS_CONTACTS$", re.I), "CONTACT_COUNT", "suppress_small_cell"),
    (
        re.compile(r"(?:contacts?_?(?:total|count|6yrs)?$)", re.I),
        "CONTACT_COUNT",
        "suppress_small_cell",
    ),
    # ── Lab specimen count indicators → keep (small integers, not actual IDs) ──
    (
        re.compile(r"^(?:CX_LABID|ZN_MBLABID\d*|CM_MBLABID\d*|DST_XLABID\d*)$", re.I),
        "LAB_COUNT_INDICATOR",
        "keep",
    ),
    # ── Lab reference / specimen IDs → pseudonymize (actual accession numbers) ──
    (re.compile(r"(?:LABID|REFID|MBREFID|CX_LABID|XLABID|MBLABID)", re.I), "LAB_ID", "pseudo"),
    (
        re.compile(r"(?:specimen|sample|accession)[-_]?(?:id|num|no|number)", re.I),
        "LAB_ID",
        "pseudo",
    ),
    # ── Phone → drop (traceable to individual) ──
    (re.compile(r"(?:mobile|phone)[-_]?(?:no|num|number)?$", re.I), "PHONE", "drop"),
    (re.compile(r"contact[-_](?:no|num|number)", re.I), "PHONE", "drop"),
    # ── Email / IP → drop (traceable to individual) ──
    (re.compile(r"(?:e[-_]?mail|email[-_]?addr)", re.I), "EMAIL", "drop"),
    (re.compile(r"(?:ip[-_]?addr|ip[-_]?address)", re.I), "IP_ADDRESS", "drop"),
    # ═══════════════════════════════════════════════════════════════════════
    # HIPAA SAFE HARBOR + DPDPA GUARD RULES (2026-04-02)
    # Defensive patterns for all 36 HIPAA + DPDPA identifier categories.
    # These ensure any field matching these patterns is dropped even if
    # the Indo-VAP dataset does not currently contain them.
    # ═══════════════════════════════════════════════════════════════════════
    # ── Fax numbers → drop (HIPAA #4) ──
    (re.compile(r"(?:fax)[-_]?(?:no|num|number)?", re.I), "FAX", "drop"),
    # ── Health plan / beneficiary IDs → drop (HIPAA #6) ──
    (
        re.compile(
            r"(?:health[-_]?plan|beneficiary|insurance|policy)[-_]?(?:id|no|num|number)", re.I
        ),
        "HEALTH_PLAN",
        "drop",
    ),
    # ── Account numbers → drop (HIPAA #7) ──
    (
        re.compile(r"(?:account|bank[-_]?acct)[-_]?(?:no|num|number)", re.I),
        "ACCOUNT_NUMBER",
        "drop",
    ),
    # ── Certificate / license numbers → drop (HIPAA #8) ──
    (
        re.compile(r"(?:certificate|license|licence|registration)[-_]?(?:no|num|number)", re.I),
        "LICENSE_NUMBER",
        "drop",
    ),
    # ── Vehicle identifiers / serial numbers → drop (HIPAA #9) ──
    (
        re.compile(r"(?:vehicle|vin|chassis|engine|serial)[-_]?(?:id|no|num|number)", re.I),
        "VEHICLE_ID",
        "drop",
    ),
    # ── Device identifiers → drop (HIPAA #10) ──
    (
        re.compile(r"(?:device|implant|pacemaker)[-_]?(?:id|no|num|serial)", re.I),
        "DEVICE_ID",
        "drop",
    ),
    # ── Web URLs → drop (HIPAA #11) ──
    (re.compile(r"(?:web[-_]?url|website|homepage|uri)", re.I), "URL", "drop"),
    # ── Biometric identifiers → drop (HIPAA #14 + DPDPA) ──
    (
        re.compile(r"(?:biometric|fingerprint|voiceprint|retina|iris[-_]?scan|face[-_]?id)", re.I),
        "BIOMETRIC",
        "drop",
    ),
    # ── Full-face photographs / comparable images → drop (HIPAA #15) ──
    (
        re.compile(r"(?:photo|photograph|face[-_]?image|mugshot)[-_]?(?:id|file|path|url)?", re.I),
        "PHOTO",
        "drop",
    ),
    # ── GPS / geolocation coordinates → drop (DPDPA) ──
    (
        re.compile(r"(?:gps|geoloc|latitude|longitude|lat[-_]?long|coordinates)", re.I),
        "GPS",
        "drop",
    ),
    # ── Tracking / cookie / session IDs → drop (DPDPA) ──
    (
        re.compile(r"(?:tracking[-_]?id|cookie[-_]?id|browser[-_]?id|ad[-_]?id)", re.I),
        "TRACKING_ID",
        "drop",
    ),
    # ── Usernames / login IDs (non-staff) → drop (DPDPA) ──
    (
        re.compile(r"(?:username|login[-_]?id|user[-_]?id|screen[-_]?name)", re.I),
        "USERNAME",
        "drop",
    ),
    # ── CCTV / surveillance footage references → drop (DPDPA) ──
    (re.compile(r"(?:cctv|surveillance|camera[-_]?id|footage)", re.I), "CCTV", "drop"),
    # ── Medical images / diagnostic image references → drop (DPDPA) ──
    # Note: CXR_ lab result columns are handled above as keep; this catches
    # actual image file/path references only.
    (
        re.compile(
            r"(?:medical[-_]?image|xray[-_]?file|ct[-_]?scan[-_]?file|mri[-_]?file|dicom)", re.I
        ),
        "MEDICAL_IMAGE",
        "drop",
    ),
    # ── Any unique identifying number catch-all → drop ──
    (re.compile(r"(?:unique[-_]?id|uid|identification[-_]?number)", re.I), "UNIQUE_ID", "drop"),
    # ═══════════════════════════════════════════════════════════════════════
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
    (
        re.compile(r"^(?:Kidneyfail|COPD|Asthma|Cancer|Cough|Diet)$", re.I),
        "CLINICAL_INDICATOR",
        "keep",
    ),
    # ── Fridge (environmental evaluation) → keep ──
    (re.compile(r"^EE_FRIDGE$", re.I), "CLINICAL_INDICATOR", "keep"),
    # ═══════════════════════════════════════════════════════════════════════
    # COMPREHENSIVE CATCH-ALL RULES (2026-03-31)
    # These ensure EVERY possible PHI-suspect field is handled, even if
    # not explicitly named above.  Ordered by PHI type.
    # ═══════════════════════════════════════════════════════════════════════
    # ── Children's birth years (CC_CHILDY1-8) → drop (person-linked DOB, Option B) ──
    # These contain years like "1997", "1990" — birth years of children.
    # Per expanded HIPAA+DPDPA DROP policy: all person-linked dates removed.
    (re.compile(r"(?:CHILDY|CHILD_?YEAR|CHILD_?BIRTH)", re.I), "DOB_CHILD", "drop"),
    # ── TB diagnosis location → drop (geographic identifier) ──
    (re.compile(r"(?:TBDIAGLOC|TB_?DIAG_?LOC)", re.I), "FACILITY_TYPE", "drop"),
    # ── DOTS location / other treatment location → drop ──
    (re.compile(r"(?:OTDOTSLOC|DOTSLOC)", re.I), "FACILITY_TYPE", "drop"),
    (re.compile(r"^TC_OTDOTSLOC$", re.I), "FACILITY_TYPE", "drop"),
    # ── EE_LOC — geographic location type ("Town", "Rural") → drop ──
    (re.compile(r"^EE_LOC$", re.I), "LOCATION", "drop"),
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
    (
        re.compile(r"^TST_(?:BLIST|COUGH|INDUR|STREN|STRENOTH|SUBST|ND|PPDOTHER|TU)\d*$", re.I),
        "CLINICAL_INDICATOR",
        "keep",
    ),
    (re.compile(r"^TST_TUOTHER$", re.I), "CLINICAL_INDICATOR", "keep"),
    # ── EE_SCLDK (education "don't know" / "refused") → drop ──
    (re.compile(r"^EE_SCLDK$", re.I), "EDUCATION", "drop"),
    # ── Constr_3 (treatment compliance construction field) → keep ──
    (re.compile(r"^Constr_\d+$", re.I), "CLINICAL_INDICATOR", "keep"),
    # ── RE_ (recurrence) fields — clinical indicators → keep ──
    (
        re.compile(
            r"^RE_(?:CXR|HHTB|SPUTUM|TBDIAG|TBMED|TBSYMP|SEEKCARE|SEEKCARENA|DOTSNA|DOTSOTH)$", re.I
        ),
        "CLINICAL_INDICATOR",
        "keep",
    ),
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
    (
        re.compile(
            r"^CX_(?:DST|GROWTH|ISOLATE|LALIQUOT|LIQTTD|LRECON|MB(?:ND|SPMETH|SPSETT)|MEDIA|MTB|ND|PROCVOL|REASON|RECREFR|SOL|COLLVOL)",
            re.I,
        ),
        "CLINICAL_LAB",
        "keep",
    ),
    # DST (Drug Susceptibility Testing) results
    (
        re.compile(r"^DST_(?:DST|ALI|ISOLATE|MB(?:ND|SPMETH|SPSETT)|XVISIT)", re.I),
        "CLINICAL_LAB",
        "keep",
    ),
    # ZN (Ziehl-Neelsen stain) results
    (
        re.compile(
            r"^ZN_(?:AFB|LIQ(?:CONTM|MTBNEG|MTBPOS|ND|NMTBPOS|TTDD)|MB(?:ND|SPMETH)|SOL(?:CONTM|MTBNEG|MTBPOS|ND|NMTBPOS|QNCAT|QNND|QUAN)|SPMETH)",
            re.I,
        ),
        "CLINICAL_LAB",
        "keep",
    ),
    # CM_ (Smear) clinical results
    (re.compile(r"^CM_(?:AFB|FEVER|MBND|SVOLM)", re.I), "CLINICAL_LAB", "keep"),
    # CC_ (Case-Control) clinical measurements & questionnaire items
    (
        re.compile(
            r"^CC_(?:ALC|ARM|ARRACK|CGR|CHDRN|CIG|CNCT|CURV|DEP|DIET|DM|DRNK|DRRH|FRST|HEIGHT|HELM|HIV|HNDWSH|HOO|KNEE|LMBS|LST|LUMPS|MED|MENSES|MNET|NAUS|NOPREG|NOPRGTEST|OBS|PREG|RBS|RSH|SHOES|SMK|SWL|THRST|TOILET|TRV|URINE|VIST|WEIGHT|WHZNG|WORMS|WSH|WTR|ABDISC)",
            re.I,
        ),
        "CLINICAL_INDICATOR",
        "keep",
    ),
    # EE_ (Environmental Evaluation) housing/asset fields
    (
        re.compile(
            r"^EE_(?:ACRES|AGLAND|AIRFLOW|BATH|BEDRM|BEDS|BICYCLE|BOAT|BULL|BWTV|CAR|CENTS|CHAIR|CK|CLOCK|COLOR|COOKER|COT|DIN|DOORS|DPW|EFAN|EX(?:DOOR|WALL|WND)|FLOOR|FUEL|KIT|LEFT|LIGHT|LIV|LRG|MATTRESS|MDW|MOPED|MOTOR|MULTI|NEW|NUM|OPEN|OTHER(?:LAND|UNITS)|OTH?RM|OWN|PUMP|RADIO|RES|ROOF|ROOMS|RUP|SCL|SCOOTER|SEW|SMK|SML|TABLE|THRESH|TOIL|TOT|TRACTOR|TYP|WATER|WIND|WND)",
            re.I,
        ),
        "CLINICAL_INDICATOR",
        "keep",
    ),
    # MED / MEDF (Medication) fields — drug names, dosing, compliance
    (
        re.compile(
            r"^MEDF?_(?:ART(?:MED|ONGO|STUNK|CURR|ND)|BDIOLAT|DIA(?:CHG|ND|OTHSP|CURR)|DXYCYCL|FLRQNLN|H2RANT|INH(?:CURR|ENUNK|ONGO|STUNK)|INSULIN|METFORM|OCM(?:CHG|ND|CURR)|PPUMP|PROPH(?:ENUNK|ONGO|OTSP|STUNK)|RIF(?:CURR|ENUNK|ONGO|STUNK)|RPT(?:CURR|ENUNK|ONGO|STUNK)|STATIN|SULFON|TBPRO(?:ND|TOCHG|CURR)|THIOGLIT|VITD|WARFN)",
            re.I,
        ),
        "CLINICAL_MEDICATION",
        "keep",
    ),
    # AE (Adverse Event) clinical fields
    (
        re.compile(r"^AE_(?:EVENT|RELATION|SEVERITY|SEVERITYO|STATUS|SUMMARY|TMAWARE)", re.I),
        "CLINICAL_INDICATOR",
        "keep",
    ),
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
    (
        re.compile(
            r"^SC_(?:BLD(?:DRW)|CBC|GENO(?:REC(?:GOOD)?|STOR|TYP)|HHCVST|HLMNTH|ICVST|NODRW|PAX(?:CP|GENE|REC(?:GOOD)?|STOR)|PBMC(?:REC(?:GOOD)?|STOR|TOT|VIAB|VOL)|PLASMA(?:REC(?:GOOD)?|STOR)|PROCSIG|PTCPT|QTF(?:REC(?:GOOD)?|STOR)|RECGOOD|SALIVA|SLV(?:REC(?:GOOD)?|STOR)|STORALIQ|Sputum|URINE|URN(?:REC(?:GOOD)?|STOR))",
            re.I,
        ),
        "CLINICAL_SPECIMEN",
        "keep",
    ),
    # ST (Specimen Tracking) processing fields
    (
        re.compile(
            r"^ST_(?:COMMENT|LALIQUOT|LINPRESV|LOUTPRESV|LRECON|LRECVIAL|PBMC|QUANT|REPOSCOND|shipvial)",
            re.I,
        ),
        "CLINICAL_SPECIMEN",
        "keep",
    ),
    # TBE (TB Evaluation) fields
    (re.compile(r"^TBE_(?:ND|OTHLIV|OTHWHN|SPDAYS|TBTREAT)", re.I), "CLINICAL_INDICATOR", "keep"),
    # TC (Treatment Compliance) fields (non-date/non-ID)
    (
        re.compile(
            r"^TC_(?:CARD|CHANGE(?:SP)?|CMONTH|DOSEFREQ|DOSNUM|EXTROT|EXTRPULM|MONTH|NOCARD|NOCARDSP|PHASE|WEIGHT|chestxna)",
            re.I,
        ),
        "CLINICAL_INDICATOR",
        "keep",
    ),
    # Tobacco/lifestyle indicators
    (
        re.compile(r"^(?:CGRYN|CHEWING|CIGYN|SMOYN|SNUFF|OSMOYN)$", re.I),
        "CLINICAL_INDICATOR",
        "keep",
    ),
    (
        re.compile(
            r"^(?:Cigarettes|Clothes|Mosquito|Oinject|Oralmed|Other|Private|Removstom|Shortbreath|Silicosis|Touch|Unknown|Utensils)$",
            re.I,
        ),
        "CLINICAL_INDICATOR",
        "keep",
    ),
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
    # Promoted to blocking (2026-04-03): covers Aadhaar-length numbers (DPDPA).
]

_IN_BLOCKING_PROMOTED: PatternList = [
    ("RATION_CARD", re.compile(r"\b\d{10,12}\b")),  # DPDPA #24: ration card / Aadhaar-length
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
    (re.compile(r"(?:aadhaar|aadhar|uid_no)", re.I), "AADHAAR", "drop"),
    (re.compile(r"(?:^|[-_])pan(?:[-_]?(?:no|num|number|card))?(?:$|[-_])", re.I), "PAN", "drop"),
    (re.compile(r"(?:voter|epic|election)[-_]?(?:id|no|num|card)?", re.I), "EPIC_VOTER_ID", "drop"),
    (
        re.compile(r"(?:driv|licen|(?:^|[-_])dl(?:$|[-_]))[-_]?(?:no|num|number)?", re.I),
        "INDIAN_DL",
        "drop",
    ),
    (re.compile(r"(?:passport)[-_]?(?:no|num|number)?", re.I), "INDIAN_PASSPORT", "drop"),
    (re.compile(r"(?:mobile|phone)[-_]?(?:no|num|number)?", re.I), "PHONE", "drop"),
    (re.compile(r"contact[-_](?:no|num|number)", re.I), "PHONE", "drop"),
    (re.compile(r"(?:pin_?code|postal|zip)", re.I), "INDIAN_PIN", "drop"),
    (re.compile(r"(?:father|mother|spouse|guardian)[-_]?name", re.I), "RELATIVE_NAME", "drop"),
    (re.compile(r"(?:ration[-_]?card)[-_]?(?:no|num|number)?", re.I), "RATION_CARD", "drop"),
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
    # Promoted to blocking (2026-04-03): HIPAA identifiers must block.
]

_US_BLOCKING_PROMOTED: PatternList = [
    ("ZIP5", re.compile(r"\b\d{5}\b")),  # HIPAA #2: ZIP codes
    ("HEALTH_PLAN_ID", re.compile(r"\b[A-Z]{2,3}\d{8,12}\b")),  # HIPAA #9: health plan IDs
]

_US_FIELD_RULES: FieldRuleList = [
    (
        re.compile(r"(?:beneficiary|health_?plan|insurance)[-_]?(?:id|no|num)", re.I),
        "HEALTH_PLAN",
        "drop",
    ),
    (
        re.compile(r"(?:account|certificate|license)[-_]?(?:no|num|number)", re.I),
        "ACCOUNT_NUMBER",
        "drop",
    ),
    (re.compile(r"(?:vehicle|device|serial)[-_]?(?:id|no|num|number)", re.I), "DEVICE_ID", "drop"),
    (re.compile(r"(?:biometric|fingerprint|voiceprint)", re.I), "BIOMETRIC", "drop"),
    (re.compile(r"(?:photo|image|face)[-_]?(?:id|file|path|url)", re.I), "PHOTO_REFERENCE", "drop"),
    (re.compile(r"(?:phone|fax|telephone)[-_]?(?:no|num|number)?", re.I), "PHONE", "drop"),
    (re.compile(r"(?:zip_?code|postal)", re.I), "ZIP_CODE", "drop"),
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
(IC_CLINIC, IC_CLINICSP, TC_CENTER, TC_CENTERSP, etc.) are dropped entirely."""


# ============================================================================
# Accessors
# ============================================================================


def _normalize_jurisdiction(jurisdiction: str) -> str:
    """Normalize and validate a jurisdiction code."""
    if not isinstance(jurisdiction, str):  # type: ignore[reportUnnecessaryIsinstance]  # runtime guard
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
        return [*_IN_BLOCKING, *_IN_BLOCKING_PROMOTED, *_COMMON_BLOCKING]
    return [*_US_BLOCKING, *_US_BLOCKING_PROMOTED, *_COMMON_BLOCKING]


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


# ============================================================================
# Clinical vocabulary allow-list (merged from clinical_allowlist.py)
# ============================================================================
# Curated sets of clinical/research phrases and terms that are commonly
# mis-identified as person names by the two-word capitalized pattern
# or by Presidio's PERSON entity recognizer.

# ============================================================================
# Clinical / research phrases that look like two-word names
# ============================================================================
# Lowercase normalized.  Every entry matches ``[A-Z][a-z]+ [A-Z][a-z]+``.

CLINICAL_PHRASES: frozenset[str] = frozenset(
    {
        # ── Age & estimation ──
        "age estimated",
        "age estimate",
        "age unknown",
        "age verified",
        "dose estimated",
        "doses estimated",
        # ── Status indicators ──
        "not done",
        "not applicable",
        "not available",
        "not collected",
        "not evaluable",
        "not examined",
        "not measured",
        "not observed",
        "not performed",
        "not reported",
        "not required",
        "not specified",
        "not started",
        "not tested",
        # ── Clinical outcomes ──
        "adverse event",
        "adverse events",
        "serious adverse",
        "treatment failure",
        "treatment success",
        "culture positive",
        "culture negative",
        "smear positive",
        "smear negative",
        "clinically significant",
        "clinically normal",
        "clinically abnormal",
        "drug resistant",
        "drug sensitive",
        "multi drug",
        # ── Study workflow ──
        "informed consent",
        "case report",
        "case number",
        "data entry",
        "data missing",
        "data query",
        "date unknown",
        "follow up",
        "lost follow",
        "screen failure",
        "screen fail",
        "study drug",
        "study visit",
        "study site",
        "study end",
        "study start",
        "visit date",
        "visit window",
        "end study",
        "source verified",
        "source document",
        "protocol deviation",
        "protocol violation",
        "protocol amendment",
        # ── Clinical observations ──
        "blood pressure",
        "blood glucose",
        "blood culture",
        "blood test",
        "body weight",
        "body mass",
        "body temperature",
        "chest ray",
        "heart rate",
        "lung function",
        "liver function",
        "kidney function",
        "renal function",
        "vital signs",
        "physical examination",
        "physical exam",
        "mental status",
        "weight gain",
        "weight loss",
        "bone marrow",
        "lymph node",
        "spinal cord",
        "brain stem",
        # ── Treatment / medication ──
        "oral medication",
        "standard care",
        "standard treatment",
        "previous treatment",
        "prior treatment",
        "prior medication",
        "current medication",
        "concomitant medication",
        "rescue medication",
        "first line",
        "second line",
        "third line",
        "intensive phase",
        "continuation phase",
        "treatment arm",
        "control arm",
        "placebo group",
        "active group",
        # ── Laboratory / diagnostics ──
        "rapid test",
        "test result",
        "test results",
        "lab result",
        "lab results",
        "sample collected",
        "specimen collected",
        "reference range",
        "normal range",
        "upper limit",
        "lower limit",
        # ── Yes/No style (sometimes appear as capitalized) ──
        "yes known",
        "not known",
        # ── TB-specific (Indo-VAP study context) ──
        "pulmonary tuberculosis",
        "extra pulmonary",
        "sputum smear",
        "sputum culture",
        "acid fast",
        "directly observed",
        "treatment outcome",
        "treatment completed",
        "treatment default",
        "category one",
        "category two",
        "rifampicin resistant",
        "isoniazid resistant",
        "contact tracing",
        "household contact",
        # ── HIV-related ──
        "viral load",
        "immune reconstitution",
        "opportunistic infection",
        # ── Indian geography / administration that might be two words ──
        "primary health",
        "health center",
        "health centre",
        "health post",
        "sub centre",
        "sub center",
        "district hospital",
        "general hospital",
        "medical college",
        "medical officer",
        "field worker",
        "community health",
        "community worker",
        "rural health",
        "urban health",
        # ── Misc clinical ──
        "informed refusal",
        "voluntary withdrawal",
        "subject withdrawn",
        "patient withdrawn",
        "death reported",
        "date reported",
        # ── Indian clinical idiom for death ──
        "patient expired",
        "participant expired",
        "patent expired",
        "patiant expired",
        "pateint expired",
        "paitent expired",
        "pt expired",
        "subject expired",
        "patient expird",
        "patent expird",
        "patient expierd",
        "patent expierd",
        "date received",
        "date recorded",
        "date collected",
        "date performed",
        "date verified",
        "date completed",
        "form completed",
    }
)


# ============================================================================
# Single clinical words that should never be a first-name match
# ============================================================================

CLINICAL_SINGLE_WORDS: frozenset[str] = frozenset(
    {
        "abnormal",
        "absent",
        "abstracted",
        "acute",
        "administered",
        "adverse",
        "age",
        "alive",
        "allergic",
        "amended",
        "analysis",
        "annual",
        "anterior",
        "applicable",
        "approved",
        "approximately",
        "assessed",
        "assessment",
        "assigned",
        "asymptomatic",
        "available",
        "baseline",
        "bilateral",
        "biological",
        "biopsy",
        "birth",
        "blood",
        "body",
        "bone",
        "breast",
        "calculated",
        "cardiac",
        "care",
        "case",
        "category",
        "cause",
        "center",
        "centre",
        "change",
        "changed",
        "chest",
        "child",
        "chronic",
        "classification",
        "clinical",
        "clinically",
        "code",
        "collected",
        "collection",
        "combined",
        "community",
        "comparative",
        "complete",
        "completed",
        "completion",
        "complication",
        "complications",
        "compound",
        "conducted",
        "confirmed",
        "congenital",
        "consent",
        "conservative",
        "contact",
        "continuation",
        "continued",
        "control",
        "converted",
        "corrected",
        "count",
        "criteria",
        "culture",
        "current",
        "cycle",
        "daily",
        "data",
        "date",
        "day",
        "days",
        "death",
        "deceased",
        "default",
        "delayed",
        "delivered",
        "delivery",
        "department",
        "detected",
        "determination",
        "determined",
        "deviation",
        "diagnosis",
        "diagnostic",
        "dialysis",
        "died",
        "differential",
        "directly",
        "discharge",
        "discontinued",
        "disease",
        "disorder",
        "district",
        "document",
        "done",
        "dose",
        "doses",
        "drug",
        "duration",
        "early",
        "effective",
        "eligible",
        "eliminated",
        "emergency",
        "employed",
        "end",
        "enrolled",
        "enrollment",
        "entry",
        "episode",
        "error",
        "estimate",
        "estimated",
        "estimation",
        "evaluated",
        "evaluation",
        "evaluable",
        "event",
        "events",
        "examination",
        "examined",
        "excluded",
        "exclusion",
        "expected",
        "expired",
        "expird",
        "expierd",
        "exposure",
        "extended",
        "extra",
        "extreme",
        "facility",
        "failure",
        "fast",
        "fatal",
        "female",
        "field",
        "final",
        "finding",
        "findings",
        "first",
        "follow",
        "form",
        "formula",
        "frequency",
        "full",
        "function",
        "gained",
        "general",
        "genetic",
        "global",
        "glucose",
        "good",
        "grade",
        "group",
        "growth",
        "health",
        "heart",
        "height",
        "hepatic",
        "high",
        "history",
        "hospital",
        "hospitalized",
        "household",
        "human",
        "illness",
        "immune",
        "immunization",
        "important",
        "improved",
        "incident",
        "inclusion",
        "incomplete",
        "index",
        "indicated",
        "indicator",
        "indirect",
        "individual",
        "infant",
        "infection",
        "infectious",
        "informed",
        "initial",
        "initiated",
        "injection",
        "inpatient",
        "institutional",
        "intensive",
        "interim",
        "intermediate",
        "intervention",
        "interview",
        "investigated",
        "investigation",
        "isolated",
        "isoniazid",
        "kidney",
        "known",
        "lab",
        "laboratory",
        "last",
        "lateral",
        "left",
        "length",
        "lesion",
        "level",
        "limit",
        "line",
        "liver",
        "load",
        "local",
        "location",
        "long",
        "loss",
        "lost",
        "low",
        "lower",
        "lumbar",
        "lung",
        "lymph",
        "major",
        "male",
        "management",
        "manual",
        "marrow",
        "mass",
        "material",
        "measured",
        "measurement",
        "mechanism",
        "medical",
        "medication",
        "medicine",
        "mental",
        "method",
        "mild",
        "minimum",
        "missing",
        "moderate",
        "modified",
        "monitoring",
        "monthly",
        "mouth",
        "multi",
        "multiple",
        "muscle",
        "national",
        "natural",
        "negative",
        "neonatal",
        "new",
        "next",
        "node",
        "none",
        "normal",
        "not",
        "noted",
        "number",
        "observation",
        "observed",
        "obtained",
        "occurred",
        "occurrence",
        "officer",
        "ongoing",
        "onset",
        "operated",
        "operation",
        "oral",
        "order",
        "original",
        "other",
        "outcome",
        "outpatient",
        "overall",
        "oxygen",
        "pain",
        "parameter",
        "participant",
        "past",
        "path",
        "patent",
        "patiant",
        "pateint",
        "paitent",
        "patient",
        "pediatric",
        "pending",
        "performed",
        "period",
        "peripheral",
        "permanent",
        "personal",
        "phase",
        "physical",
        "physician",
        "placebo",
        "plan",
        "plasma",
        "point",
        "poor",
        "positive",
        "possible",
        "post",
        "posterior",
        "potential",
        "pre",
        "pregnancy",
        "pregnant",
        "preliminary",
        "prescribed",
        "present",
        "pressure",
        "previous",
        "previously",
        "primary",
        "prior",
        "probable",
        "procedure",
        "process",
        "program",
        "progressive",
        "prolonged",
        "prophylactic",
        "prophylaxis",
        "protocol",
        "provided",
        "provider",
        "provisional",
        "pulmonary",
        "quality",
        "quantity",
        "query",
        "random",
        "randomized",
        "range",
        "rapid",
        "rate",
        "ratio",
        "ray",
        "reaction",
        "received",
        "recent",
        "record",
        "recorded",
        "recovered",
        "recovery",
        "recurrence",
        "recurrent",
        "reduced",
        "reference",
        "referred",
        "refusal",
        "regimen",
        "region",
        "registered",
        "regular",
        "related",
        "relationship",
        "relative",
        "released",
        "relevant",
        "renal",
        "repeat",
        "report",
        "reported",
        "reporting",
        "required",
        "rescue",
        "research",
        "resistant",
        "resolved",
        "respiratory",
        "response",
        "result",
        "results",
        "resumed",
        "review",
        "reviewed",
        "right",
        "risk",
        "round",
        "routine",
        "rule",
        "rural",
        "safety",
        "sample",
        "scheduled",
        "score",
        "screen",
        "screening",
        "second",
        "section",
        "selected",
        "sensitive",
        "serious",
        "serum",
        "service",
        "session",
        "severe",
        "sex",
        "sign",
        "signed",
        "significant",
        "single",
        "site",
        "smear",
        "social",
        "source",
        "specimen",
        "spinal",
        "sputum",
        "stable",
        "staff",
        "stage",
        "standard",
        "start",
        "started",
        "status",
        "stem",
        "stopped",
        "study",
        "sub",
        "subject",
        "substantial",
        "success",
        "sufficient",
        "supplement",
        "supplemental",
        "surgery",
        "surgical",
        "suspected",
        "symptom",
        "symptoms",
        "system",
        "table",
        "target",
        "temperature",
        "terminated",
        "test",
        "tested",
        "testing",
        "therapy",
        "third",
        "tissue",
        "total",
        "tracing",
        "transfer",
        "transferred",
        "treatment",
        "trial",
        "type",
        "ulcer",
        "unable",
        "unavailable",
        "unchanged",
        "unconfirmed",
        "undergone",
        "unit",
        "unknown",
        "unrelated",
        "upper",
        "urban",
        "urine",
        "valid",
        "validated",
        "value",
        "variable",
        "verified",
        "version",
        "viral",
        "visit",
        "visual",
        "vital",
        "volume",
        "voluntary",
        "ward",
        "week",
        "weekly",
        "weight",
        "whole",
        "window",
        "withdrawn",
        "withdrawal",
        "worker",
        "wound",
        "year",
        "yearly",
        "zone",
    }
)


# ============================================================================
# Common Indian first names (curated — top ~500 across regions/genders)
# ============================================================================

COMMON_FIRST_NAMES_INDIAN: frozenset[str] = frozenset(
    {
        # Male — North India
        "aarav",
        "abhay",
        "abhishek",
        "aditya",
        "ajay",
        "ajit",
        "akash",
        "akhil",
        "akshat",
        "alok",
        "aman",
        "amarjeet",
        "amitabh",
        "amit",
        "amol",
        "anand",
        "aniket",
        "anil",
        "ankit",
        "ankur",
        "anoop",
        "anshul",
        "anuj",
        "anup",
        "aravind",
        "arjun",
        "arnav",
        "arun",
        "ashish",
        "ashok",
        "ashwin",
        "atul",
        "avnish",
        "ayush",
        "bala",
        "balaji",
        "bankim",
        "bhanu",
        "bharat",
        "bhaskar",
        "bhavesh",
        "bikram",
        "bimal",
        "binod",
        "bipin",
        "birendra",
        "bishnu",
        "chandan",
        "chandra",
        "chirag",
        "daya",
        "deepak",
        "deepesh",
        "dev",
        "devendra",
        "dhananjay",
        "dheeraj",
        "dhruv",
        "dilip",
        "dinesh",
        "dipak",
        "gaurav",
        "gautam",
        "girish",
        "gopal",
        "govind",
        "gyan",
        "hari",
        "harish",
        "hemant",
        "himanshu",
        "hitesh",
        "indra",
        "ishaan",
        "jagdish",
        "jai",
        "jatin",
        "jitendra",
        "joginder",
        "jugal",
        "kailash",
        "kamal",
        "kapil",
        "karan",
        "karthik",
        "kartik",
        "kishore",
        "krishan",
        "krishna",
        "kumar",
        "kundan",
        "kunal",
        "lakshman",
        "lalit",
        "lokesh",
        "madhav",
        "mahesh",
        "manoj",
        "manish",
        "mohit",
        "mohan",
        "mukesh",
        "mukul",
        "munish",
        "murali",
        "murthy",
        "nagendra",
        "nagesh",
        "naresh",
        "narayan",
        "naren",
        "naveen",
        "neeraj",
        "nikhil",
        "nilesh",
        "nishant",
        "nitesh",
        "nitin",
        "om",
        "omkar",
        "pankaj",
        "paresh",
        "pavan",
        "pradeep",
        "prakash",
        "pramod",
        "pranav",
        "prashant",
        "pratap",
        "pratik",
        "praveen",
        "prem",
        "puneet",
        "pushkar",
        "raghav",
        "rahul",
        "raj",
        "rajat",
        "rajendra",
        "rajesh",
        "rajiv",
        "rakesh",
        "ram",
        "ramesh",
        "raman",
        "ranjit",
        "ravi",
        "ritesh",
        "rohit",
        "sachin",
        "sahil",
        "sajan",
        "sameer",
        "sandeep",
        "sanjay",
        "sanjiv",
        "santosh",
        "satish",
        "satya",
        "saurabh",
        "shailesh",
        "sharad",
        "shiv",
        "shivam",
        "shubham",
        "siddharth",
        "somesh",
        "subhash",
        "sudhir",
        "sunil",
        "suraj",
        "suresh",
        "surya",
        "sushil",
        "tarun",
        "teja",
        "trilok",
        "tushar",
        "umesh",
        "uttam",
        "vaibhav",
        "varun",
        "venkat",
        "vijay",
        "vikash",
        "vikram",
        "vinay",
        "vineet",
        "vinod",
        "vipin",
        "virender",
        "vishnu",
        "vivek",
        "yash",
        "yogesh",
        # Male — South India (Tamil / Telugu / Kannada / Malayalam)
        "anbu",
        "arumugam",
        "ayyappan",
        "balachander",
        "bharathi",
        "chidambaram",
        "chinnaswamy",
        "durai",
        "duraiswamy",
        "elango",
        "ezhil",
        "ganesh",
        "ganesan",
        "govindaraj",
        "gurumurthy",
        "ilango",
        "jagan",
        "jayaraman",
        "jayavel",
        "kalyan",
        "kamalakannan",
        "kannan",
        "karthikeyan",
        "karunanidhi",
        "kathirvel",
        "kumaran",
        "loganathan",
        "mani",
        "manikandan",
        "murugan",
        "murugesan",
        "muthu",
        "muthukumar",
        "muruganandham",
        "nagaraj",
        "nandakumar",
        "natarajan",
        "palani",
        "pandian",
        "parthasarathy",
        "perumal",
        "prabhu",
        "prabhakar",
        "prabu",
        "rajan",
        "rajkumar",
        "ramachandran",
        "ramalingam",
        "ranganathan",
        "ravichandran",
        "ravikumar",
        "sakthivel",
        "saravanan",
        "selvam",
        "selvaraj",
        "senthil",
        "senthilkumar",
        "shankar",
        "shanmugam",
        "sivaraj",
        "sivakumar",
        "somasundaram",
        "sridhar",
        "srinivas",
        "srinivasan",
        "subramanian",
        "sundaram",
        "sundaresan",
        "thangaraj",
        "thangavel",
        "thirunavukkarasu",
        "velu",
        "velmurugan",
        "venkatesh",
        "venkatesan",
        # Female — all regions
        "aishwarya",
        "akshaya",
        "amala",
        "ambika",
        "amita",
        "ammu",
        "ananya",
        "anu",
        "anuradha",
        "aparna",
        "archana",
        "aruna",
        "asha",
        "ashwini",
        "bhavana",
        "bhavani",
        "bindu",
        "chitra",
        "chithra",
        "deepa",
        "deepika",
        "devi",
        "devika",
        "dhanalakshmi",
        "divya",
        "durga",
        "geetha",
        "gita",
        "gomathi",
        "hema",
        "hima",
        "indira",
        "isha",
        "jaya",
        "jayalakshmi",
        "jayanthi",
        "jayashree",
        "jyoti",
        "jyotsna",
        "kala",
        "kamala",
        "kanchana",
        "kavitha",
        "kavya",
        "keerthi",
        "kirthika",
        "komal",
        "kumari",
        "lakshmi",
        "lalitha",
        "lata",
        "latha",
        "lavanya",
        "laxmi",
        "leela",
        "madhu",
        "madhuri",
        "malathi",
        "malini",
        "mamta",
        "mangala",
        "manju",
        "meena",
        "meenakshi",
        "megha",
        "menaka",
        "mohana",
        "mythili",
        "nalini",
        "nandini",
        "narmada",
        "neelam",
        "neeta",
        "nirmala",
        "nisha",
        "nithya",
        "padma",
        "pallavi",
        "parvathi",
        "pavithra",
        "pooja",
        "poonkodi",
        "preethi",
        "preeti",
        "priya",
        "priyanka",
        "pushpa",
        "radha",
        "rajeshwari",
        "rajlakshmi",
        "ramya",
        "rani",
        "ranjani",
        "rathika",
        "rekha",
        "renuka",
        "revathi",
        "rohini",
        "roja",
        "rukmini",
        "rupali",
        "sandhya",
        "sangeetha",
        "saraswathi",
        "saroja",
        "sasikala",
        "savithri",
        "selvi",
        "shanthi",
        "sharmila",
        "sheela",
        "shobha",
        "shruthi",
        "sita",
        "smitha",
        "sneha",
        "sowmya",
        "subha",
        "suganya",
        "suguna",
        "sulochana",
        "sumathi",
        "sunita",
        "suprabha",
        "supriya",
        "susheela",
        "sushma",
        "swathi",
        "sweta",
        "tara",
        "thangam",
        "tulasi",
        "uma",
        "usha",
        "vaishnavi",
        "vaishali",
        "vasanthi",
        "vasuki",
        "vidya",
        "vijaya",
        "vimala",
        "vinitha",
    }
)

# ============================================================================
# Common English first names (curated — top ~300 US/UK Census)
# ============================================================================

COMMON_FIRST_NAMES_ENGLISH: frozenset[str] = frozenset(
    {
        # Male
        "aaron",
        "adam",
        "adrian",
        "alan",
        "albert",
        "alexander",
        "alfred",
        "allen",
        "andrew",
        "anthony",
        "arthur",
        "austin",
        "barry",
        "benjamin",
        "billy",
        "bobby",
        "bradley",
        "brandon",
        "brian",
        "bruce",
        "bryan",
        "calvin",
        "carl",
        "carlos",
        "charles",
        "chris",
        "christian",
        "christopher",
        "clarence",
        "clifford",
        "clyde",
        "corey",
        "craig",
        "dale",
        "dan",
        "daniel",
        "danny",
        "darren",
        "daryl",
        "david",
        "dean",
        "dennis",
        "derek",
        "desmond",
        "devon",
        "donald",
        "douglas",
        "duane",
        "dustin",
        "dylan",
        "earl",
        "eddie",
        "edgar",
        "edmund",
        "edward",
        "edwin",
        "eli",
        "elijah",
        "elliot",
        "eric",
        "ernest",
        "eugene",
        "evan",
        "francis",
        "frank",
        "franklin",
        "fred",
        "frederick",
        "gabriel",
        "gary",
        "gavin",
        "gene",
        "george",
        "gerald",
        "gilbert",
        "glen",
        "gordon",
        "graham",
        "grant",
        "greg",
        "gregory",
        "guy",
        "harold",
        "harry",
        "harvey",
        "hector",
        "henry",
        "herbert",
        "herman",
        "howard",
        "hugh",
        "hugo",
        "hunter",
        "ian",
        "ivan",
        "jack",
        "jacob",
        "jake",
        "james",
        "jamie",
        "jared",
        "jason",
        "jay",
        "jeff",
        "jeffrey",
        "jeremy",
        "jerry",
        "jesse",
        "jimmy",
        "joel",
        "john",
        "johnny",
        "jonathan",
        "jordan",
        "jose",
        "joseph",
        "joshua",
        "juan",
        "julian",
        "justin",
        "karl",
        "keith",
        "kenneth",
        "kevin",
        "kirk",
        "kurt",
        "kyle",
        "lance",
        "larry",
        "lawrence",
        "lee",
        "leon",
        "leonard",
        "leroy",
        "leslie",
        "lester",
        "lewis",
        "lloyd",
        "logan",
        "louis",
        "lucas",
        "luke",
        "luther",
        "malcolm",
        "marc",
        "marcus",
        "mario",
        "mark",
        "marshall",
        "martin",
        "marvin",
        "mason",
        "mathew",
        "matthew",
        "maurice",
        "max",
        "maxwell",
        "melvin",
        "michael",
        "miles",
        "mitchell",
        "morris",
        "murray",
        "nathan",
        "neil",
        "nelson",
        "nicholas",
        "nigel",
        "noah",
        "noel",
        "norman",
        "oliver",
        "omar",
        "oscar",
        "owen",
        "patrick",
        "paul",
        "pedro",
        "perry",
        "peter",
        "philip",
        "phillip",
        "preston",
        "quentin",
        "quincy",
        "ralph",
        "ramon",
        "randall",
        "randy",
        "ray",
        "raymond",
        "reginald",
        "rex",
        "richard",
        "rick",
        "ricky",
        "robert",
        "robin",
        "rodney",
        "roger",
        "roland",
        "ronald",
        "ross",
        "roy",
        "ruben",
        "russell",
        "ryan",
        "samuel",
        "scott",
        "sean",
        "seth",
        "shane",
        "shaun",
        "simon",
        "spencer",
        "stanley",
        "stephen",
        "steve",
        "steven",
        "stewart",
        "stuart",
        "ted",
        "terence",
        "terry",
        "theodore",
        "thomas",
        "timothy",
        "todd",
        "tony",
        "travis",
        "trevor",
        "troy",
        "tyler",
        "vernon",
        "victor",
        "vincent",
        "virgil",
        "wallace",
        "walter",
        "warren",
        "wayne",
        "wendell",
        "wesley",
        "william",
        "willie",
        "winston",
        "wyatt",
        "xavier",
        "zachary",
        # Female
        "abigail",
        "adrienne",
        "agnes",
        "alice",
        "alicia",
        "alison",
        "amanda",
        "amber",
        "amy",
        "andrea",
        "angela",
        "anita",
        "ann",
        "anna",
        "anne",
        "annette",
        "april",
        "audrey",
        "autumn",
        "barbara",
        "beatrice",
        "becky",
        "belinda",
        "bernadette",
        "beth",
        "betty",
        "beverly",
        "bonnie",
        "brenda",
        "bridget",
        "brittany",
        "caitlin",
        "candice",
        "carla",
        "carmen",
        "carol",
        "caroline",
        "carolyn",
        "catherine",
        "cathy",
        "cecilia",
        "charlotte",
        "cheryl",
        "christina",
        "christine",
        "cindy",
        "claire",
        "clara",
        "claudia",
        "colleen",
        "connie",
        "constance",
        "courtney",
        "crystal",
        "cynthia",
        "daisy",
        "dana",
        "danielle",
        "darlene",
        "dawn",
        "debbie",
        "deborah",
        "debra",
        "denise",
        "diana",
        "diane",
        "dolores",
        "donna",
        "dora",
        "doris",
        "dorothy",
        "edith",
        "eileen",
        "elaine",
        "eleanor",
        "elena",
        "elizabeth",
        "ella",
        "ellen",
        "emily",
        "emma",
        "erica",
        "erin",
        "esther",
        "ethel",
        "eva",
        "evelyn",
        "faith",
        "felicia",
        "florence",
        "frances",
        "francine",
        "gail",
        "genevieve",
        "geraldine",
        "gertrude",
        "gina",
        "gladys",
        "glenda",
        "gloria",
        "grace",
        "hannah",
        "harriet",
        "hazel",
        "heather",
        "heidi",
        "helen",
        "holly",
        "ida",
        "irene",
        "iris",
        "isabel",
        "ivy",
        "jacqueline",
        "janice",
        "jean",
        "jeanette",
        "jennifer",
        "jenny",
        "jessica",
        "jill",
        "joan",
        "joanne",
        "jocelyn",
        "jodie",
        "jolene",
        "josephine",
        "joy",
        "joyce",
        "judith",
        "judy",
        "julia",
        "julie",
        "june",
        "justine",
        "karen",
        "kate",
        "katherine",
        "kathleen",
        "kathryn",
        "kathy",
        "katie",
        "kayla",
        "kelly",
        "kendra",
        "kerri",
        "kerry",
        "kim",
        "kimberly",
        "kristen",
        "kristin",
        "kristina",
        "laura",
        "lauren",
        "leah",
        "leigh",
        "lena",
        "lillian",
        "lily",
        "linda",
        "lisa",
        "lois",
        "loretta",
        "lori",
        "lorraine",
        "louise",
        "lucia",
        "lucy",
        "lydia",
        "lynn",
        "mabel",
        "madison",
        "marcia",
        "margaret",
        "maria",
        "marian",
        "marilyn",
        "marina",
        "marjorie",
        "marlene",
        "martha",
        "mary",
        "maureen",
        "maxine",
        "megan",
        "melanie",
        "melissa",
        "melody",
        "mercedes",
        "meredith",
        "michelle",
        "mildred",
        "mindy",
        "miriam",
        "molly",
        "monica",
        "muriel",
        "myrna",
        "myrtle",
        "nadine",
        "nancy",
        "naomi",
        "natalie",
        "natasha",
        "nellie",
        "nicole",
        "nina",
        "nora",
        "norma",
        "olga",
        "olivia",
        "pamela",
        "patricia",
        "paula",
        "pauline",
        "pearl",
        "peggy",
        "penny",
        "phyllis",
        "polly",
        "priscilla",
        "rachel",
        "ramona",
        "rebecca",
        "regina",
        "renee",
        "rhonda",
        "rita",
        "roberta",
        "rochelle",
        "rosa",
        "rosalie",
        "rose",
        "rosemary",
        "roxanne",
        "ruby",
        "ruth",
        "sabrina",
        "sally",
        "samantha",
        "sandra",
        "sara",
        "sarah",
        "shannon",
        "sharon",
        "sheila",
        "shelley",
        "sherry",
        "shirley",
        "silvia",
        "sophia",
        "stacey",
        "stella",
        "stephanie",
        "sue",
        "susan",
        "suzanne",
        "sylvia",
        "tamara",
        "tammy",
        "tanya",
        "teresa",
        "theresa",
        "tiffany",
        "tina",
        "toni",
        "tracey",
        "tracy",
        "ursula",
        "valerie",
        "vanessa",
        "vera",
        "verna",
        "veronica",
        "vicki",
        "victoria",
        "viola",
        "violet",
        "virginia",
        "vivian",
        "wanda",
        "wendy",
        "wilma",
        "yolanda",
        "yvette",
        "yvonne",
    }
)


# ============================================================================
# Combined name sets
# ============================================================================

COMMON_FIRST_NAMES: frozenset[str] = COMMON_FIRST_NAMES_INDIAN | COMMON_FIRST_NAMES_ENGLISH

# ============================================================================
# Common last names (Indian + English) for stronger name confirmation
# ============================================================================

COMMON_LAST_NAMES: frozenset[str] = frozenset(
    {
        # Indian
        "agarwal",
        "aggarwal",
        "ahuja",
        "anand",
        "arora",
        "bahl",
        "bajaj",
        "banerjee",
        "basu",
        "bhagat",
        "bhalla",
        "bhandari",
        "bharadwaj",
        "bhardwaj",
        "bhat",
        "bhatt",
        "bhattacharya",
        "bhattacharyya",
        "biswas",
        "bose",
        "chakraborty",
        "chand",
        "chandra",
        "chatterjee",
        "chaturvedi",
        "chaudhary",
        "chaudhuri",
        "chauhan",
        "chopra",
        "choudhury",
        "das",
        "dasgupta",
        "desai",
        "deshmukh",
        "deshpande",
        "dey",
        "dhawan",
        "dixit",
        "dubey",
        "dutta",
        "gaur",
        "ghosh",
        "gill",
        "goel",
        "gokhale",
        "goswami",
        "goud",
        "grewal",
        "grover",
        "guha",
        "gulati",
        "gupta",
        "hegde",
        "iyer",
        "jain",
        "jaiswal",
        "jha",
        "jogi",
        "joshi",
        "kamath",
        "kapoor",
        "kapur",
        "kar",
        "kashyap",
        "kataria",
        "kaul",
        "kaur",
        "khanna",
        "khatri",
        "kohli",
        "kulkarni",
        "kumar",
        "kumari",
        "lal",
        "mahajan",
        "mahal",
        "mahapatra",
        "majumdar",
        "malakar",
        "malik",
        "malhotra",
        "manchanda",
        "mani",
        "mehta",
        "menon",
        "mishra",
        "misra",
        "mitra",
        "mohan",
        "mohanty",
        "mukherjee",
        "mukherji",
        "murthy",
        "nagar",
        "naidu",
        "nair",
        "nanda",
        "narang",
        "narayan",
        "nath",
        "nayak",
        "negi",
        "padmanabhan",
        "pal",
        "panda",
        "pandey",
        "pandit",
        "parekh",
        "parmar",
        "patel",
        "pathak",
        "patil",
        "patnaik",
        "pillai",
        "pradhan",
        "prasad",
        "purohit",
        "raghavan",
        "rajan",
        "rajput",
        "ram",
        "ramachandran",
        "raman",
        "ramaswamy",
        "rana",
        "rangan",
        "ranganathan",
        "rao",
        "rastogi",
        "rathore",
        "rathod",
        "raut",
        "rawat",
        "ray",
        "reddy",
        "sahai",
        "saha",
        "sahni",
        "saini",
        "sarkar",
        "saxena",
        "sen",
        "sethi",
        "seth",
        "shah",
        "shaikh",
        "shankar",
        "sharma",
        "shastri",
        "sheth",
        "shinde",
        "shukla",
        "singh",
        "sinha",
        "soni",
        "srivastava",
        "subramaniam",
        "subramanian",
        "sundaram",
        "tandon",
        "thakur",
        "tiwari",
        "tripathi",
        "trivedi",
        "upadhyay",
        "upadhyaya",
        "varma",
        "vashisht",
        "vats",
        "verma",
        "vyas",
        "yadav",
        # English / Western
        "adams",
        "allen",
        "anderson",
        "baker",
        "barnes",
        "bell",
        "bennett",
        "brown",
        "butler",
        "campbell",
        "carter",
        "clark",
        "clarke",
        "cole",
        "collins",
        "cook",
        "cooper",
        "cox",
        "crawford",
        "cross",
        "davis",
        "dawson",
        "dean",
        "dixon",
        "douglas",
        "dunn",
        "edwards",
        "elliott",
        "ellis",
        "evans",
        "fisher",
        "fletcher",
        "ford",
        "foster",
        "fox",
        "freeman",
        "garcia",
        "gibson",
        "graham",
        "grant",
        "gray",
        "green",
        "griffith",
        "hall",
        "hamilton",
        "harris",
        "harrison",
        "harvey",
        "henderson",
        "henry",
        "hill",
        "holland",
        "holmes",
        "howard",
        "hudson",
        "hughes",
        "hunt",
        "hunter",
        "jackson",
        "james",
        "jenkins",
        "johnson",
        "jones",
        "jordan",
        "kelly",
        "kennedy",
        "king",
        "knight",
        "lane",
        "lawrence",
        "lee",
        "lewis",
        "lloyd",
        "long",
        "lucas",
        "lynch",
        "marshall",
        "martin",
        "mason",
        "matthews",
        "mcdonald",
        "mcgregor",
        "miller",
        "mills",
        "mitchell",
        "moore",
        "morgan",
        "morris",
        "morrison",
        "murphy",
        "murray",
        "nelson",
        "newman",
        "nichols",
        "nixon",
        "norris",
        "obrien",
        "oliver",
        "owen",
        "owens",
        "palmer",
        "parker",
        "patterson",
        "pearson",
        "perry",
        "peters",
        "phillips",
        "porter",
        "powell",
        "price",
        "quinn",
        "reed",
        "reid",
        "reynolds",
        "rice",
        "richards",
        "richardson",
        "roberts",
        "robertson",
        "robinson",
        "rogers",
        "rose",
        "ross",
        "russell",
        "ryan",
        "sanders",
        "scott",
        "shaw",
        "simpson",
        "smith",
        "spencer",
        "stevens",
        "stewart",
        "stone",
        "sullivan",
        "taylor",
        "thomas",
        "thompson",
        "thomson",
        "turner",
        "walker",
        "wallace",
        "walsh",
        "ward",
        "warren",
        "watson",
        "webb",
        "wells",
        "west",
        "white",
        "williams",
        "wilson",
        "wood",
        "wright",
        "young",
    }
)


# ============================================================================
# Clinical allow-list: public API
# ============================================================================


def is_clinical_phrase(text: str) -> bool:
    """Return True if *text* is a known clinical/research phrase.

    Checks both the exact phrase (lowered) against ``CLINICAL_PHRASES`` and
    whether *all* whitespace-separated tokens are clinical single words.
    """
    lowered = text.strip().lower()

    # 1) Exact match against curated phrase list
    if lowered in CLINICAL_PHRASES:
        return True

    # 2) All tokens are clinical vocabulary (e.g. "Treatment Completed" not in
    #    the phrase list but both words are clinical)
    tokens = lowered.split()
    return len(tokens) >= 2 and all(t in CLINICAL_SINGLE_WORDS for t in tokens)


# ---------------------------------------------------------------------------
# Context-aware clinical free-text patterns
# ---------------------------------------------------------------------------

_PATIENT_VARIANTS = r"(?:pat[ie]{0,2}[aie]?nt|paitent|ptient|pt|participant|subject)"

_EXPIRED_VARIANTS = r"exp(?:i(?:re?|er)|ri)(?:d|ed)?"

_CLINICAL_FREE_TEXT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        rf"^(?:.*\s)?(?:{_PATIENT_VARIANTS}\s+)?{_EXPIRED_VARIANTS}\s*$",
        re.I,
    ),
    re.compile(
        rf"^(?:.*\s)?(?:{_PATIENT_VARIANTS}\s+)?{_EXPIRED_VARIANTS}\s+on\b",
        re.I,
    ),
    re.compile(r"^(?:.*\s)?(?:died|death)\s*(?:on|at|in|due)?\b", re.I),
    re.compile(rf"(?:dots|card|handover|transfer)\b.*\b{_EXPIRED_VARIANTS}", re.I),
    re.compile(rf"^\s*{_EXPIRED_VARIANTS}\s*$", re.I),
]


def is_clinical_free_text(text: str) -> bool:
    """Return True if the entire free-text value is a clinical notation.

    Unlike :func:`is_clinical_phrase` (which checks two-word name-like
    matches), this function checks whether an **entire field value** is
    recognizable clinical free-text that should not be altered by the
    regex / Presidio sweep.
    """
    stripped = text.strip()
    if not stripped:
        return False
    return any(pat.search(stripped) for pat in _CLINICAL_FREE_TEXT_PATTERNS)


def looks_like_real_name(text: str) -> bool:
    """Return True if *text* looks like a real person name.

    A two-word capitalized string is considered a likely real name if:
      - At least one token is a known first name (Indian or English), OR
      - At least one token is a known last name

    AND:
      - The string is NOT a clinical phrase (checked first by caller)
    """
    tokens = [t.lower() for t in text.strip().split()]
    if not tokens:
        return False

    has_first = any(t in COMMON_FIRST_NAMES for t in tokens)
    has_last = any(t in COMMON_LAST_NAMES for t in tokens)

    return has_first or has_last
