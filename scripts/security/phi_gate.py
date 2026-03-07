"""Query-time PHI gate — blocks PHI-like tokens before any LLM call.

Phase 3.4 (main.instructions.md §3.4):
  * Before any LLM call: scan user question + retrieved evidence chunks.
  * Block or redact further if PHI-like tokens found.

Uses both hard-coded regex patterns (authoritative) and Presidio (supporting).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["PHIGateResult", "phi_gate_check"]

# ---------------------------------------------------------------------------
# Hard-coded PHI regex patterns (authoritative layer)
# ---------------------------------------------------------------------------
_PHI_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PHONE", re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("MRN", re.compile(r"\bMRN[-:]?\s*\d{6,10}\b", re.IGNORECASE)),
    ("NUMERIC_ID", re.compile(r"\b\d{6,10}\b")),
    ("IP", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("AADHAAR", re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")),
    ("DATE_MDY", re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")),
    (
        "PERSON_NAME_PREFIX",
        re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\b"),
    ),
    ("PERSON_NAME", re.compile(r"\b[A-Z][a-z]{1,15}\s+[A-Z][a-z]{1,15}\b")),
]

# ---------------------------------------------------------------------------
# Optional Presidio support
# ---------------------------------------------------------------------------
_PRESIDIO_READY = False
_presidio_analyzer = None

try:
    from presidio_analyzer import AnalyzerEngine

    _presidio_analyzer = AnalyzerEngine()
    _PRESIDIO_READY = True
except Exception:  # noqa: BLE001
    pass


@dataclass(frozen=True, slots=True)
class PHIGateResult:
    """Outcome of a PHI gate scan."""

    blocked: bool
    findings: tuple[str, ...]

    def __bool__(self) -> bool:  # noqa: D105
        return not self.blocked  # truthy = safe


def _scan_regex(text: str) -> list[str]:
    hits: list[str] = []
    for label, pat in _PHI_PATTERNS:
        if pat.search(text):
            hits.append(label)
    return hits


def _scan_presidio(text: str, threshold: float = 0.6) -> list[str]:
    if not _PRESIDIO_READY or _presidio_analyzer is None:
        return []
    results = _presidio_analyzer.analyze(text=text, language="en")
    return [r.entity_type for r in results if r.score >= threshold]


def phi_gate_check(
    texts: str | Sequence[str],
    *,
    presidio: bool = True,
    threshold: float = 0.6,
) -> PHIGateResult:
    """Scan *texts* for PHI. Returns blocked=True if any PHI detected.

    Args:
        texts: Single string or sequence of strings to scan.
        presidio: Also run Presidio analyzer (if available). Default True.
        threshold: Minimum Presidio confidence score. Default 0.6.

    Returns:
        PHIGateResult with blocked flag and list of finding labels.
    """
    if isinstance(texts, str):
        texts = [texts]

    all_findings: list[str] = []
    for t in texts:
        all_findings.extend(_scan_regex(t))
        if presidio:
            all_findings.extend(_scan_presidio(t, threshold))

    unique = tuple(sorted(set(all_findings)))
    return PHIGateResult(blocked=len(unique) > 0, findings=unique)
