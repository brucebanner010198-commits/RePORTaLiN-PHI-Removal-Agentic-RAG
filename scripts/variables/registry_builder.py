"""Deterministic variable registry builder — Phase 4.

Phase 4 (main.instructions.md §4):
  * Walk clean-zone Trio JSONL (dictionary, dataset, PDF).
  * For each variable, record: name, label, type, and presence flags
    (in_dictionary, in_dataset, in_pdf).
  * Output a deterministic variables.jsonl to output/clean/variables/{study}/.
  * Deterministic = sorted by variable name, reproducible across runs.

The registry is the single source of truth for what variables exist in
a study.  Downstream consumers (RAG graph, analyst agent, guardrails)
read ONLY from this file.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from scripts.utils import logging_system as log

__all__ = ["build_variable_registry"]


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
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                var_name = rec.get("Variable") or rec.get("variable")
                if not var_name or not isinstance(var_name, str):
                    continue
                var_name = var_name.strip()
                if not var_name:
                    continue
                registry[var_name] = {
                    "label": (rec.get("Label") or rec.get("label") or ""),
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
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # Skip known metadata keys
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
    patterns = {var: re.compile(rf"\b{re.escape(var)}\b", re.IGNORECASE) for var in known_variables}

    found: set[str] = set()
    for jf in sorted(jsonl_dir.rglob("*.jsonl")):
        with open(jf, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                text = rec.get("text", "")
                if not text:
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
            ``output/clean/jsonl/{study}/dictionary/`` or golden fixture dir).
        dataset_jsonl_dir: Path to clean dataset JSONL.
        pdf_jsonl_dir: Path to clean PDF JSONL.
        output_dir: Output directory (``output/clean/variables/{study}/``).

    Returns:
        The registry as a list of dicts (also persisted as variables.jsonl).
    """
    dictionary_jsonl_dir = Path(dictionary_jsonl_dir)
    dataset_jsonl_dir = Path(dataset_jsonl_dir)
    pdf_jsonl_dir = Path(pdf_jsonl_dir)
    output_dir = Path(output_dir)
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
    all_names: set[str] = known

    # Build registry records
    registry: list[dict[str, Any]] = []
    for name in sorted(all_names):
        meta = dict_vars.get(name, {})
        registry.append(
            {
                "variable": name,
                "label": meta.get("label", ""),
                "type": meta.get("type", ""),
                "table": meta.get("table", ""),
                "in_dictionary": name in dict_vars,
                "in_dataset": name in dataset_cols,
                "in_pdf": name in pdf_mentions,
            }
        )

    # Persist
    out_file = output_dir / "variables.jsonl"
    out_file.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in registry) + "\n",
        encoding="utf-8",
    )

    log.success("Variable registry built: %d variables → %s", len(registry), out_file)

    return registry
