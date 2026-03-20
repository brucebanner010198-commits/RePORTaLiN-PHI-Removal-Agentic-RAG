"""Offline PHI sanitizer for dataset JSONL records.

Phase 3.1 / 3.3 (main.instructions.md §3.1, §3.3):
  * Read RAW JSONL records; only transform source_type == "dataset".
  * Use centralized PHI registry (:mod:`scripts.security.phi_rules`) for
    jurisdiction-aware regex patterns + optional Presidio supporting layer.
  * Apply **field-name-aware** clinical PHI detection for India DPDPA /
    US HIPAA compliance (configurable via ``config.PHI_JURISDICTION``).
  * Apply deterministic pseudonymization.
  * Write sanitized JSONL to output/{study}/trio_bundle/ and audit report to output/{study}/audit/.
  * Forward PDF + dictionary JSONL unchanged.

Field-Name-Aware Sanitization:
  Clinical datasets encode PHI in structured fields whose *names* carry semantics
  (e.g. IS_BIRTHDAT, SUBJID, IS_INIT, IS_MUNIC).  Pure regex on free text misses
  these because dates in ``YYYY-MM-DD HH:MM:SS`` format, short initials, and
  Indian city names don't match US-centric patterns.  The field-name layer
  pseudonymizes values based on field semantics, **before** the generic regex
  pass cleans up anything remaining.

Jurisdiction support:
  Default jurisdiction is loaded from :data:`config.PHI_JURISDICTION` (``"IN"``).
  Callers can override per-call via the ``jurisdiction`` keyword argument of
  :func:`sanitize_raw_jsonl`.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.security.keyvault import Keyvault
from scripts.security.phi_gate import _PRESIDIO_READY
from scripts.security.phi_rules import get_all_patterns, get_field_rules
from scripts.utils import logging_system as log
from scripts.utils.logging_system import phi_audit_event

__all__ = ["PHISanitizerError", "sanitize_raw_jsonl"]


class PHISanitizerError(Exception):
    """Raised when the PHI sanitizer encounters an unrecoverable error."""


# ---------------------------------------------------------------------------
# Resolve default jurisdiction once at import time
# ---------------------------------------------------------------------------
try:
    from config import PHI_JURISDICTION as _DEFAULT_JURISDICTION
except Exception:  # noqa: BLE001
    _DEFAULT_JURISDICTION = "IN"

# ---------------------------------------------------------------------------
# Optional Presidio import
# ---------------------------------------------------------------------------
_presidio_analyzer = None
if _PRESIDIO_READY:
    try:
        from presidio_analyzer import AnalyzerEngine

        _presidio_analyzer = AnalyzerEngine()
    except Exception:  # noqa: BLE001
        pass

# ---------------------------------------------------------------------------
# Field-name-aware PHI rules — loaded from centralized registry
# ---------------------------------------------------------------------------
# Default rules loaded at import time for the configured jurisdiction.
# Callers can override by passing ``jurisdiction`` to :func:`sanitize_raw_jsonl`.

_FIELD_PHI_RULES = get_field_rules(_DEFAULT_JURISDICTION)

# Combined regex patterns for offline redaction (blocking + warn, default jurisdiction)
_PHI_PATTERNS = get_all_patterns(_DEFAULT_JURISDICTION)

# Regex for ISO datetime values: 2014-07-24 00:00:00
_ISO_DATETIME_RE = re.compile(
    r"^(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
    r"(?:\s+\d{2}:\d{2}:\d{2})?$"
)

# Regex for M/D/Y datetime with time: 07/30/2014 10:10:41 AM
_MDY_DATETIME_RE = re.compile(
    r"^\d{1,2}/\d{1,2}/\d{2,4}(?:\s+\d{1,2}:\d{2}:\d{2}(?:\s*[AP]M)?)?$",
    re.I,
)


def _pseudo(value: str, phi_label: str, salt: str) -> str:
    """SHA-256 hash → 8-char uppercase hex tag, prefixed with label."""
    digest = hashlib.sha256(f"{salt}:{phi_label}:{value}".encode()).hexdigest()[:8].upper()
    return f"[{phi_label}-{digest}]"


def _field_is_phi(
    field_name: str,
    rules: list[tuple[re.Pattern[str], str]] | None = None,
) -> str | None:
    """Return PHI category if *field_name* matches a known PHI field pattern, else None."""
    for pattern, category in rules if rules is not None else _FIELD_PHI_RULES:
        if pattern.search(field_name):
            return category
    return None


def _value_looks_like_date(value: str) -> bool:
    """Return True if *value* looks like a date/datetime string."""
    return bool(_ISO_DATETIME_RE.match(value.strip()) or _MDY_DATETIME_RE.match(value.strip()))


def _redact_text(
    text: str,
    salt: str,
    *,
    presidio: bool = True,
    phi_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
    _acc: list[dict[str, str]] | None = None,
) -> tuple[str, list[dict[str, str]]]:
    """Run regex + optional Presidio over *text*, return (cleaned, findings).

    Args:
        text: The string to scan and redact.
        salt: Pseudonymization salt.
        presidio: Run Presidio as a supporting layer.
        phi_patterns: Pattern list to use. Defaults to module-level
            ``_PHI_PATTERNS`` (loaded for the configured jurisdiction).
    """
    findings: list[dict[str, str]] = _acc if _acc is not None else []
    patterns = phi_patterns if phi_patterns is not None else _PHI_PATTERNS

    # 1) Hard-coded patterns (authoritative) — recurse after each hit (offsets shift)
    for label, pat in patterns:
        m = pat.search(text)
        if m:
            findings.append(
                {
                    "category": label,
                    "original_hash": hashlib.sha256(m.group().encode()).hexdigest()[:12],
                }
            )
            text = text[: m.start()] + _pseudo(m.group(), label, salt) + text[m.end() :]
            return _redact_text(text, salt, presidio=presidio, phi_patterns=patterns, _acc=findings)

    # 2) Presidio (supporting layer) — only after all regex passes are stable
    if presidio and _presidio_analyzer is not None:
        results = _presidio_analyzer.analyze(text=text, language="en")
        for r in sorted(results, key=lambda x: x.start, reverse=True):
            if r.score < 0.6:
                continue
            matched = text[r.start : r.end]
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


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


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

    Dataset records (under cleaned/ and original/ subdirs) are sanitized.
    PDF and dictionary records are forwarded unchanged — they have no PHI.
    PDF extractions are written flat (no cleaned/original split).

    Args:
        raw_dir: Path containing raw *.jsonl files (output/{study}/).
        clean_jsonl_dir: Output directory for clean JSONL (output/{study}/trio_bundle/).
        audit_dir: Output directory for PHI audit report (output/{study}/audit/).
        keyvault_dir: Keyvault directory (output/{study}/keyvault/).
        salt: Pseudonymization salt. Auto-generated if None.
        presidio: Run Presidio as supporting layer. Default True.
        jurisdiction: ISO 3166-1 alpha-2 country code (``"IN"`` or ``"US"``).
            Defaults to :data:`config.PHI_JURISDICTION`.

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

    run_salt = salt or secrets.token_hex(16)
    vault = Keyvault(keyvault_dir)

    # Audit accumulators
    counts_by_cat: dict[str, int] = {}
    total_redactions = 0
    records_processed = 0
    files_processed = 0
    input_hashes: dict[str, str] = {}
    output_hashes: dict[str, str] = {}
    mapping_log: dict[str, str] = {}

    jsonl_files = sorted(raw_dir.glob("**/*.jsonl"))
    if not jsonl_files:
        jsonl_files = sorted(raw_dir.glob("*.jsonl"))

    log.info(
        "PHI sanitizer: %d JSONL file(s) to process in %s (jurisdiction=%s)",
        len(jsonl_files),
        raw_dir,
        jur,
    )

    for src in jsonl_files:
        input_hashes[src.name] = _sha256_file(src)
        rel = src.relative_to(raw_dir)
        files_processed += 1

        # Skip files already in the trio_bundle, keyvault, index, or chunks
        # (they would be picked up when raw_dir is the entire study output root)
        rel_parts = rel.parts
        if rel_parts and rel_parts[0] in ("trio_bundle", "keyvault", "index", "chunks", "clean"):
            log.debug("Skipping already-processed file: %s", rel)
            files_processed -= 1
            continue

        # Determine if this file is from a dataset path (needs sanitization)
        # or a non-PHI path (PDF/dictionary — forward as-is, flat structure)
        # Dataset files live under original/ and cleaned/ subdirectories.
        # When raw_dir is output/{STUDY}/datasets/, rel_parts[0] is the subdir.
        # When raw_dir is output/{STUDY}/, rel_parts starts with "datasets/".
        is_dataset = len(rel_parts) >= 2 and (
            # raw_dir = output/{STUDY}/ → rel = datasets/original/foo.jsonl
            (rel_parts[0] == "datasets" and rel_parts[1] in ("cleaned", "original"))
            # raw_dir = output/{STUDY}/datasets/ → rel = original/foo.jsonl
            or rel_parts[0] in ("cleaned", "original")
        )
        is_pdf = "pdf_extractions" in rel_parts

        if is_pdf:
            # Forward flat PDF JSONL as-is (no subdirectory split)
            dst = clean_jsonl_dir / "pdf_extractions" / rel_parts[-1]
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.resolve() != dst.resolve():
                shutil.copy2(src, dst)
            output_hashes[dst.name] = _sha256_file(dst)
            continue

        if not is_dataset:
            # Unknown path structure — forward as-is preserving relative path
            dst = clean_jsonl_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.resolve() != dst.resolve():
                shutil.copy2(src, dst)
            output_hashes[dst.name] = _sha256_file(dst)
            continue

        # Dataset file — sanitize
        # All sanitized datasets go to datasets/ under clean_jsonl_dir (the trio bundle),
        # so they are consolidated with dictionary + PDF in the Trio bundle.
        clean_rel = Path("datasets") / rel_parts[-1]
        dst = clean_jsonl_dir / clean_rel
        dst.parent.mkdir(parents=True, exist_ok=True)

        out_lines: list[str] = []
        with open(src, encoding="utf-8") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line:
                    continue
                record: dict[str, Any] = json.loads(line)
                record, findings = _sanitize_record(
                    record,
                    run_salt,
                    presidio=presidio,
                    field_rules=run_field_rules,
                    phi_patterns=run_phi_patterns,
                )
                for f in findings:
                    cat = f["category"]
                    counts_by_cat[cat] = counts_by_cat.get(cat, 0) + 1
                    total_redactions += 1
                    mapping_log[f"redaction_{total_redactions}"] = f["original_hash"]
                records_processed += 1
                out_lines.append(json.dumps(record, ensure_ascii=False))

        dst.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
        output_hashes[dst.name] = _sha256_file(dst)

    # Store mapping hashes in keyvault (encrypted)
    if mapping_log:
        vault.save(
            "phi_mapping",
            {"salt_hash": hashlib.sha256(run_salt.encode()).hexdigest(), "mappings": mapping_log},
        )

    # Build audit report
    audit: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "jurisdiction": jur,
        "files_processed": files_processed,
        "records_sanitized": records_processed,
        "total_redactions": total_redactions,
        "counts_by_category": counts_by_cat,
        "input_hashes": input_hashes,
        "output_hashes": output_hashes,
    }
    audit_path = audit_dir / "phi_report.json"
    audit_path.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")

    log.success(
        "PHI sanitizer complete: %d files, %d records, %d redactions (jurisdiction=%s)",
        files_processed,
        records_processed,
        total_redactions,
        jur,
    )

    # Emit structured PHI audit event for the full sanitization run
    phi_audit_event(
        "sanitize_run",
        jurisdiction=jur,
        redactions=total_redactions,
        detail=f"{files_processed} files, {records_processed} records",
    )

    return audit


def _sanitize_record(
    record: dict[str, Any],
    salt: str,
    *,
    presidio: bool = True,
    field_rules: list[tuple[re.Pattern[str], str]] | None = None,
    phi_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Sanitize all values in a record using field-name-aware + regex layers.

    Layer 1 (field-name-aware):
      If the field name matches a known PHI pattern (SUBJID, BIRTHDAT, INIT,
      MUNIC, clinical dates, etc.) the entire value is pseudonymized regardless
      of its textual format.  This catches structured clinical fields that
      pure regex cannot handle (e.g. ``"1979-06-16 00:00:00"`` in IS_BIRTHDAT).

    Layer 2 (regex / Presidio):
      For all other string values, run the existing regex + optional Presidio
      pattern matching to catch any remaining free-text PHI.

    Args:
        record: A single JSONL record (dict).
        salt: Pseudonymization salt.
        presidio: Run Presidio supporting layer.
        field_rules: Jurisdiction-aware field-name rules. Defaults to module-level.
        phi_patterns: Jurisdiction-aware regex patterns. Defaults to module-level.
    """
    rules = field_rules if field_rules is not None else _FIELD_PHI_RULES
    patterns = phi_patterns if phi_patterns is not None else _PHI_PATTERNS
    all_findings: list[dict[str, str]] = []
    sanitized: dict[str, Any] = {}

    for key, val in record.items():
        if isinstance(val, dict):
            inner, findings = _sanitize_record(
                val, salt, presidio=presidio, field_rules=rules, phi_patterns=patterns
            )
            sanitized[key] = inner
            all_findings.extend(findings)
            continue

        if not isinstance(val, str):
            # Numerics, booleans, None — pass through
            sanitized[key] = val
            continue

        # --- Layer 1: field-name-aware PHI detection ---
        phi_cat = _field_is_phi(key, rules)
        if phi_cat:
            # Field name is a known PHI carrier → pseudonymize whole value
            all_findings.append(
                {
                    "category": phi_cat,
                    "original_hash": hashlib.sha256(val.encode()).hexdigest()[:12],
                }
            )
            sanitized[key] = _pseudo(val, phi_cat, salt)
            continue

        # Check if value looks like a date even if field name wasn't matched
        if _value_looks_like_date(val):
            all_findings.append(
                {
                    "category": "DATE_VALUE",
                    "original_hash": hashlib.sha256(val.encode()).hexdigest()[:12],
                }
            )
            sanitized[key] = _pseudo(val, "DATE_VALUE", salt)
            continue

        # --- Layer 2: regex + Presidio text-pattern matching ---
        cleaned, findings = _redact_text(val, salt, presidio=presidio, phi_patterns=patterns)
        sanitized[key] = cleaned
        all_findings.extend(findings)

    return sanitized, all_findings
