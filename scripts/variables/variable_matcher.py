"""Canonical variable matching and deterministic warning computation.

This module is the code-owned truth boundary for variable access in the active
single-study, privacy-first RePORTaLiN runtime path. It scans retrieved clean
study evidence against the variable registry and returns only registry-backed
matches.

Design rules:
  - Variables are never invented by the LLM.
  - Retrieval provides the evidence texts.
  - The registry provides the allowed variable universe.
  - Warnings are computed deterministically in code.

Behavior:
  - Match registry variables against retrieved evidence text.
  - Return only variables both present in the registry and found in evidence.
  - Compute warnings strictly from registry presence flags:
      * no warning only if in_dictionary AND in_dataset AND in_pdf
      * otherwise, list exactly what is missing
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from json import JSONDecodeError
from pathlib import Path
from typing import Any

__all__ = ["MatchedVariable", "VariableMatcherError", "match_variables", "load_registry"]

# ---------------------------------------------------------------------------
# VariableMatcherError and registry helpers
# ---------------------------------------------------------------------------


class VariableMatcherError(ValueError):
    """Raised when the variable registry is malformed or internally inconsistent."""


def _load_registry_line(line: str, *, path: Path, line_number: int) -> dict[str, Any]:
    """Parse one registry JSONL line and require a top-level JSON object."""
    try:
        payload = json.loads(line)
    except JSONDecodeError as exc:
        raise VariableMatcherError(
            f"Malformed JSON in registry {path} at line {line_number}: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise VariableMatcherError(
            f"Non-object JSON record in registry {path} at line {line_number}"
        )
    variable = payload.get("variable")
    if not isinstance(variable, str) or not variable.strip():
        raise VariableMatcherError(
            f"Registry record missing non-empty 'variable' in {path} at line {line_number}"
        )
    return payload


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MatchedVariable:
    """A registry variable confirmed in evidence, with warnings."""

    name: str
    label: str
    in_dictionary: bool
    in_dataset: bool
    in_pdf: bool
    warnings: tuple[str, ...]
    description: str | None = None
    allowed_values: tuple[str, ...] | None = None
    notes: str | None = None

    @property
    def best_case(self) -> bool:
        """True if present in all three sources (no warnings)."""
        return self.in_dictionary and self.in_dataset and self.in_pdf


# ---------------------------------------------------------------------------
# Registry I/O
# ---------------------------------------------------------------------------


def _load_registry_json(path: Path) -> list[dict[str, Any]]:
    """Load the rich ``variables.json`` format and normalise to registry records.

    The rich format has a top-level ``variables`` dict keyed by variable name.
    Each entry is converted to the flat registry record shape expected by
    ``match_variables()`` and downstream consumers.
    """
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or "variables" not in data:
        raise VariableMatcherError(f"Invalid variables.json format in {path}")

    records: list[dict[str, Any]] = []
    seen_variables: set[str] = set()

    for var_name, entry in data["variables"].items():
        if not isinstance(var_name, str) or not var_name.strip():
            continue
        key = var_name.casefold()
        if key in seen_variables:
            raise VariableMatcherError(
                f"Duplicate variable in registry {path}: {var_name}"
            )
        seen_variables.add(key)

        source = entry.get("source", {})
        metadata = entry.get("metadata", {})
        records.append({
            "variable": var_name,
            "label": metadata.get("label") or "",
            "type": metadata.get("type") or "",
            "table": metadata.get("table") or "",
            "in_dictionary": bool(source.get("in_dictionary")),
            "in_dataset": bool(source.get("in_dataset")),
            "in_pdf": bool(source.get("in_pdf")),
            "description": entry.get("description"),
            "allowed_values": entry.get("allowed_values")
                or (list(entry["values"].values()) if entry.get("values") else None),
            "notes": metadata.get("notes"),
        })

    return sorted(records, key=lambda rec: rec["variable"].casefold())


def load_registry(path: str | Path) -> list[dict[str, Any]]:
    """Load ``variables.jsonl`` (or ``variables.json``) and return validated registry records.

    If *path* is a directory, the function first checks for ``variables.jsonl``
    (the flat JSONL format) and falls back to ``variables.json`` (the rich
    descriptive JSON format).
    """
    path = Path(path)
    if path.is_dir():
        jsonl_path = path / "variables.jsonl"
        json_path = path / "variables.json"
        if jsonl_path.exists():
            path = jsonl_path
        elif json_path.exists():
            path = json_path
        else:
            path = jsonl_path  # will raise FileNotFoundError below
    if not path.exists():
        raise FileNotFoundError(f"Variable registry not found: {path}")

    # Handle rich variables.json format
    if path.suffix == ".json" and not path.name.endswith(".jsonl"):
        return _load_registry_json(path)

    records: list[dict[str, Any]] = []
    seen_variables: set[str] = set()
    with path.open("r", encoding="utf-8") as fh:
        for line_number, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            payload = _load_registry_line(line, path=path, line_number=line_number)
            key = payload["variable"].casefold()
            if key in seen_variables:
                raise VariableMatcherError(
                    f"Duplicate variable in registry {path}: {payload['variable']}"
                )
            seen_variables.add(key)
            records.append(payload)
    return sorted(records, key=lambda rec: rec["variable"].casefold())


# ---------------------------------------------------------------------------
# Deterministic warning computation
# ---------------------------------------------------------------------------


def _compute_warnings(rec: dict[str, Any]) -> tuple[str, ...]:
    """Return deterministic warning strings for one registry record.

    No warning (best case) only if all three are True.
    Otherwise list exactly what is missing.
    """
    w: list[str] = []
    if not rec.get("in_dictionary"):
        w.append("Not found in dictionary")
    if not rec.get("in_dataset"):
        w.append("Not part of dataset")
    if not rec.get("in_pdf"):
        w.append("Not found in PDF")
    return tuple(w)


# ---------------------------------------------------------------------------
# Evidence matching
# ---------------------------------------------------------------------------


def _compile_exact_variable_pattern(variable: str) -> re.Pattern[str]:
    """Compile an exact variable matcher with identifier-safe boundaries."""
    return re.compile(
        rf"(?<![A-Za-z0-9_]){re.escape(variable)}(?![A-Za-z0-9_])",
        re.IGNORECASE,
    )


def match_variables(
    evidence_texts: Sequence[str],
    registry: list[dict[str, Any]],
) -> list[MatchedVariable]:
    """Match retrieved evidence text against the variable registry.

    This function is deterministic and code-only. It does not use the LLM.
    Only variables that exist in the registry and are confirmed in retrieved
    evidence are returned.

    Matching uses case-insensitive exact token-style boundaries so variables are
    not accepted as loose substrings inside larger identifiers.

    Args:
        evidence_texts: Retrieved clean evidence chunk texts.
        registry: Variable registry records loaded from ``variables.jsonl``.

    Returns:
        Alphabetically sorted ``MatchedVariable`` entries with deterministic
        warning strings.
    """
    if not evidence_texts or not registry:
        return []

    searchable_texts = [text for text in evidence_texts if isinstance(text, str) and text]
    if not searchable_texts:
        return []

    # Pre-compile exact-match patterns for registry variables.
    patterns: dict[str, re.Pattern[str]] = {
        rec["variable"]: _compile_exact_variable_pattern(rec["variable"])
        for rec in registry
        if rec.get("variable")
    }

    matched: list[MatchedVariable] = []
    for rec in registry:
        var = rec.get("variable", "")
        pat = patterns.get(var)
        if not pat or not any(pat.search(text) for text in searchable_texts):
            continue
        matched.append(
            MatchedVariable(
                name=var,
                label=rec.get("label", ""),
                in_dictionary=bool(rec.get("in_dictionary")),
                in_dataset=bool(rec.get("in_dataset")),
                in_pdf=bool(rec.get("in_pdf")),
                warnings=_compute_warnings(rec),
                description=rec.get("description"),
                allowed_values=tuple(rec["allowed_values"]) if rec.get("allowed_values") else None,
                notes=rec.get("notes"),
            )
        )

    return sorted(matched, key=lambda m: m.name.casefold())
