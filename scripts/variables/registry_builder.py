"""Canonical deterministic variable registry builder for RePORTaLiN.

This module builds the study-scoped ``variables.jsonl`` registry from the clean
Trio legs:

- dictionary JSONL
- sanitized dataset JSONL
- PDF extraction JSONL

The registry is the code-owned source of truth for variable existence and
presence flags. Downstream consumers must use this registry rather than invent
or infer variables independently.

Design rules:
  - Deterministic ordering across runs.
  - One JSON object per output line.
  - Fail fast on malformed registry-source JSON.
  - Atomic writes for the final ``variables.jsonl`` artifact.
  - PDF mentions may confirm only known variables; they never create new ones.
"""

from __future__ import annotations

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


def _variables_from_dictionary(jsonl_dir: Path) -> dict[str, dict[str, Any]]:
    """Parse dictionary JSONL files — authoritative source.

    Expected record schema (from load_dictionary):
        {"Variable": "AGE", "Label": "Age at Enrollment", "Type": "num", ...}

    Returns:
        Mapping of variable_name → {label, type, table} extracted from dict JSONL.
    """
    registry: dict[str, dict[str, Any]] = {}
    for jf in sorted(jsonl_dir.rglob("*.jsonl")):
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
                registry[var_name] = {
                    "label": (rec.get("Label") or rec.get("label") or rec.get("Question") or ""),
                    "type": (rec.get("Type") or rec.get("type") or ""),
                    "table": (rec.get("Table") or rec.get("table") or rec.get("__table__") or ""),
                }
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


def _variables_from_pdfs(
    jsonl_dir: Path,
    known_variables: set[str],
) -> set[str]:
    """Check which *known_variables* appear in PDF JSONL text fields.

    Uses exact word-boundary matching (case-insensitive) per §4.2:
    "Use exact token matching with word boundaries and case-insensitive
    normalization. Do not use fuzzy matching initially."

    This avoids both false positives (random uppercase tokens) and false
    negatives (legitimate variable names that look like English words).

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
                meta = dict_vars[name]
                existing["variable"] = name
                existing["label"] = meta.get("label", "") or existing["label"]
                existing["type"] = meta.get("type", "") or existing["type"]
                existing["table"] = meta.get("table", "") or existing["table"]
                existing["_from_dict"] = True
            log.debug("Merged case-insensitive duplicate: %s → %s", name, existing["variable"])
            continue
        meta = dict_vars.get(name, {})
        seen_names[folded] = len(registry)
        registry.append(
            {
                "variable": name,
                "label": meta.get("label", ""),
                "type": meta.get("type", ""),
                "table": meta.get("table", ""),
                "in_dictionary": name in dict_vars,
                "in_dataset": name in dataset_cols,
                "in_pdf": name in pdf_mentions,
                "_from_dict": name in dict_vars,
            }
        )

    # Strip internal merge flag before persisting
    for rec in registry:
        rec.pop("_from_dict", None)

    # Persist
    out_file = output_dir / REGISTRY_FILENAME
    _atomic_write_jsonl_lines(out_file, registry)

    log.success("Variable registry built: %d variables → %s", len(registry), out_file)

    return registry
