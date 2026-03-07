"""Variable matching + warning computation for retrieved evidence.

Phase 6.2–6.3 (main.instructions.md §6.2, §6.3):
  * Scan evidence texts against variable registry (exact word-boundary match).
  * Compute ALLOWED_VARIABLES with presence flags.
  * Compute deterministic warnings per §6.3 policy:
    - No warning only if in_dictionary AND in_dataset AND in_pdf.
    - Otherwise, list exactly what is missing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = ["MatchedVariable", "match_variables", "load_registry"]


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

    @property
    def best_case(self) -> bool:
        """True if present in all three sources (no warnings)."""
        return self.in_dictionary and self.in_dataset and self.in_pdf


# ---------------------------------------------------------------------------
# Registry I/O
# ---------------------------------------------------------------------------


def load_registry(path: str | Path) -> list[dict[str, Any]]:
    """Load variables.jsonl and return list of registry records."""
    path = Path(path)
    if path.is_dir():
        path = path / "variables.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"Variable registry not found: {path}")
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            records.append(json.loads(line))
    return records


# ---------------------------------------------------------------------------
# Warning computation (§6.3 — deterministic, code-only)
# ---------------------------------------------------------------------------


def _compute_warnings(rec: dict[str, Any]) -> tuple[str, ...]:
    """Return warning strings for a variable record per §6.3 policy.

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
# Matching
# ---------------------------------------------------------------------------


def match_variables(
    evidence_texts: Sequence[str],
    registry: list[dict[str, Any]],
) -> list[MatchedVariable]:
    """Scan *evidence_texts* for registry variables. Return matched + warnings.

    Uses exact word-boundary matching (case-insensitive) per §4.2 / §6.2.
    Only variables confirmed in registry AND found in evidence are returned
    (no false positives — never invented by LLM).

    Args:
        evidence_texts: Chunk texts from the evidence block.
        registry: Variable registry records (from ``load_registry``).

    Returns:
        Sorted list of :class:`MatchedVariable` with deterministic warnings.
    """
    if not evidence_texts or not registry:
        return []

    combined = "\n".join(evidence_texts)

    # Pre-compile patterns
    patterns: dict[str, re.Pattern[str]] = {
        rec["variable"]: re.compile(rf"\b{re.escape(rec['variable'])}\b", re.IGNORECASE)
        for rec in registry
        if rec.get("variable")
    }

    matched: list[MatchedVariable] = []
    for rec in registry:
        var = rec.get("variable", "")
        pat = patterns.get(var)
        if not pat or not pat.search(combined):
            continue
        matched.append(
            MatchedVariable(
                name=var,
                label=rec.get("label", ""),
                in_dictionary=bool(rec.get("in_dictionary")),
                in_dataset=bool(rec.get("in_dataset")),
                in_pdf=bool(rec.get("in_pdf")),
                warnings=_compute_warnings(rec),
            )
        )

    return sorted(matched, key=lambda m: m.name)
