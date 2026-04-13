"""Build a unified variables.json from dictionary JSONL + PDF-extracted variables.

Merges three data sources into a single, canonical reference:

1. **Dictionary JSONL** (``trio_bundle/data_dictionary_mappings/tbl*/*.jsonl``)
   — authoritative for *data_type*, *core_status*, and codelist references.
2. **PDF-extracted variables** (``trio_bundle/pdf_extractions/*_variables.json``)
   — authoritative for *description*, *coded_options*, *depends_on*, *condition*.
3. **PHI rules engine** (``scripts.security.phi_rules``)
   — derives *is_phi* and *phi_reason* for each variable at build time.

Output schema (v2, 9 fields per variable)::

    {
        "variable_name": str,
        "description": str,
        "coded_options": dict[str, str] | None,
        "depends_on": str | None,
        "condition": str | None,
        "data_type": str,
        "core_status": str,
        "is_phi": bool,
        "phi_reason": str
    }

Usage::

    uv run python main.py --build-variables
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.security.phi_rules import get_drop_columns, get_field_rules

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Internal types
# ---------------------------------------------------------------------------
_VarEntry = dict[str, Any]

# Dictionary JSONL column keys
_DICT_VAR_KEY = "Question Short Name (Databank Fieldname)"
_DICT_QUESTION_KEY = "Question"
_DICT_TYPE_KEY = "Type"
_DICT_CORE_KEY = "Core"
_DICT_CODELIST_KEY = "Code List or format"
_DICT_FORM_KEY = "Form"
_DICT_MODULE_KEY = "Module"

# Codelist JSONL keys
_CL_CODELIST_KEY = "Codelist"
_CL_CODE_KEY = "Codes"
_CL_DESC_KEY = "Descriptors"


# ============================================================================
# Atomic write helper
# ============================================================================


def _atomic_write_json(path: Path, data: Any) -> None:
    """Write *data* as JSON atomically (tempfile → fsync → replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        dir=path.parent,
        delete=False,
        encoding="utf-8",
    ) as tmp:
        tmp.write(json.dumps(data, indent=2, ensure_ascii=False))
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_name = tmp.name
    try:
        os.replace(tmp_name, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.remove(tmp_name)
        raise


# ============================================================================
# Source loaders
# ============================================================================


def _load_pdf_variables(pdf_dir: Path) -> dict[str, _VarEntry]:
    """Load all ``*_variables.json`` from *pdf_dir* and return merged dict.

    Keys are **upper-cased** variable names; values carry the richest PDF
    metadata (description, coded_options, depends_on, condition, form_name).

    When the same variable appears in multiple forms, the entry with the
    longest description wins (richness tie-break per dedup.py convention).
    """
    merged: dict[str, _VarEntry] = {}
    if not pdf_dir.is_dir():
        logger.warning("PDF extractions directory not found: %s", pdf_dir)
        return merged

    for json_file in sorted(pdf_dir.glob("*_variables.json")):
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Skipping unreadable PDF file %s: %s", json_file.name, exc)
            continue

        form_name = data.get("form_name", json_file.stem)
        variables: dict[str, Any] = data.get("variables", {})

        for var_name, var_meta in variables.items():
            key = var_name.upper()
            entry: _VarEntry = {
                "description": (var_meta.get("description") or ""),
                "coded_options": var_meta.get("values"),
                "depends_on": var_meta.get("depends_on"),
                "condition": var_meta.get("condition"),
                "form_name": form_name,
            }
            # Richness tie-break: keep the entry with the longer description
            existing = merged.get(key)
            if existing is None or len(entry["description"]) > len(existing["description"]):
                merged[key] = entry

    logger.info(
        "Loaded %d unique variables from %d PDF extraction files",
        len(merged),
        len(list(pdf_dir.glob("*_variables.json"))),
    )
    return merged


def _load_codelists(dd_dir: Path) -> dict[str, dict[str, str]]:
    """Load codelist mappings from ``Codelists/Codelists_table_*.jsonl``.

    Returns ``{codelist_name: {code_value: descriptor, ...}}``.
    """
    codelists: dict[str, dict[str, str]] = {}
    cl_dir = dd_dir / "Codelists"
    if not cl_dir.is_dir():
        return codelists

    for cl_file in sorted(cl_dir.glob("Codelists_table_*.jsonl")):
        with open(cl_file, encoding="utf-8") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                cl_name = rec.get(_CL_CODELIST_KEY, "")
                code = rec.get(_CL_CODE_KEY)
                desc = rec.get(_CL_DESC_KEY, "")
                if cl_name and code is not None:
                    codelists.setdefault(cl_name, {})[str(code)] = desc

    logger.info("Loaded %d codelists from %s", len(codelists), cl_dir)
    return codelists


def _load_dictionary_variables(
    dd_dir: Path,
    codelists: dict[str, dict[str, str]],
) -> dict[str, _VarEntry]:
    """Load all ``tbl*/tbl*_table.jsonl`` dictionary files.

    Returns ``{UPPER_VAR_NAME: {description, data_type, core_status, coded_options, form}}``.
    Same richness tie-break applies when a variable appears in multiple tables.
    """
    merged: dict[str, _VarEntry] = {}
    if not dd_dir.is_dir():
        logger.warning("Dictionary mappings directory not found: %s", dd_dir)
        return merged

    for tbl_dir in sorted(dd_dir.iterdir()):
        if (
            not tbl_dir.is_dir()
            or tbl_dir.name.startswith(".")
            or tbl_dir.name in ("Codelists", "Notes")
        ):
            continue
        for jsonl_file in tbl_dir.glob("*_table.jsonl"):
            _parse_dictionary_jsonl(jsonl_file, codelists, merged)

    logger.info("Loaded %d unique variables from dictionary mappings", len(merged))
    return merged


def _parse_dictionary_jsonl(
    jsonl_file: Path,
    codelists: dict[str, dict[str, str]],
    out: dict[str, _VarEntry],
) -> None:
    """Parse a single dictionary JSONL file into *out*."""
    with open(jsonl_file, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue

            var_name = rec.get(_DICT_VAR_KEY)
            if not var_name or not isinstance(var_name, str):
                continue
            # Skip retired/placeholder entries (e.g. "----")
            if not var_name.strip("-"):
                continue

            key = var_name.upper()
            description = rec.get(_DICT_QUESTION_KEY) or ""
            data_type = rec.get(_DICT_TYPE_KEY) or "unknown"
            core_status = rec.get(_DICT_CORE_KEY) or ""

            # Resolve codelist reference to actual coded_options
            codelist_ref = rec.get(_DICT_CODELIST_KEY) or ""
            coded_options: dict[str, str] | None = None
            if codelist_ref and codelist_ref in codelists:
                coded_options = codelists[codelist_ref]

            entry: _VarEntry = {
                "description": description,
                "data_type": data_type,
                "core_status": core_status,
                "coded_options": coded_options,
                "form": rec.get(_DICT_FORM_KEY) or "",
            }

            existing = out.get(key)
            if existing is None or len(entry["description"]) > len(existing["description"]):
                out[key] = entry


# ============================================================================
# PHI annotation
# ============================================================================


def _classify_phi(
    var_name: str,
    field_rules: list[tuple[re.Pattern[str], str, str]],
    drop_patterns: list[re.Pattern[str]],
) -> tuple[bool, str]:
    """Determine ``(is_phi, phi_reason)`` for a variable name.

    Checks drop-column patterns first, then field rules.
    Returns ``(True, reason)`` if the variable matches any PHI rule,
    ``(False, "")`` otherwise.
    """
    for pat in drop_patterns:
        if pat.search(var_name):
            return True, f"Dropped by column pattern: {pat.pattern}"
    for pattern, category, action in field_rules:
        if pattern.search(var_name):
            if action in ("keep", "passthrough"):
                return False, ""
            return True, f"{category} ({action}): {pattern.pattern}"
    return False, ""


# ============================================================================
# Merge logic
# ============================================================================


def _merge_sources(
    pdf_vars: dict[str, _VarEntry],
    dict_vars: dict[str, _VarEntry],
) -> list[_VarEntry]:
    """Merge PDF and dictionary sources into a unified list.

    - PDF is authoritative for: description, coded_options, depends_on, condition
    - Dictionary is authoritative for: data_type, core_status
    - coded_options: prefer PDF (more granular from CRF annotations); fall back to dictionary
    """
    all_keys = sorted(set(pdf_vars.keys()) | set(dict_vars.keys()))
    merged: list[_VarEntry] = []

    for key in all_keys:
        pdf = pdf_vars.get(key, {})
        dd = dict_vars.get(key, {})

        # Description: prefer PDF (richer CRF annotations), fall back to dictionary
        description = pdf.get("description") or dd.get("description") or ""

        # Coded options: prefer PDF, fall back to dictionary codelist resolution
        coded_options = pdf.get("coded_options") or dd.get("coded_options")

        entry: _VarEntry = {
            "variable_name": key,
            "description": description,
            "coded_options": coded_options,
            "depends_on": pdf.get("depends_on"),
            "condition": pdf.get("condition"),
            "data_type": dd.get("data_type", "unknown"),
            "core_status": dd.get("core_status", ""),
        }
        merged.append(entry)

    return merged


# ============================================================================
# Public entry point
# ============================================================================


def build_variables_reference(
    trio_bundle_dir: Path,
    audit_dir: Path,
    output_path: Path,
    jurisdiction: str = "IN",
) -> dict[str, Any]:
    """Build unified ``variables.json`` from dictionary + PDF sources.

    Parameters
    ----------
    trio_bundle_dir:
        Root of the trio bundle (contains ``pdf_extractions/`` and
        ``data_dictionary_mappings/``).
    audit_dir:
        Where to write the ``variables_audit.json`` provenance sidecar.
    output_path:
        Full path for the output ``variables.json``.
    jurisdiction:
        PHI jurisdiction for rule lookup (default ``"IN"``).

    Returns
    -------
    dict
        Summary statistics of the build.
    """
    logger.info("Building unified variables reference (jurisdiction=%s)", jurisdiction)

    pdf_dir = trio_bundle_dir / "pdf_extractions"
    dd_dir = trio_bundle_dir / "data_dictionary_mappings"

    # Load sources
    pdf_vars = _load_pdf_variables(pdf_dir)
    codelists = _load_codelists(dd_dir)
    dict_vars = _load_dictionary_variables(dd_dir, codelists)

    # Merge
    merged = _merge_sources(pdf_vars, dict_vars)
    logger.info(
        "Merged %d unique variables from %d PDF + %d dictionary sources",
        len(merged),
        len(pdf_vars),
        len(dict_vars),
    )

    # Annotate PHI status
    field_rules = get_field_rules(jurisdiction)
    drop_patterns = get_drop_columns(jurisdiction)

    phi_true_count = 0
    phi_false_count = 0
    for entry in merged:
        is_phi, phi_reason = _classify_phi(entry["variable_name"], field_rules, drop_patterns)
        entry["is_phi"] = is_phi
        entry["phi_reason"] = phi_reason
        if is_phi:
            phi_true_count += 1
        else:
            phi_false_count += 1

    # Write variables.json
    _atomic_write_json(output_path, merged)
    logger.info("Wrote %d variables to %s", len(merged), output_path)

    # Write audit sidecar with provenance
    pdf_sources = (
        sorted(f.name for f in pdf_dir.glob("*_variables.json")) if pdf_dir.is_dir() else []
    )
    dict_sources = (
        sorted(
            d.name
            for d in dd_dir.iterdir()
            if d.is_dir() and not d.name.startswith(".") and d.name not in ("Codelists", "Notes")
        )
        if dd_dir.is_dir()
        else []
    )

    audit_data: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "schema_version": "2.0",
        "jurisdiction": jurisdiction,
        "total_variables": len(merged),
        "phi_true": phi_true_count,
        "phi_false": phi_false_count,
        "pdf_sources": pdf_sources,
        "dictionary_sources": dict_sources,
        "codelists_loaded": len(codelists),
        "variables_in_pdf_only": len(set(pdf_vars.keys()) - set(dict_vars.keys())),
        "variables_in_dict_only": len(set(dict_vars.keys()) - set(pdf_vars.keys())),
        "variables_in_both": len(set(pdf_vars.keys()) & set(dict_vars.keys())),
    }
    audit_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(audit_dir / "variables_audit.json", audit_data)
    logger.info("Wrote audit sidecar to %s", audit_dir / "variables_audit.json")

    summary = {
        "total_variables": len(merged),
        "phi_true": phi_true_count,
        "phi_false": phi_false_count,
        "pdf_sources": len(pdf_sources),
        "dict_sources": len(dict_sources),
    }
    logger.info(
        "Variables reference complete: %d total (%d PHI=true, %d PHI=false)",
        len(merged),
        phi_true_count,
        phi_false_count,
    )
    return summary
