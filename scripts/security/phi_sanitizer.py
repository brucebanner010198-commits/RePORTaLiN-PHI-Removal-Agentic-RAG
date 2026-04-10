"""Offline PHI sanitizer for dataset JSONL records.

Complete de-identification pipeline for clinical research data:

1. **File exclusion** — reject files matching staff/junk patterns.
2. **Column wipe** — drop staff/IT/system columns, signatures, initials,
   religion, caste, language, labour hours, place of death, lab tech IDs,
   duplicate subject IDs, batch/scan metadata, and timestamps entirely.
3. **Metadata passthrough** — pipeline-internal fields (_provenance,
   extraction_utc, etc.) are passed through untouched.
4. **Sequential tokenization** — replace subject IDs with sequential tokens
   (SUBJ-0001, SUBJ-0002, …) and family/facility IDs with a separate
   sequential series (FAM-0001, FAM-0002, …).
5. **Date jittering** — shift clinical dates by ±N days (deterministic per
   subject), with spurious midnight timestamps stripped from output.
6. **Age capping** — cap ages >89 → "90+".
7. **Small-cell suppression** — cap household contact counts to prevent
   re-identification via unique household demographics.
8. **DOB / death-date drop** — entire column removed (HIPAA Safe Harbor
   + DPDPA require full removal, not year-only masking).
9. **Generalization** — marital status and facility/hospital type mapped
   to broad categories.
10. **Education / job / income / labour hours drop** — entire columns
    removed (too identifying for re-identification risk).
11. **Field-name-aware pseudonymization** — names, lab IDs, national IDs.
12. **Regex / Presidio sweep** — catch remaining free-text PHI.
13. **Audit & reporting** — full audit trail with category counts.

Architecture:
  * Read RAW JSONL records from extraction temp dir.
  * Only transform source_type == "dataset". PDF + dictionary JSONL forwarded unchanged.
  * Use centralized PHI registry (:mod:`scripts.security.phi_rules`) for all rules.
  * Write sanitized JSONL to output/{study}/trio_bundle/datasets/.
  * Write audit report to output/{study}/audit/.
  * Encrypted mappings stored in output/{study}/keyvault/.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from tqdm import tqdm

from scripts.extraction.io.clinical_dates import (
    jitter_date as _io_jitter_date,
)
from scripts.extraction.io.clinical_dates import (
    value_looks_like_date as _value_looks_like_date,
)
from scripts.security.phi_rules import (
    AGE_CAP_LABEL,
    AGE_CAP_THRESHOLD,
    DATE_JITTER_DAYS,
    FACILITY_GENERALIZATION,
    MARITAL_GENERALIZATION,
    get_all_patterns,
    get_drop_columns,
    get_field_rules,
    get_file_exclusions,
    is_clinical_free_text,
    is_clinical_phrase,
    looks_like_real_name,
)
from scripts.security.vault import Keyvault
from scripts.utils import logging_system as log
from scripts.utils.logging_system import phi_audit_event

__all__ = ["PHISanitizerError", "sanitize_raw_jsonl"]


class PHISanitizerError(Exception):
    """Raised when the PHI sanitizer encounters an unrecoverable error."""


# ---------------------------------------------------------------------------
# Resolve default jurisdiction once at import time
# ---------------------------------------------------------------------------


def _resolve_default_jurisdiction() -> str:
    try:
        from config import PHI_JURISDICTION

        return str(PHI_JURISDICTION)
    except Exception:
        return "IN"


_DEFAULT_JURISDICTION: str = _resolve_default_jurisdiction()

# ---------------------------------------------------------------------------
# Optional Presidio import
# ---------------------------------------------------------------------------


def _init_presidio() -> Any:
    try:
        from presidio_analyzer import (  # type: ignore[import-untyped,import-not-found]
            AnalyzerEngine,
        )

        return AnalyzerEngine()
    except Exception:
        log.debug("Presidio AnalyzerEngine unavailable; falling back to regex-only sweep")
        return None


_presidio_analyzer: Any = _init_presidio()

# ---------------------------------------------------------------------------
# Compiled helpers
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Metadata keys that must NEVER be redacted
# ---------------------------------------------------------------------------
# Provenance / system metadata fields contain ISO-8601 timestamps and internal
# identifiers that are not PHI.  The regex sweep (especially INDIAN_PIN, which
# matches any 6-digit number) can corrupt fractional-second components of ISO
# timestamps (e.g. "2026-03-25T15:54:47.123456+00:00" → "[INDIAN_PIN-…]").
# We protect these by skipping redaction entirely for underscore-prefixed dict
# keys (pipeline internal) and known provenance field names.

_METADATA_PASSTHROUGH_KEYS: frozenset[str] = frozenset(
    {
        "_provenance",
        "_metadata",
        "extraction_utc",
        "source_file",
        "sheet_name",
        "row_index",
        "study_name",
        "sensitive",
        "pipeline_version",
        "source_type",
    }
)
"""Field names that are pipeline metadata — never contain PHI and must not be
redacted.  Includes both top-level underscore-prefixed keys and inner fields
of the ``_provenance`` dict."""

# Small-cell suppression threshold for contact/household counts
_SMALL_CELL_THRESHOLD: int = 5
"""Contact/household counts above this value are capped to this value
to prevent re-identification via unique household demographics."""

# ============================================================================
# Pseudonymization helpers
# ============================================================================


def _pseudo(value: str, phi_label: str, salt: str) -> str:
    """SHA-256 hash → 8-char uppercase hex tag, prefixed with label."""
    digest = hashlib.sha256(f"{salt}:{phi_label}:{value}".encode()).hexdigest()[:8].upper()
    return f"[{phi_label}-{digest}]"


def _field_action(
    field_name: str,
    rules: list[tuple[re.Pattern[str], str, str]],
) -> tuple[str, str] | None:
    """Return (PHI category, action) if *field_name* matches a known PHI field, else None."""
    for pattern, category, action in rules:
        if pattern.search(field_name):
            return category, action
    return None


# ============================================================================
# Date jittering — deterministic per-subject ±N day shift
# ============================================================================
# All date format parsing, M/D vs D/M resolution, jittering, and masking
# are delegated to scripts.extraction.io.clinical_dates.  The sanitizer only
# owns the subject-specific salt → jitter-days computation.


def _compute_jitter_days(subject_id: str, salt: str, max_days: int = DATE_JITTER_DAYS) -> int:
    """Compute a deterministic jitter offset in [-max_days, +max_days] for a subject.

    The same (subject_id, salt) pair always produces the same offset, ensuring
    all dates for a given subject are shifted by the same amount.
    """
    h = hashlib.sha256(f"{salt}:jitter:{subject_id}".encode()).hexdigest()
    # Use first 8 hex chars → 32-bit integer → map to [-max_days, +max_days]
    raw = int(h[:8], 16)
    offset = (raw % (2 * max_days + 1)) - max_days
    return offset


def _jitter_date(value: str, jitter_days: int, *, field_name: str | None = None) -> str:
    """Apply a day offset to a date/datetime string. Returns jittered string.

    Delegates to :func:`scripts.extraction.io.clinical_dates.jitter_date` for
    format-aware parsing (including per-variable M/D vs D/M resolution).
    Falls back to pseudonymization if the value cannot be parsed.
    """
    result = _io_jitter_date(value, jitter_days, field_name=field_name)
    if result is not None:
        return result
    return _pseudo(value.strip(), "DATE_UNPARSED", "fallback")


def _cap_age(
    value: str | int | float, threshold: int = AGE_CAP_THRESHOLD, label: str = AGE_CAP_LABEL
) -> str | int | float:
    """Cap numeric age values above *threshold* to *label*."""
    try:
        num = float(value)
        if num > threshold:
            return label
        # Preserve original type
        return value
    except (ValueError, TypeError):
        return value


# ============================================================================
# Generalization — map sensitive demographic values to broad categories
# ============================================================================

# Category → generalization lookup
_GENERALIZATION_MAPS: dict[str, dict[str, str]] = {
    "MARITAL_STATUS": MARITAL_GENERALIZATION,
    "FACILITY_TYPE": FACILITY_GENERALIZATION,
}


def _generalize_value(value: Any, phi_category: str) -> Any:
    """Map a sensitive demographic value to a broad category.

    Used for MARITAL_STATUS and FACILITY_TYPE (remaining generalize categories).

    Returns the mapped broad category, or a safe fallback if no mapping exists.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return value

    str_val = str(value).strip()
    lookup = _GENERALIZATION_MAPS.get(phi_category, {})

    # Try exact match (case-insensitive)
    mapped = lookup.get(str_val.lower())
    if mapped is not None:
        return mapped

    # ── MARITAL_STATUS: unmapped values → generalize to "Other" ──
    if phi_category == "MARITAL_STATUS":
        # Try substring matching for compound labels
        val_lower = str_val.lower()
        for key, cat in lookup.items():
            if key in val_lower:
                return cat
        return "Other"

    # ── FACILITY_TYPE: text matching → Government / Private / Other ──
    if phi_category == "FACILITY_TYPE":
        val_lower = str_val.lower()
        # Exact match first
        mapped = lookup.get(val_lower)
        if mapped is not None:
            return mapped
        # Substring matching for compound labels
        for key, cat in lookup.items():
            if key in val_lower:
                return cat
        return "Other"

    # Default fallback: return value unchanged
    return value


# ============================================================================
# Sequential tokenization
# ============================================================================


class _SequentialTokenizer:
    """Maintains a mapping of original IDs → sequential tokens within a run.

    Thread-safety: NOT thread-safe. Designed for single-threaded batch processing.
    """

    def __init__(self, prefix: str = "SUBJ") -> None:
        self._prefix = prefix
        self._map: dict[str, str] = {}
        self._counter: int = 0

    def tokenize(self, original: str) -> str:
        """Return the sequential token for *original*, creating one if new."""
        key = str(original).strip()
        if key not in self._map:
            self._counter += 1
            self._map[key] = f"{self._prefix}-{self._counter:04d}"
        return self._map[key]

    @property
    def mapping(self) -> dict[str, str]:
        """Return a copy of the original→token mapping."""
        return dict(self._map)

    @property
    def count(self) -> int:
        return self._counter


# ============================================================================
# Column drop checker
# ============================================================================


def _should_drop_column(col_name: str, drop_patterns: list[re.Pattern[str]]) -> bool:
    """Return True if *col_name* matches any drop-column pattern."""
    return any(pat.search(col_name) for pat in drop_patterns)


# ============================================================================
# File exclusion checker
# ============================================================================


def _should_exclude_file(filename: str, exclusion_patterns: list[re.Pattern[str]]) -> bool:
    """Return True if *filename* matches any file-exclusion pattern."""
    return any(pat.search(filename) for pat in exclusion_patterns)


# ============================================================================
# Regex + Presidio text redaction
# ============================================================================


def _redact_text(
    text: str,
    salt: str,
    *,
    presidio: bool = True,
    phi_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
    _acc: list[dict[str, str]] | None = None,
) -> tuple[str, list[dict[str, str]]]:
    """Run regex + optional Presidio over *text*, return (cleaned, findings)."""
    findings: list[dict[str, str]] = _acc if _acc is not None else []
    patterns = phi_patterns if phi_patterns is not None else get_all_patterns(_DEFAULT_JURISDICTION)

    # ── Early-out: clinical free-text protection ──
    # If the entire value is a recognisable clinical notation (e.g.
    # "PATIENT EXPIRED", "PATENT EXPIRD ON 29/09/18"), skip all regex and
    # Presidio processing.  This prevents corruption of death notations,
    # misspellings of "patient"/"expired", and embedded dates in those notes.
    if _acc is None and is_clinical_free_text(text):
        return text, findings

    # 1) Hard-coded patterns (authoritative) — recurse after each hit (offsets shift)
    for label, pat in patterns:
        m = pat.search(text)
        if m:
            matched_text = m.group()

            # ── Clinical allow-list guard for name-like patterns ──
            # The PERSON_NAME and PERSON_NAME_PREFIX regexes are intentionally
            # broad (any two capitalized words).  Before flagging, check whether
            # the matched text is a known clinical phrase or composed entirely
            # of clinical vocabulary.  If so, skip this match and continue to
            # the next pattern.  Real names (Indian or English) are confirmed
            # via the curated name lists.
            if label in ("PERSON_NAME", "PERSON_NAME_PREFIX"):
                if is_clinical_phrase(matched_text):
                    continue  # skip — this is clinical vocabulary, not a name
                if label == "PERSON_NAME" and not looks_like_real_name(matched_text):
                    continue  # ambiguous two-word match, not in name lists → skip

            findings.append(
                {
                    "category": label,
                    "original_hash": hashlib.sha256(matched_text.encode()).hexdigest()[:12],
                }
            )
            text = text[: m.start()] + _pseudo(matched_text, label, salt) + text[m.end() :]
            return _redact_text(text, salt, presidio=presidio, phi_patterns=patterns, _acc=findings)

    # 2) Presidio (supporting layer) — only after all regex passes are stable
    if presidio and _presidio_analyzer is not None:
        # Skip Presidio entirely for clinical free-text (e.g. death notations)
        if is_clinical_free_text(text):
            return text, findings
        results = _presidio_analyzer.analyze(text=text, language="en")
        for r in sorted(results, key=lambda x: x.start, reverse=True):
            if r.score < 0.6:
                continue
            matched = text[r.start : r.end]
            # Apply clinical allow-list guard to Presidio PERSON detections too
            if r.entity_type == "PERSON" and is_clinical_phrase(matched):
                continue
            if r.entity_type == "PERSON" and not looks_like_real_name(matched):
                continue
            findings.append(
                {
                    "category": r.entity_type,
                    "original_hash": hashlib.sha256(matched.encode()).hexdigest()[:12],
                }
            )
            text = text[: r.start] + _pseudo(matched, r.entity_type, salt) + text[r.end :]

    return text, findings


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


# ============================================================================
# Record sanitizer — applies all action types
# ============================================================================


def _sanitize_record(
    record: dict[str, Any],
    salt: str,
    *,
    presidio: bool = True,
    field_rules: list[tuple[re.Pattern[str], str, str]] | None = None,
    phi_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
    drop_patterns: list[re.Pattern[str]] | None = None,
    subject_tokenizer: _SequentialTokenizer | None = None,
    family_tokenizer: _SequentialTokenizer | None = None,
    jitter_days: int | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]], list[str]]:
    """Sanitize all values in a record using multi-layer de-identification.

    Returns (sanitized_record, findings, dropped_columns).

    Layers (in order):
      0.  Column drop: remove staff/IT/system columns entirely.
      0b. Metadata passthrough: skip pipeline-internal fields (_provenance, etc.).
      1.  Sequential tokenization: subject IDs → SUBJ-0001, SUBJ-0002.
      1b. Family/facility tokenization: FID → FAM-0001, FAM-0002.
      1c. Small-cell suppression: cap contact/household counts at threshold.
      2.  Date jittering: clinical dates shifted by ±N days (deterministic).
      3.  Age capping: ages >89 → "90+".
      4.  Column drop for DOB, death dates, redundant IDs, timestamps, etc.
      4b. Generalize: marital status, facility type → broad categories.
      6.  Pseudonymize: names, lab IDs.
      7.  Keep as-is (clinical indicators).
      8.  Regex / Presidio text sweep: catch remaining free-text PHI.
    """
    rules = field_rules if field_rules is not None else get_field_rules(_DEFAULT_JURISDICTION)
    patterns = phi_patterns if phi_patterns is not None else get_all_patterns(_DEFAULT_JURISDICTION)
    drops = drop_patterns if drop_patterns is not None else get_drop_columns(_DEFAULT_JURISDICTION)

    all_findings: list[dict[str, str]] = []
    dropped_columns: list[str] = []
    sanitized: dict[str, Any] = {}

    for key, val in record.items():
        # --- Layer 0: Column drop ---
        if _should_drop_column(key, drops):
            dropped_columns.append(key)
            all_findings.append(
                {
                    "category": "DROPPED_COLUMN",
                    "original_hash": hashlib.sha256(key.encode()).hexdigest()[:12],
                }
            )
            continue

        # --- Metadata passthrough ---
        # Pipeline-internal keys (underscore-prefixed or in the explicit set)
        # are never PHI.  Pass them through untouched to prevent regex
        # corruption of ISO timestamps and other system metadata.
        if key.startswith("_") or key in _METADATA_PASSTHROUGH_KEYS:
            if isinstance(val, dict):
                # Shallow copy nested metadata dicts as-is (no redaction)
                sanitized[key] = dict(cast(dict[str, Any], val))
            else:
                sanitized[key] = val
            continue

        # Recurse into nested dicts (non-metadata)
        if isinstance(val, dict):
            inner, findings, inner_dropped = _sanitize_record(
                cast(dict[str, Any], val),
                salt,
                presidio=presidio,
                field_rules=rules,
                phi_patterns=patterns,
                drop_patterns=drops,
                subject_tokenizer=subject_tokenizer,
                family_tokenizer=family_tokenizer,
                jitter_days=jitter_days,
            )
            sanitized[key] = inner
            all_findings.extend(findings)
            dropped_columns.extend(inner_dropped)
            continue

        # Check field rule
        action_result = _field_action(key, rules)

        if action_result:
            phi_cat, action = action_result

            # --- Layer 1: Sequential tokenization ---
            if action == "tokenize":
                if subject_tokenizer is not None and isinstance(val, str | int | float):
                    str_val = str(val).strip()
                    if str_val:
                        token = subject_tokenizer.tokenize(str_val)
                        all_findings.append(
                            {
                                "category": phi_cat,
                                "original_hash": hashlib.sha256(str_val.encode()).hexdigest()[:12],
                            }
                        )
                        sanitized[key] = token
                    else:
                        sanitized[key] = val
                else:
                    sanitized[key] = val
                continue

            # --- Layer 1b: Family/facility sequential tokenization ---
            # FID and facility IDs are tokenized separately (FAM-0001, …)
            # to break the link to original values while preserving grouping.
            if action == "tokenize_family":
                if family_tokenizer is not None and isinstance(val, str | int | float):
                    str_val = str(val).strip()
                    if str_val:
                        token = family_tokenizer.tokenize(str_val)
                        all_findings.append(
                            {
                                "category": phi_cat,
                                "original_hash": hashlib.sha256(str_val.encode()).hexdigest()[:12],
                            }
                        )
                        sanitized[key] = token
                    else:
                        sanitized[key] = val
                else:
                    sanitized[key] = val
                continue

            # --- Layer 1c: Small-cell suppression (contact/household counts) ---
            # Cap counts above a threshold to prevent re-identification via
            # unique household demographics.
            if action == "suppress_small_cell":
                if isinstance(val, int | float):
                    capped = min(int(val), _SMALL_CELL_THRESHOLD)
                    if capped != int(val):
                        all_findings.append(
                            {
                                "category": phi_cat,
                                "original_hash": hashlib.sha256(str(val).encode()).hexdigest()[:12],
                            }
                        )
                    sanitized[key] = capped
                elif isinstance(val, str) and val.strip():
                    try:
                        num = int(float(val))
                        capped = min(num, _SMALL_CELL_THRESHOLD)
                        if capped != num:
                            all_findings.append(
                                {
                                    "category": phi_cat,
                                    "original_hash": hashlib.sha256(val.encode()).hexdigest()[:12],
                                }
                            )
                        sanitized[key] = capped
                    except (ValueError, TypeError):
                        sanitized[key] = val
                else:
                    sanitized[key] = val
                continue

            # --- Layer 2: Date jittering ---
            if action == "jitter":
                # Stringify non-string values (e.g. integer-encoded dates like 27092017)
                str_val = str(val).strip() if val is not None else ""
                if str_val and jitter_days is not None:
                    jittered = _jitter_date(str_val, jitter_days, field_name=key)
                    all_findings.append(
                        {
                            "category": phi_cat,
                            "original_hash": hashlib.sha256(str_val.encode()).hexdigest()[:12],
                        }
                    )
                    sanitized[key] = jittered
                elif str_val:
                    # No jitter available (no subject ID) — pseudonymize as fallback
                    all_findings.append(
                        {
                            "category": phi_cat,
                            "original_hash": hashlib.sha256(str_val.encode()).hexdigest()[:12],
                        }
                    )
                    sanitized[key] = _pseudo(str_val, phi_cat, salt)
                else:
                    sanitized[key] = val
                continue

            # --- Layer 3: Age capping ---
            if action == "cap":
                age_capped = _cap_age(val)
                if age_capped != val:
                    all_findings.append(
                        {
                            "category": phi_cat,
                            "original_hash": hashlib.sha256(str(val).encode()).hexdigest()[:12],
                        }
                    )
                sanitized[key] = age_capped
                continue

            # --- Layer 4: Drop (DOB, death dates, timestamps, etc.) ---
            if action == "drop":
                dropped_columns.append(key)
                all_findings.append(
                    {
                        "category": f"DROPPED_{phi_cat}",
                        "original_hash": hashlib.sha256(key.encode()).hexdigest()[:12],
                    }
                )
                continue

            # --- Layer 5b: Generalize (sensitive demographics → broad categories) ---
            if action == "generalize":
                generalized = _generalize_value(val, phi_cat)
                if generalized != val:
                    all_findings.append(
                        {
                            "category": f"GENERALIZED_{phi_cat}",
                            "original_hash": hashlib.sha256(str(val).encode()).hexdigest()[:12],
                        }
                    )
                sanitized[key] = generalized
                continue

            # --- Layer 6: Pseudonymize (default for "pseudo" action) ---
            if action == "pseudo":
                # Stringify non-string values (int/float IDs, coded values)
                str_val = str(val).strip() if val is not None else ""
                if str_val:
                    all_findings.append(
                        {
                            "category": phi_cat,
                            "original_hash": hashlib.sha256(str_val.encode()).hexdigest()[:12],
                        }
                    )
                    sanitized[key] = _pseudo(str_val, phi_cat, salt)
                else:
                    sanitized[key] = val
                continue

            # --- Layer 8: Keep as-is (clinical indicators, categorical fields) ---
            if action == "keep":
                sanitized[key] = val
                continue

        # No field rule matched — check for non-string types
        if not isinstance(val, str):
            sanitized[key] = val
            continue

        # Check if value looks like a date even if field name wasn't matched.
        # Jitter if possible (preserves clinical utility), pseudo only as
        # last resort when no subject-specific jitter offset is available.
        if _value_looks_like_date(val):
            all_findings.append(
                {
                    "category": "DATE_VALUE",
                    "original_hash": hashlib.sha256(val.encode()).hexdigest()[:12],
                }
            )
            if jitter_days is not None:
                sanitized[key] = _jitter_date(val, jitter_days, field_name=key)
            else:
                sanitized[key] = _pseudo(val, "DATE_VALUE", salt)
            continue

        # --- Layer 9: Regex + Presidio text-pattern matching ---
        cleaned, findings = _redact_text(val, salt, presidio=presidio, phi_patterns=patterns)
        sanitized[key] = cleaned
        all_findings.extend(findings)

    return sanitized, all_findings, dropped_columns


# ============================================================================
# Public API
# ============================================================================


def sanitize_raw_jsonl(
    raw_dir: str | Path,
    clean_jsonl_dir: str | Path,
    audit_dir: str | Path,
    keyvault_dir: str | Path,
    *,
    salt: str | None = None,
    presidio: bool = True,
    jurisdiction: str | None = None,
) -> dict[str, Any]:
    """Read RAW JSONL, sanitize dataset records, forward non-PHI sources as-is.

    This is the main entry point for the de-identification pipeline.

    Dataset records (under cleaned/ and original/ subdirs) are sanitized
    through all layers: column drops, sequential tokenization, date jittering,
    age capping, DOB/death-date drop, pseudonymization, and regex sweep.

    PDF and dictionary records are forwarded unchanged — they have no PHI.

    Args:
        raw_dir: Path containing raw *.jsonl files.
        clean_jsonl_dir: Output directory for clean JSONL (output/{study}/trio_bundle/).
        audit_dir: Output directory for PHI audit report (output/{study}/audit/).
        keyvault_dir: Keyvault directory (output/{study}/keyvault/).
        salt: Pseudonymization salt. Auto-generated if None.
        presidio: Run Presidio as supporting layer. Default True.
        jurisdiction: ISO 3166-1 alpha-2 country code ("IN" or "US").

    Returns:
        Audit summary dict (also written to audit_dir/phi_report.json).
    """
    raw_dir = Path(raw_dir)
    clean_jsonl_dir = Path(clean_jsonl_dir)
    audit_dir = Path(audit_dir)
    clean_jsonl_dir.mkdir(parents=True, exist_ok=True)
    audit_dir.mkdir(parents=True, exist_ok=True)

    # Resolve jurisdiction for this run
    jur = (jurisdiction or _DEFAULT_JURISDICTION).upper()
    run_field_rules = get_field_rules(jur)
    run_phi_patterns = get_all_patterns(jur)
    run_drop_columns = get_drop_columns(jur)
    run_file_exclusions = get_file_exclusions()

    run_salt = salt or secrets.token_hex(16)
    vault = Keyvault(keyvault_dir)

    # Sequential tokenizers — shared across all files in this run
    subject_tokenizer = _SequentialTokenizer(prefix="SUBJ")
    family_tokenizer = _SequentialTokenizer(prefix="FAM")

    # Audit accumulators
    counts_by_cat: dict[str, int] = {}
    total_redactions = 0
    records_processed = 0
    files_processed = 0
    files_excluded = 0
    columns_dropped_total = 0
    input_hashes: dict[str, str] = {}
    output_hashes: dict[str, str] = {}
    mapping_log: dict[str, str] = {}
    columns_dropped_set: set[str] = set()

    jsonl_files = sorted(raw_dir.glob("**/*.jsonl"))
    if not jsonl_files:
        jsonl_files = sorted(raw_dir.glob("*.jsonl"))

    log.info(
        "PHI sanitizer: %d JSONL file(s) to process in %s (jurisdiction=%s)",
        len(jsonl_files),
        raw_dir,
        jur,
    )

    for src in tqdm(
        jsonl_files,
        desc="Sanitizing files",
        unit="file",
        file=sys.stdout,
        dynamic_ncols=True,
        leave=True,
        bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]",
    ):
        rel = src.relative_to(raw_dir)

        # --- File exclusion check ---
        if _should_exclude_file(src.name, run_file_exclusions):
            log.info("Excluding file (matches exclusion pattern): %s", rel)
            files_excluded += 1
            continue

        input_hashes[src.name] = _sha256_file(src)
        files_processed += 1

        # Skip files already in the trio_bundle, keyvault, index, or chunks
        rel_parts = rel.parts
        if rel_parts and rel_parts[0] in ("trio_bundle", "keyvault", "index", "chunks", "clean"):
            log.debug("Skipping already-processed file: %s", rel)
            files_processed -= 1
            continue

        # Determine source type: dataset (needs sanitization) or non-PHI (forward as-is)
        is_dataset = len(rel_parts) >= 2 and (
            (rel_parts[0] == "datasets" and rel_parts[1] in ("cleaned", "original"))
            or rel_parts[0] in ("cleaned", "original")
        )
        is_pdf = "pdf_extractions" in rel_parts

        if is_pdf:
            filename = rel_parts[-1] if rel_parts else src.name
            dst = clean_jsonl_dir / "pdf_extractions" / filename
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.resolve() != dst.resolve():
                shutil.copy2(src, dst)
            output_hashes[dst.name] = _sha256_file(dst)
            continue

        if not is_dataset:
            dst = clean_jsonl_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.resolve() != dst.resolve():
                shutil.copy2(src, dst)
            output_hashes[dst.name] = _sha256_file(dst)
            continue

        # ── Dataset file — full de-identification pipeline ──
        ds_filename = rel_parts[-1] if rel_parts else src.name
        clean_rel = Path("datasets") / ds_filename
        dst = clean_jsonl_dir / clean_rel
        dst.parent.mkdir(parents=True, exist_ok=True)

        # First pass: read all records to discover subject IDs for jitter computation
        all_records: list[dict[str, Any]] = []
        with open(src, encoding="utf-8") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line:
                    continue
                all_records.append(json.loads(line))

        # Pre-compute jitter days per subject using the first SUBJID-like field found
        subject_id_key = _find_subject_id_key(all_records, run_field_rules)

        out_lines: list[str] = []
        for record in tqdm(
            all_records,
            desc=f"  Records: {src.name}",
            unit="rec",
            file=sys.stdout,
            dynamic_ncols=True,
            leave=False,
            bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]",
        ):
            # Determine subject-specific jitter
            jitter = None
            if subject_id_key and subject_id_key in record:
                subj_val = str(record[subject_id_key]).strip()
                if subj_val:
                    jitter = _compute_jitter_days(subj_val, run_salt)

            record, findings, dropped = _sanitize_record(
                record,
                run_salt,
                presidio=presidio,
                field_rules=run_field_rules,
                phi_patterns=run_phi_patterns,
                drop_patterns=run_drop_columns,
                subject_tokenizer=subject_tokenizer,
                family_tokenizer=family_tokenizer,
                jitter_days=jitter,
            )
            for col in dropped:
                columns_dropped_set.add(col)
                columns_dropped_total += 1
            for f in findings:
                cat = f["category"]
                counts_by_cat[cat] = counts_by_cat.get(cat, 0) + 1
                total_redactions += 1
                mapping_log[f"redaction_{total_redactions}"] = f["original_hash"]
            records_processed += 1
            out_lines.append(json.dumps(record, ensure_ascii=False))

        mpath_dir = dst.parent
        mpath_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=mpath_dir, delete=False, encoding="utf-8") as tmp:
            tmp.write("\n".join(out_lines) + "\n")
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp_name = tmp.name
        try:
            os.replace(tmp_name, dst)
        except Exception:
            with contextlib.suppress(OSError):
                os.remove(tmp_name)
            raise
        output_hashes[dst.name] = _sha256_file(dst)

    # Store full forward mappings + salt in keyvault (AES-256-GCM encrypted).
    #
    # SECURITY NOTE: Original IDs are stored in plaintext INSIDE the encrypted
    # artifact.  This is intentional — the entire vault_data dict is encrypted
    # with AES-256-GCM before touching disk.  Without the .vault_key, decryption
    # is mathematically impossible (2²⁵⁶ keyspace).  Storing plaintext originals
    # inside the encrypted envelope enables the Rectifier to perform genuine
    # re-identification when legally required (e.g. adverse-event follow-up).
    #
    # Previously, original IDs were SHA-256-hashed before storage, making
    # re-identification impossible even WITH the vault key — defeating the
    # purpose of the keyvault.
    vault_data: dict[str, Any] = {
        "salt": run_salt,
        "salt_hash": hashlib.sha256(run_salt.encode()).hexdigest(),
        "mappings": mapping_log,
    }
    # Store subject tokenizer mapping (full forward mapping, encrypted at rest)
    if subject_tokenizer.count > 0:
        vault_data["subject_token_mapping"] = dict(subject_tokenizer.mapping)
    if family_tokenizer.count > 0:
        vault_data["family_token_mapping"] = dict(family_tokenizer.mapping)
    vault.save("phi_mapping", vault_data)

    # Build audit report
    audit: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "jurisdiction": jur,
        "pipeline_version": "2.0",
        "files_processed": files_processed,
        "files_excluded": files_excluded,
        "records_sanitized": records_processed,
        "total_redactions": total_redactions,
        "columns_dropped_total": columns_dropped_total,
        "columns_dropped_unique": sorted(columns_dropped_set),
        "subjects_tokenized": subject_tokenizer.count,
        "counts_by_category": counts_by_cat,
        "input_hashes": input_hashes,
        "output_hashes": output_hashes,
        "config": {
            "date_jitter_max_days": DATE_JITTER_DAYS,
            "age_cap_threshold": AGE_CAP_THRESHOLD,
            "age_cap_label": AGE_CAP_LABEL,
        },
    }
    audit_path = audit_dir / "phi_report.json"
    audit_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=audit_dir, delete=False, encoding="utf-8") as tmp:
        tmp.write(json.dumps(audit, indent=2, ensure_ascii=False))
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_name = tmp.name
    try:
        os.replace(tmp_name, audit_path)
    except Exception:
        with contextlib.suppress(OSError):
            os.remove(tmp_name)
        raise

    log.success(
        "PHI sanitizer complete: %d files (%d excluded), %d records, %d redactions, "
        "%d columns dropped, %d subjects tokenized (jurisdiction=%s)",
        files_processed,
        files_excluded,
        records_processed,
        total_redactions,
        columns_dropped_total,
        subject_tokenizer.count,
        jur,
    )

    log.success("PHI Sanitization complete")
    log.info("%d records sanitized across %d files", records_processed, files_processed)
    log.info("%d redactions applied, %d columns dropped", total_redactions, columns_dropped_total)
    log.info("%d subjects tokenized", subject_tokenizer.count)
    log.info("Clean datasets → %s", clean_jsonl_dir / "datasets")
    log.info("Audit report → %s", audit_path)
    log.info("Keyvault → %s", keyvault_dir)

    phi_audit_event(
        "sanitize_run",
        jurisdiction=jur,
        redactions=total_redactions,
        detail=(
            f"{files_processed} files, {records_processed} records, "
            f"{columns_dropped_total} cols dropped, {subject_tokenizer.count} subjects tokenized"
        ),
    )

    return audit


# ============================================================================
# Helpers
# ============================================================================


def _find_subject_id_key(
    records: list[dict[str, Any]],
    field_rules: list[tuple[re.Pattern[str], str, str]],
) -> str | None:
    """Find the first column name that matches a 'tokenize' action (subject ID).

    Scans the first record's keys to find the primary subject identifier.
    """
    if not records:
        return None
    first = records[0]
    for key in first:
        result = _field_action(key, field_rules)
        if result and result[1] == "tokenize":
            return key
    return None
