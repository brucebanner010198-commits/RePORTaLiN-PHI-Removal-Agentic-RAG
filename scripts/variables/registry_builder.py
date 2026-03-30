"""Canonical deterministic variable registry builder for RePORTaLiN.

This module builds the study-scoped variable registry from the clean
Trio legs:

- dictionary JSONL
- sanitized dataset JSONL
- PDF extraction JSONL + structured ``_variables.json``

The registry produces two artifacts:

1. ``variables.jsonl`` — flat JSONL (one JSON object per line) for downstream
   consumers that expect line-oriented scanning (variable matcher, API, etc.).

2. ``variables.json`` — a single rich, descriptive JSON file that mirrors the
   quality and contextual awareness of the per-form PDF ``_variables.json``
   files.  Every variable entry includes its full provenance (which Trio legs
   it was found in), rich descriptions, allowed values with codes, conditional
   logic, section context, and notes.  This is the human-readable source of
   truth for the study's variable universe.

Design rules:
  - Deterministic ordering across runs.
  - One JSON object per output line (JSONL) / one JSON file (JSON).
  - Fail fast on malformed registry-source JSON.
  - Atomic writes for final artifacts.
  - PDF mentions may confirm only known variables; they never create new ones.
  - Rich metadata (description, allowed_values, notes, values, depends_on,
    condition, section_context) is fused from all three sources during
    registry construction.
  - Per-form schema artifacts are used only as intermediate data and are
    garbage-collected after the registry is written — they are **not**
    persisted as a separate output.
"""

from __future__ import annotations

import gc
import json
import re
from pathlib import Path
from typing import Any

import config
from scripts.extraction.io import atomic_write_json, atomic_write_jsonl
from scripts.utils import logging_system as log

__all__ = ["VariableRegistryBuilderError", "build_variable_registry"]


class VariableRegistryBuilderError(ValueError):
    """Raised when registry-source data is malformed or internally inconsistent."""


REGISTRY_FILENAME = "variables.jsonl"
REGISTRY_JSON_FILENAME = "variables.json"
NAMED_TEMP_PREFIX = config.TEMP_PREFIX_REGISTRY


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
# PDF _variables.json rich metadata loader
# ---------------------------------------------------------------------------


def _load_pdf_variable_jsons(
    pdf_dir: Path,
) -> dict[str, dict[str, Any]]:
    """Load all ``_variables.json`` files and build a rich per-variable index.

    These files are the structured LLM extractions with full descriptions,
    categorical value codes, conditional logic, and section context.

    Returns:
        Mapping of variable_name → {
            "description", "values", "depends_on", "condition",
            "section_context", "form_name", "source_pdf", "section_name"
        }
        When a variable appears in multiple forms, the richest definition
        (most fields populated) wins.
    """
    var_index: dict[str, dict[str, Any]] = {}

    for json_file in sorted(pdf_dir.glob("*_variables.json")):
        try:
            with open(json_file, encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError) as e:
            log.warning("Skipping %s during PDF JSON load: %s", json_file.name, e)
            continue

        if not isinstance(data, dict):
            continue

        form_name = data.get("form_name", json_file.stem)
        source_pdf = data.get("source_pdf", "")
        sections = data.get("sections", {})

        # Build reverse lookup: variable → section name
        var_to_section: dict[str, str] = {}
        for sec_name, sec_data in sections.items():
            if isinstance(sec_data, dict):
                for var_abbr in sec_data.get("variables", []):
                    var_to_section[var_abbr] = sec_name

        variables = data.get("variables", {})
        for var_name, var_data in variables.items():
            if not isinstance(var_data, dict):
                continue

            entry: dict[str, Any] = {
                "description": var_data.get("description"),
                "values": var_data.get("values"),
                "depends_on": var_data.get("depends_on"),
                "condition": var_data.get("condition"),
                "section_context": var_data.get("section_context"),
                "form_name": form_name,
                "source_pdf": source_pdf,
                "section_name": var_to_section.get(var_name, ""),
            }

            if var_name in var_index:
                existing = var_index[var_name]
                # Keep the richer definition (more non-null fields)
                new_score = sum(1 for v in entry.values() if v)
                old_score = sum(1 for v in existing.values() if v)
                if new_score > old_score:
                    var_index[var_name] = entry
            else:
                var_index[var_name] = entry

    return var_index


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
    pdf_var_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build rich metadata fields for a variable.

    Fuses dictionary record metadata with PDF structured extraction and
    PDF text — the same logic that the form_schema_builder used, but now
    applied directly to registry records so that per-form schema files are
    unnecessary.

    Priority order for each field:
    1. PDF structured _variables.json (most contextually accurate)
    2. Dictionary JSONL (authoritative field definitions)
    3. PDF text heuristics (fallback for allowed values)

    Args:
        var_name: Canonical variable name.
        dict_rec: Full dictionary JSONL record, or None if dataset-only.
        pdf_full_text: Concatenated PDF text for allowed-value extraction.
        pdf_var_data: Rich metadata from PDF _variables.json, or None.

    Returns:
        Dict with keys: description, allowed_values, values, notes,
        depends_on, condition, section_context, form_name, section_name.
    """
    description: str | None = None
    allowed_values: list[str] | None = None
    values: dict[str, str] | None = None
    notes: str | None = None
    depends_on: str | None = None
    condition: str | None = None
    section_context: str | None = None
    form_name: str | None = None
    section_name: str | None = None

    # ── Layer 1: PDF structured extraction (richest source) ──
    if pdf_var_data is not None:
        pdf_desc = pdf_var_data.get("description")
        if pdf_desc and isinstance(pdf_desc, str) and pdf_desc.strip():
            description = pdf_desc.strip()

        pdf_vals = pdf_var_data.get("values")
        if isinstance(pdf_vals, dict) and pdf_vals:
            values = pdf_vals
            allowed_values = list(pdf_vals.values())

        depends_on = pdf_var_data.get("depends_on") or None
        condition = pdf_var_data.get("condition") or None
        section_context = pdf_var_data.get("section_context") or None
        form_name = pdf_var_data.get("form_name") or None
        section_name = pdf_var_data.get("section_name") or None

    # ── Layer 2: Dictionary JSONL (authoritative definitions) ──
    if dict_rec is not None:
        # Description: prefer PDF's description (more contextual), fall back to dictionary
        if not description:
            description = (
                dict_rec.get("Label") or dict_rec.get("label") or dict_rec.get("Question") or ""
            ).strip() or None

        # Allowed values from dictionary (if PDF didn't have structured values)
        if values is None:
            av = dict_rec.get("Allowed_Values") or dict_rec.get("allowed_values")
            if isinstance(av, str) and av.strip():
                allowed_values = [v.strip() for v in av.split(",") if v.strip()]
            elif isinstance(av, list) and av:
                allowed_values = av

        # Supplemental codes (e.g., CodeLabel from supplemental_codes CSV)
        if allowed_values is None:
            sup_codes = dict_rec.get("_supplemental_codes")
            if isinstance(sup_codes, list) and sup_codes:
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

    # ── Layer 3: PDF text heuristic fallback ──
    if allowed_values is None and pdf_full_text:
        allowed_values = _extract_allowed_values_from_pdf(pdf_full_text, var_name)

    return {
        "description": description,
        "allowed_values": allowed_values,
        "values": values,
        "notes": notes,
        "depends_on": depends_on,
        "condition": condition,
        "section_context": section_context,
        "form_name": form_name,
        "section_name": section_name,
    }


# ---------------------------------------------------------------------------
# Provenance label generation
# ---------------------------------------------------------------------------


def _compute_source_label(
    in_dictionary: bool, in_dataset: bool, in_pdf: bool
) -> str:
    """Compute a human-readable provenance label for a variable.

    Returns a string that clearly states which Trio sources contain this
    variable, making traceback easy at a glance.
    """
    sources: list[str] = []
    if in_dictionary:
        sources.append("dictionary")
    if in_dataset:
        sources.append("dataset")
    if in_pdf:
        sources.append("pdf")

    if len(sources) == 3:
        return "all_trio_sources"
    elif len(sources) == 0:
        return "unknown"
    else:
        return "_and_".join(sources) + "_only"


# ---------------------------------------------------------------------------
# Rich JSON output builder
# ---------------------------------------------------------------------------


def _build_rich_variable_json(
    registry: list[dict[str, Any]],
    study_name: str = "",
) -> dict[str, Any]:
    """Build the rich descriptive variables.json from the flat registry.

    The output mirrors the per-form PDF JSON quality:
    - Every variable has a full description, categorical values with codes,
      conditional logic, section context, and provenance.
    - The file is self-documenting and traceable from first glance.

    Args:
        registry: The built registry records (already sorted).
        study_name: Study identifier for the header.

    Returns:
        Complete JSON-serializable dict for variables.json.
    """
    # Count provenance stats
    all_three = sum(
        1 for r in registry
        if r.get("in_dictionary") and r.get("in_dataset") and r.get("in_pdf")
    )
    dict_only = sum(
        1 for r in registry
        if r.get("in_dictionary") and not r.get("in_dataset") and not r.get("in_pdf")
    )
    dataset_only = sum(
        1 for r in registry
        if not r.get("in_dictionary") and r.get("in_dataset") and not r.get("in_pdf")
    )
    pdf_only = sum(
        1 for r in registry
        if not r.get("in_dictionary") and not r.get("in_dataset") and r.get("in_pdf")
    )

    variables: dict[str, Any] = {}
    for rec in registry:
        var_name = rec["variable"]

        in_dict = bool(rec.get("in_dictionary"))
        in_ds = bool(rec.get("in_dataset"))
        in_pdf = bool(rec.get("in_pdf"))

        entry: dict[str, Any] = {
            "description": rec.get("description"),
            "values": rec.get("values"),
            "depends_on": rec.get("depends_on"),
            "condition": rec.get("condition"),
            "section_context": rec.get("section_context"),
            "source": {
                "in_dictionary": in_dict,
                "in_dataset": in_ds,
                "in_pdf": in_pdf,
                "provenance": _compute_source_label(in_dict, in_ds, in_pdf),
            },
            "metadata": {
                "label": rec.get("label") or None,
                "type": rec.get("type") or None,
                "table": rec.get("table") or None,
                "form_name": rec.get("form_name") or None,
                "section_name": rec.get("section_name") or None,
                "notes": rec.get("notes"),
            },
        }

        # Also include flat allowed_values for quick reference
        # (values has codes→labels, allowed_values is just labels)
        if rec.get("allowed_values") and not entry["values"]:
            entry["allowed_values"] = rec["allowed_values"]

        variables[var_name] = entry

    return {
        "study_name": study_name,
        "total_variables": len(registry),
        "provenance_summary": {
            "in_all_three_sources": all_three,
            "dictionary_only": dict_only,
            "dataset_only": dataset_only,
            "pdf_only": pdf_only,
            "dictionary_and_dataset": sum(
                1 for r in registry
                if r.get("in_dictionary") and r.get("in_dataset") and not r.get("in_pdf")
            ),
            "dictionary_and_pdf": sum(
                1 for r in registry
                if r.get("in_dictionary") and not r.get("in_dataset") and r.get("in_pdf")
            ),
            "dataset_and_pdf": sum(
                1 for r in registry
                if not r.get("in_dictionary") and r.get("in_dataset") and r.get("in_pdf")
            ),
        },
        "description": (
            f"Unified variable registry for the {study_name or 'study'}. "
            f"Contains {len(registry)} variables fused from three Trio sources: "
            f"data dictionary, sanitized datasets, and annotated PDF clinical forms. "
            f"Each variable entry includes its full provenance, description, "
            f"categorical values with codes, conditional logic, and section context."
        ),
        "variables": variables,
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def build_variable_registry(
    dictionary_jsonl_dir: str | Path,
    dataset_jsonl_dir: str | Path,
    pdf_jsonl_dir: str | Path,
    output_dir: str | Path,
    *,
    study_name: str = "",
) -> list[dict[str, Any]]:
    """Build a deterministic variable registry from Trio JSONL sources.

    Reads clean-zone JSONL from three sources:
      1. **Dictionary** — authoritative variable definitions (Variable, Label, Type).
      2. **Dataset** — column names present in cleaned/sanitized records.
      3. **PDF** — variable-like tokens extracted from CRF text, plus rich
         structured metadata from ``_variables.json`` files.

    Produces two output artifacts:

    1. ``variables.jsonl`` — flat JSONL (one JSON record per line) for
       downstream consumers (variable matcher, API, chunker).

    2. ``variables.json`` — single rich descriptive JSON file mirroring the
       quality of per-form PDF ``_variables.json`` files. Each variable entry
       includes:
       - Full description from the most contextual source
       - Categorical values with codes (e.g., ``{"1": "Yes", "0": "No"}``)
       - Conditional logic (depends_on, condition)
       - Section context from the clinical form
       - Clear provenance (``all_trio_sources``, ``dictionary_only``, etc.)
       - Metadata (label, type, table, form name, section name, notes)

    For every unique variable name, emits a record with:
      - ``variable``: canonical name (str)
      - ``label``: human-readable label from dictionary, or empty (str)
      - ``type``: data type from dictionary, or empty (str)
      - ``table``: source table from dictionary, or empty (str)
      - ``in_dictionary``: True if present in dictionary JSONL (bool)
      - ``in_dataset``: True if present as a column in dataset JSONL (bool)
      - ``in_pdf``: True if mentioned in PDF text (bool)
      - ``description``: rich human-readable description (str or null)
      - ``values``: categorical code→label map (dict or null)
      - ``allowed_values``: enumerated values if applicable (list or null)
      - ``depends_on``: parent variable for conditional logic (str or null)
      - ``condition``: human-readable activation condition (str or null)
      - ``section_context``: section instruction text (str or null)
      - ``form_name``: source form name from PDF (str or null)
      - ``section_name``: section name from PDF (str or null)
      - ``notes``: type info, comments, constraints (str or null)

    The output is sorted by variable name (deterministic) and written
    to ``output_dir/variables.jsonl`` and ``output_dir/variables.json``.

    Args:
        dictionary_jsonl_dir: Path to clean dictionary JSONL.
        dataset_jsonl_dir: Path to clean dataset JSONL.
        pdf_jsonl_dir: Path to clean PDF JSONL (also scanned for _variables.json).
        output_dir: Output directory.
        study_name: Study identifier for the variables.json header.

    Returns:
        The registry as a list of dicts (also persisted as variables.jsonl
        and variables.json).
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

    # Load rich structured metadata from PDF _variables.json files
    pdf_var_jsons = _load_pdf_variable_jsons(pdf_jsonl_dir)

    log.debug(
        "Registry sources: %d dict vars, %d dataset cols, %d PDF mentions, %d PDF JSON vars",
        len(dict_vars),
        len(dataset_cols),
        len(pdf_mentions),
        len(pdf_var_jsons),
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
                # Re-enrich with dictionary metadata + PDF JSON
                pdf_vd = pdf_var_jsons.get(name)
                rich = _build_rich_metadata(name, rec, pdf_full_text, pdf_vd)
                existing["description"] = rich["description"]
                existing["allowed_values"] = rich["allowed_values"]
                existing["values"] = rich["values"]
                existing["notes"] = rich["notes"]
                existing["depends_on"] = rich["depends_on"]
                existing["condition"] = rich["condition"]
                existing["section_context"] = rich["section_context"]
                existing["form_name"] = rich["form_name"]
                existing["section_name"] = rich["section_name"]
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

        # Enrich with rich metadata from dictionary + PDF JSON + PDF text
        pdf_vd = pdf_var_jsons.get(name)
        rich = _build_rich_metadata(name, dict_rec, pdf_full_text, pdf_vd)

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
                "values": rich["values"],
                "allowed_values": rich["allowed_values"],
                "depends_on": rich["depends_on"],
                "condition": rich["condition"],
                "section_context": rich["section_context"],
                "form_name": rich["form_name"],
                "section_name": rich["section_name"],
                "notes": rich["notes"],
                "_from_dict": name in dict_vars,
            }
        )

    # Strip internal merge flag before persisting
    for rec in registry:
        rec.pop("_from_dict", None)

    # ── Persist JSONL (backwards-compatible flat format) ──
    out_jsonl = output_dir / REGISTRY_FILENAME
    # For JSONL, emit only the core fields expected by downstream consumers
    jsonl_records: list[dict[str, Any]] = []
    for rec in registry:
        jsonl_records.append({
            "variable": rec["variable"],
            "label": rec["label"],
            "type": rec["type"],
            "table": rec["table"],
            "in_dictionary": rec["in_dictionary"],
            "in_dataset": rec["in_dataset"],
            "in_pdf": rec["in_pdf"],
            "description": rec["description"],
            "allowed_values": rec["allowed_values"],
            "notes": rec["notes"],
        })
    atomic_write_jsonl(out_jsonl, jsonl_records, sort_keys=True)

    # ── Persist rich variables.json ──
    out_json = output_dir / REGISTRY_JSON_FILENAME
    rich_json = _build_rich_variable_json(registry, study_name=study_name)
    atomic_write_json(out_json, rich_json, prefix=NAMED_TEMP_PREFIX)

    # Garbage-collect intermediate PDF text and dictionary records
    del pdf_full_text
    del dict_vars
    del pdf_var_jsons
    gc.collect()

    log.success(
        "Variable registry built: %d variables → %s + %s",
        len(registry),
        out_jsonl,
        out_json,
    )

    return registry
