"""Offline PHI sanitizer for dataset JSONL records.

Phase 3.1 / 3.3 (main.instructions.md §3.1, §3.3):
  * Read RAW JSONL records; only transform source_type == "dataset".
  * Use hard-coded PHI rules (authoritative) + Presidio (supporting layer).
  * Apply deterministic pseudonymization.
  * Write sanitized JSONL to data/clean/jsonl/ and audit report to data/clean/audit/.
  * Forward PDF + dictionary JSONL unchanged.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.security.keyvault import Keyvault
from scripts.security.phi_gate import _PHI_PATTERNS, _PRESIDIO_READY
from scripts.utils import logging_system as log

__all__ = ["sanitize_raw_jsonl"]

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
# Deterministic pseudonymiser
# ---------------------------------------------------------------------------

_PSEUDO_SALT: str = ""  # set per-run via sanitize_raw_jsonl


def _pseudo(value: str, phi_label: str, salt: str) -> str:
    """SHA-256 hash → 8-char uppercase hex tag, prefixed with label."""
    digest = hashlib.sha256(f"{salt}:{phi_label}:{value}".encode()).hexdigest()[:8].upper()
    return f"[{phi_label}-{digest}]"


def _redact_text(
    text: str,
    salt: str,
    *,
    presidio: bool = True,
    _acc: list[dict[str, str]] | None = None,
) -> tuple[str, list[dict[str, str]]]:
    """Run regex + optional Presidio over *text*, return (cleaned, findings)."""
    findings: list[dict[str, str]] = _acc if _acc is not None else []

    # 1) Hard-coded patterns (authoritative) — recurse after each hit (offsets shift)
    for label, pat in _PHI_PATTERNS:
        m = pat.search(text)
        if m:
            findings.append(
                {
                    "category": label,
                    "original_hash": hashlib.sha256(m.group().encode()).hexdigest()[:12],
                }
            )
            text = text[: m.start()] + _pseudo(m.group(), label, salt) + text[m.end() :]
            return _redact_text(text, salt, presidio=presidio, _acc=findings)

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
) -> dict[str, Any]:
    """Read RAW JSONL, sanitize dataset records, forward non-PHI sources as-is.

    Dataset records (under cleaned/ and original/ subdirs) are sanitized.
    PDF and dictionary records are forwarded unchanged — they have no PHI.
    PDF extractions are written flat (no cleaned/original split).

    Args:
        raw_dir: Path containing raw *.jsonl files (output/{study}/).
        clean_jsonl_dir: Output directory for clean JSONL (data/clean/jsonl/{study}/).
        audit_dir: Output directory for PHI audit report (data/clean/audit/{study}/).
        keyvault_dir: Keyvault directory (data/keyvault/{study}/).
        salt: Pseudonymization salt. Auto-generated if None.
        presidio: Run Presidio as supporting layer. Default True.

    Returns:
        Audit summary dict (also written to audit_dir/phi_report.json).
    """
    raw_dir = Path(raw_dir)
    clean_jsonl_dir = Path(clean_jsonl_dir)
    audit_dir = Path(audit_dir)
    clean_jsonl_dir.mkdir(parents=True, exist_ok=True)
    audit_dir.mkdir(parents=True, exist_ok=True)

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

    log.info("PHI sanitizer: %d JSONL file(s) to process in %s", len(jsonl_files), raw_dir)

    for src in jsonl_files:
        input_hashes[src.name] = _sha256_file(src)
        rel = src.relative_to(raw_dir)
        files_processed += 1

        # Determine if this file is from a dataset path (needs sanitization)
        # or a non-PHI path (PDF/dictionary — forward as-is, flat structure)
        # Dataset files live under datasets/original/ and datasets/cleaned/
        rel_parts = rel.parts
        is_dataset = (
            len(rel_parts) >= 2
            and rel_parts[0] == "datasets"
            and rel_parts[1] in ("cleaned", "original")
        )
        is_pdf = "pdf_extractions" in rel_parts

        if is_pdf:
            # Forward flat PDF JSONL as-is (no subdirectory split)
            dst = clean_jsonl_dir / "pdf_extractions" / rel_parts[-1]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            output_hashes[dst.name] = _sha256_file(dst)
            continue

        if not is_dataset:
            # Unknown path structure — forward as-is preserving relative path
            dst = clean_jsonl_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            output_hashes[dst.name] = _sha256_file(dst)
            continue

        # Dataset file — sanitize
        dst = clean_jsonl_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)

        out_lines: list[str] = []
        with open(src, encoding="utf-8") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line:
                    continue
                record: dict[str, Any] = json.loads(line)
                record, findings = _sanitize_record(record, run_salt, presidio=presidio)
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
        "PHI sanitizer complete: %d files, %d records, %d redactions",
        files_processed,
        records_processed,
        total_redactions,
    )

    return audit


def _sanitize_record(
    record: dict[str, Any], salt: str, *, presidio: bool = True
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Sanitize all string values in a flat record."""
    all_findings: list[dict[str, str]] = []
    sanitized: dict[str, Any] = {}
    for key, val in record.items():
        if isinstance(val, str):
            cleaned, findings = _redact_text(val, salt, presidio=presidio)
            sanitized[key] = cleaned
            all_findings.extend(findings)
        elif isinstance(val, dict):
            # Recurse into nested dicts (e.g., metadata)
            inner, findings = _sanitize_record(val, salt, presidio=presidio)
            sanitized[key] = inner
            all_findings.extend(findings)
        else:
            sanitized[key] = val
    return sanitized, all_findings
