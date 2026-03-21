"""Canonical deterministic variable registry builder for RePORTaLiN.

This module builds the study-scoped ``variables.jsonl`` registry from the clean
Trio legs:

- dictionary JSONL
- sanitized dataset JSONL
- PDF extraction JSONL

The registry is the code-owned source of truth for variable existence,
presence flags, **and** rich metadata (description, allowed values, notes).
Downstream consumers must use this registry rather than invent or infer
variables independently.

Design rules:
  - Deterministic ordering across runs.
  - One JSON object per output line.
  - Fail fast on malformed registry-source JSON.
  - Atomic writes for the final ``variables.jsonl`` artifact.
  - PDF mentions may confirm only known variables; they never create new ones.
  - Rich metadata (description, allowed_values, notes) is fused from all three
    sources during registry construction.  Per-form schema artifacts are used
    only as intermediate data and are garbage-collected after the registry is
    written — they are **not** persisted as a separate output.
"""

from __future__ import annotations

import gc
import json
import re
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from scripts.utils import logging_system as log

__all__ = ["VariableRegistryBuilderError", "build_variable_registry"]


class VariableRegistryBuilderError(ValueError):
    """Raised when registry-source data is malformed or internally inconsistent."""


ATOMIC_WRITE_SUFFIX = ".tmp"
NAMED_TEMP_PREFIX = "reportalin_registry_"
REGISTRY_FILENAME = "variables.jsonl"


def _atomic_write_jsonl_lines(output_path: Path, lines: Iterable[dict[str, Any]]) -> None:
    """Write JSONL records atomically using a named temporary sibling file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output_path.parent,
            prefix=NAMED_TEMP_PREFIX,
            suffix=ATOMIC_WRITE_SUFFIX,
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            for record in lines:
                fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        tmp_path.replace(output_path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _load_json_object_line(line: str, *, source_path: Path, line_number: int) -> dict[str, Any]:
    """Parse one JSONL line and require a top-level JSON object."""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise VariableRegistryBuilderError(
            f"Malformed JSON in {source_path} at line {line_number}: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise VariableRegistryBuilderError(
            f"Non-object JSON record in {source_path} at line {line_number}"
        )
    return payload


def _compile_exact_variable_pattern(variable: str) -> re.Pattern[str]:
    """Compile an identifier-safe case-insensitive variable matcher."""
    return re.compile(
        rf"(?<![A-Za-z0-9_]){re.escape(variable)}(?![A-Za-z0-9_])",
        re.IGNORECASE,
    )


# ---------------------------------------------------------------------------
# Source parsers
# ---------------------------------------------------------------------------


def _variables_from_dictionary(jsonl_dir: Path) -> dict[str, dict[str, Any]]:
    """Parse dictionary JSONL files — authoritative source.

    Expected record schema (from load_dictionary):
        {"Variable": "AGE", "Label": "Age at Enrollment", "Type": "num", ...}

    Supplemental code records (e.g., {"Variable": "SEX", "Code": "M",
    "CodeLabel": "Male"}) are merged into the primary record: their Code/
    CodeLabel values are accumulated as ``_supplemental_codes`` so the
    registry builder can surface them as ``allowed_values``.

    Returns:
        Mapping of variable_name → merged dictionary record for rich metadata extraction.
    """
    registry: dict[str, dict[str, Any]] = {}
    for jf in sorted(jsonl_dir.rglob("*.jsonl")):
        # Infer table name from parent directory or file
        table_name = jf.parent.name if jf.parent.name != jsonl_dir.name else jf.stem
        with open(jf, encoding="utf-8") as fh:
            for line_number, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                rec = _load_json_object_line(line, source_path=jf, line_number=line_number)
                var_name = (
                    rec.get("Variable")
                    or rec.get("variable")
                    or rec.get("Question Short Name (Databank Fieldname)")
                )
                if not var_name or not isinstance(var_name, str):
                    continue
                var_name = var_name.strip()
                if not var_name:
                    continue

                tbl = rec.get("Table") or rec.get("table") or rec.get("__table__") or table_name
                rec["_resolved_table"] = tbl

                # Detect supplemental code records (Code/CodeLabel but no Label)
                code_label = rec.get("CodeLabel") or rec.get("code_label") or ""
                code_val = rec.get("Code") or rec.get("code") or ""
                is_supplemental = bool(code_val) and not (
                    rec.get("Label") or rec.get("label") or rec.get("Question")
                )

                if var_name in registry:
                    existing = registry[var_name]
                    # Accumulate supplemental codes
                    if is_supplemental and code_label:
                        existing.setdefault("_supplemental_codes", []).append(code_label)
                    elif is_supplemental and code_val:
                        existing.setdefault("_supplemental_codes", []).append(code_val)
                    else:
                        # Merge: keep whichever record has richer Label/Type metadata
                        new_label = (
                            rec.get("Label") or rec.get("label") or rec.get("Question") or ""
                        )
                        old_label = (
                            existing.get("Label")
                            or existing.get("label")
                            or existing.get("Question")
                            or ""
                        )
                        if new_label and not old_label:
                            # New record has a label, old doesn't — adopt new record
                            sup_codes = existing.get("_supplemental_codes", [])
                            rec["_supplemental_codes"] = sup_codes
                            registry[var_name] = rec
                        # else: keep existing (it already has metadata)
                else:
                    if is_supplemental and code_label:
                        rec["_supplemental_codes"] = [code_label]
                    elif is_supplemental and code_val:
                        rec["_supplemental_codes"] = [code_val]
                    registry[var_name] = rec
    return registry


def _variables_from_datasets(jsonl_dir: Path) -> set[str]:
    """Extract column names (keys) from clean dataset JSONL.

    Returns:
        Set of column names seen across all dataset records.
    """
    columns: set[str] = set()
    for jf in sorted(jsonl_dir.rglob("*.jsonl")):
        with open(jf, encoding="utf-8") as fh:
            for line_number, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                rec = _load_json_object_line(line, source_path=jf, line_number=line_number)
                src_type = rec.get("source_type") or rec.get("metadata", {}).get("source_type", "")
                if src_type == "pdf":
                    continue
                for key in rec:
                    if key.startswith("_") or key in {"source_file", "source_type", "metadata"}:
                        continue
                    columns.add(key)
    return columns


def _collect_pdf_texts(jsonl_dir: Path) -> str:
    """Collect all text from PDF JSONL files into a single string for enrichment.

    Returns:
        Concatenated text from all PDF JSONL records.
    """
    parts: list[str] = []
    for jf in sorted(jsonl_dir.rglob("*.jsonl")):
        with open(jf, encoding="utf-8") as fh:
            for line_number, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = _load_json_object_line(line, source_path=jf, line_number=line_number)
                except VariableRegistryBuilderError:
                    continue
                text = rec.get("text", "")
                if isinstance(text, str) and text:
                    parts.append(text)
    return "\n".join(parts)


def _variables_from_pdfs(
    jsonl_dir: Path,
    known_variables: set[str],
) -> set[str]:
    """Check which *known_variables* appear in PDF JSONL text fields.

    Uses exact word-boundary matching (case-insensitive) per §4.2:
    "Use exact token matching with word boundaries and case-insensitive
    normalization. Do not use fuzzy matching initially."

    Args:
        jsonl_dir: Path to clean PDF JSONL directory.
        known_variables: Union of dictionary + dataset variable names.

    Returns:
        Subset of *known_variables* that appear in at least one PDF text field.
    """
    if not known_variables:
        return set()

    # Pre-compile one pattern per known variable (word-boundary, case-insensitive)
    patterns = {var: _compile_exact_variable_pattern(var) for var in known_variables}

    found: set[str] = set()
    for jf in sorted(jsonl_dir.rglob("*.jsonl")):
        with open(jf, encoding="utf-8") as fh:
            for line_number, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                rec = _load_json_object_line(line, source_path=jf, line_number=line_number)
                text = rec.get("text", "")
                if not isinstance(text, str) or not text:
                    continue
                for var, pat in patterns.items():
                    if var not in found and pat.search(text):
                        found.add(var)
    return found


# ---------------------------------------------------------------------------
# Rich metadata enrichment (replaces standalone form_schema_builder output)
# ---------------------------------------------------------------------------


def _extract_allowed_values_from_pdf(full_text: str, var_name: str) -> list[str] | None:
    """Try to extract allowed values for a variable from PDF text.

    Looks for patterns near the variable name like Yes/No, Male/Female, etc.
    Returns None if no values detected.
    """
    pattern = re.compile(
        rf"\b{re.escape(var_name)}\b[^\n]{{0,200}}",
        re.IGNORECASE,
    )
    match = pattern.search(full_text)
    if not match:
        return None

    context = match.group(0)

    # Check for Yes/No pattern
    if re.search(r"\bYes\b.*\bNo\b", context, re.IGNORECASE):
        return ["Yes", "No"]

    # Check for Male/Female
    if re.search(r"\bMale\b.*\bFemale\b", context, re.IGNORECASE):
        return ["Male", "Female"]

    return None


def _build_rich_metadata(
    var_name: str,
    dict_rec: dict[str, Any] | None,
    pdf_full_text: str,
) -> dict[str, Any]:
    """Build rich metadata fields (description, allowed_values, notes) for a variable.

    Fuses dictionary record metadata with PDF text extraction — the same logic
    that the form_schema_builder used, but now applied directly to registry
    records so that per-form schema files are unnecessary.

    Args:
        var_name: Canonical variable name.
        dict_rec: Full dictionary JSONL record, or None if dataset-only.
        pdf_full_text: Concatenated PDF text for allowed-value extraction.

    Returns:
        Dict with keys: description, allowed_values, notes.
    """
    description: str | None = None
    allowed_values: list[str] | None = None
    notes: str | None = None

    if dict_rec is not None:
        # Description from dictionary label
        description = (
            dict_rec.get("Label") or dict_rec.get("label") or dict_rec.get("Question") or ""
        ).strip() or None

        # Allowed values from dictionary first
        av = dict_rec.get("Allowed_Values") or dict_rec.get("allowed_values")
        if isinstance(av, str) and av.strip():
            allowed_values = [v.strip() for v in av.split(",") if v.strip()]
        elif isinstance(av, list) and av:
            allowed_values = av

        # Supplemental codes (e.g., CodeLabel from supplemental_codes CSV)
        sup_codes = dict_rec.get("_supplemental_codes")
        if allowed_values is None and isinstance(sup_codes, list) and sup_codes:
            allowed_values = sup_codes

        # Build notes from type info and extra dictionary fields
        var_type = (dict_rec.get("Type") or dict_rec.get("type") or "").strip()
        notes_parts: list[str] = []
        if var_type:
            notes_parts.append(f"Type: {var_type}")
        for extra_key in ("Notes", "notes", "Comment", "comment"):
            extra = dict_rec.get(extra_key)
            if extra and isinstance(extra, str) and extra.strip():
                notes_parts.append(extra.strip())
        notes = "; ".join(notes_parts) if notes_parts else None

    # Fall back to PDF text extraction for allowed values if dictionary didn't have them
    if allowed_values is None and pdf_full_text:
        allowed_values = _extract_allowed_values_from_pdf(pdf_full_text, var_name)

    return {
        "description": description,
        "allowed_values": allowed_values,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def build_variable_registry(
    dictionary_jsonl_dir: str | Path,
    dataset_jsonl_dir: str | Path,
    pdf_jsonl_dir: str | Path,
    output_dir: str | Path,
) -> list[dict[str, Any]]:
    """Build a deterministic variable registry from Trio JSONL sources.

    Reads clean-zone JSONL from three sources:
      1. **Dictionary** — authoritative variable definitions (Variable, Label, Type).
      2. **Dataset** — column names present in cleaned/sanitized records.
      3. **PDF** — variable-like tokens extracted from CRF text.

    For every unique variable name, emits a record with:
      - ``variable``: canonical name (str)
      - ``label``: human-readable label from dictionary, or empty (str)
      - ``type``: data type from dictionary, or empty (str)
      - ``table``: source table from dictionary, or empty (str)
      - ``in_dictionary``: True if present in dictionary JSONL (bool)
      - ``in_dataset``: True if present as a column in dataset JSONL (bool)
      - ``in_pdf``: True if mentioned in PDF text (bool)
      - ``description``: rich human-readable description (str or null)
      - ``allowed_values``: enumerated values if applicable (list or null)
      - ``notes``: type info, comments, constraints (str or null)

    Rich metadata is fused from dictionary definitions and PDF text extraction.
    Per-form schema artifacts are built internally as intermediate data and
    garbage-collected — they are **not** persisted as separate output files.

    The output is sorted by variable name (deterministic) and written
    to ``output_dir/variables.jsonl``, one JSON record per line.

    Args:
        dictionary_jsonl_dir: Path to clean dictionary JSONL (e.g.,
            ``output/{study}/trio_bundle/data_dictionary_mappings/`` or golden fixture dir).
        dataset_jsonl_dir: Path to clean dataset JSONL.
        pdf_jsonl_dir: Path to clean PDF JSONL.
        output_dir: Output directory (``output/{study}/clean/variables/``).

    Returns:
        The registry as a list of dicts (also persisted as variables.jsonl).
    """
    dictionary_jsonl_dir = Path(dictionary_jsonl_dir)
    dataset_jsonl_dir = Path(dataset_jsonl_dir)
    pdf_jsonl_dir = Path(pdf_jsonl_dir)
    output_dir = Path(output_dir)

    if not dictionary_jsonl_dir.is_dir():
        raise FileNotFoundError(f"Dictionary JSONL directory not found: {dictionary_jsonl_dir}")
    if not dataset_jsonl_dir.is_dir():
        raise FileNotFoundError(f"Dataset JSONL directory not found: {dataset_jsonl_dir}")
    if not pdf_jsonl_dir.is_dir():
        raise FileNotFoundError(f"PDF JSONL directory not found: {pdf_jsonl_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)

    # Gather from each source (dictionary + dataset first, then PDF guided by known names)
    dict_vars = _variables_from_dictionary(dictionary_jsonl_dir)
    dataset_cols = _variables_from_datasets(dataset_jsonl_dir)
    known = set(dict_vars.keys()) | dataset_cols
    pdf_mentions = _variables_from_pdfs(pdf_jsonl_dir, known)

    # Collect PDF text for rich metadata enrichment (intermediate — will be GC'd)
    pdf_full_text = _collect_pdf_texts(pdf_jsonl_dir)

    log.debug(
        "Registry sources: %d dict vars, %d dataset cols, %d PDF mentions",
        len(dict_vars),
        len(dataset_cols),
        len(pdf_mentions),
    )

    # Union of all variable names (PDF can only confirm known vars, never add new ones)
    all_names: set[str] = set(known)

    # Build registry records — merge case-insensitive duplicates by OR-ing
    # presence flags and preferring the dictionary-sourced canonical name.
    registry: list[dict[str, Any]] = []
    seen_names: dict[str, int] = {}  # folded → index in registry
    for name in sorted(all_names, key=str.casefold):
        folded = name.casefold()
        if folded in seen_names:
            # Merge into the existing record (OR the presence flags)
            idx = seen_names[folded]
            existing = registry[idx]
            existing["in_dictionary"] = existing["in_dictionary"] or name in dict_vars
            existing["in_dataset"] = existing["in_dataset"] or name in dataset_cols
            existing["in_pdf"] = existing["in_pdf"] or name in pdf_mentions
            # Prefer dictionary name as canonical (has metadata)
            if name in dict_vars and not existing.get("_from_dict"):
                rec = dict_vars[name]
                existing["variable"] = name
                existing["label"] = (
                    rec.get("Label") or rec.get("label") or rec.get("Question") or ""
                )
                existing["type"] = rec.get("Type") or rec.get("type") or ""
                existing["table"] = rec.get("_resolved_table") or ""
                # Re-enrich with dictionary metadata
                rich = _build_rich_metadata(name, rec, pdf_full_text)
                existing["description"] = rich["description"]
                existing["allowed_values"] = rich["allowed_values"]
                existing["notes"] = rich["notes"]
                existing["_from_dict"] = True
            log.debug("Merged case-insensitive duplicate: %s → %s", name, existing["variable"])
            continue

        dict_rec = dict_vars.get(name)
        meta_label = ""
        meta_type = ""
        meta_table = ""
        if dict_rec is not None:
            meta_label = (
                dict_rec.get("Label") or dict_rec.get("label") or dict_rec.get("Question") or ""
            )
            meta_type = dict_rec.get("Type") or dict_rec.get("type") or ""
            meta_table = dict_rec.get("_resolved_table") or ""

        # Enrich with rich metadata from dictionary + PDF
        rich = _build_rich_metadata(name, dict_rec, pdf_full_text)

        seen_names[folded] = len(registry)
        registry.append(
            {
                "variable": name,
                "label": meta_label,
                "type": meta_type,
                "table": meta_table,
                "in_dictionary": name in dict_vars,
                "in_dataset": name in dataset_cols,
                "in_pdf": name in pdf_mentions,
                "description": rich["description"],
                "allowed_values": rich["allowed_values"],
                "notes": rich["notes"],
                "_from_dict": name in dict_vars,
            }
        )

    # Strip internal merge flag before persisting
    for rec in registry:
        rec.pop("_from_dict", None)

    # Persist
    out_file = output_dir / REGISTRY_FILENAME
    _atomic_write_jsonl_lines(out_file, registry)

    # Garbage-collect intermediate PDF text and dictionary records
    del pdf_full_text
    del dict_vars
    gc.collect()

    log.success("Variable registry built: %d variables → %s", len(registry), out_file)

    return registry
