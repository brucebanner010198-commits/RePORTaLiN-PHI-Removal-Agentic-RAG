"""Query-time PHI gate — blocks PHI-like tokens before any LLM call.

Phase 3.4 (main.instructions.md §3.4):
  * Before any LLM call: scan user question + retrieved evidence chunks.
  * Block or redact further if PHI-like tokens found.

Uses both hard-coded regex patterns (authoritative) and Presidio (supporting).

Pattern tiers:
  * **BLOCKING** — high-confidence PHI (SSN, email, phone, MRN, Aadhaar, IP,
    titled names like "Dr. Smith"). Any match → blocked=True.
  * **WARN-ONLY** — lower-confidence heuristics (bare numeric IDs, plain two-word
    capitalized strings, M/D/Y dates). These produce findings for logging but do
    NOT block the request, reducing false positives on legitimate clinical queries.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["PHIGateResult", "phi_gate_check"]

# ---------------------------------------------------------------------------
# Hard-coded PHI regex patterns — two tiers
# ---------------------------------------------------------------------------

# BLOCKING: high-confidence PHI patterns — any match triggers block.
_BLOCKING_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PHONE", re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("MRN", re.compile(r"\bMRN[-:]?\s*\d{6,10}\b", re.IGNORECASE)),
    ("IP", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("AADHAAR", re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")),
    (
        "PERSON_NAME_PREFIX",
        re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\b"),
    ),
    # ISO datetime: YYYY-MM-DD or YYYY-MM-DD HH:MM:SS (clinical timestamps)
    (
        "DATE_ISO",
        re.compile(
            r"\b(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])(?:\s+\d{2}:\d{2}:\d{2})?\b"
        ),
    ),
    # Indian PAN number: 5 uppercase + 4 digits + 1 uppercase
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
]

# WARN-ONLY: lower-confidence heuristics — recorded in findings but never block.
# NUMERIC_ID now requires ≥8 digits to avoid matching study codes, ages, counts.
_WARN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("NUMERIC_ID", re.compile(r"\b\d{8,10}\b")),
    ("DATE_MDY", re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")),
    ("PERSON_NAME", re.compile(r"\b[A-Z][a-z]{2,15}\s+[A-Z][a-z]{2,15}\b")),
]

# Combined list for backward-compatible access by phi_sanitizer (offline path).
_PHI_PATTERNS: list[tuple[str, re.Pattern[str]]] = _BLOCKING_PATTERNS + _WARN_PATTERNS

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


def _scan_regex(text: str) -> tuple[list[str], list[str]]:
    """Return (blocking_hits, warn_hits) from regex scan."""
    blocking: list[str] = []
    warnings: list[str] = []
    for label, pat in _BLOCKING_PATTERNS:
        if pat.search(text):
            blocking.append(label)
    for label, pat in _WARN_PATTERNS:
        if pat.search(text):
            warnings.append(label)
    return blocking, warnings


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
    """Scan *texts* for PHI. Returns blocked=True only for high-confidence PHI.

    Low-confidence heuristics (NUMERIC_ID, DATE_MDY, PERSON_NAME) are recorded
    in ``findings`` for audit logging but do **not** trigger blocking, reducing
    false positives on legitimate clinical research queries.

    Args:
        texts: Single string or sequence of strings to scan.
        presidio: Also run Presidio analyzer (if available). Default True.
        threshold: Minimum Presidio confidence score. Default 0.6.

    Returns:
        PHIGateResult with blocked flag and list of finding labels.
    """
    if isinstance(texts, str):
        texts = [texts]

    all_blocking: list[str] = []
    all_findings: list[str] = []
    for t in texts:
        blocking, warnings = _scan_regex(t)
        all_blocking.extend(blocking)
        all_findings.extend(blocking)
        all_findings.extend(warnings)
        if presidio:
            presidio_hits = _scan_presidio(t, threshold)
            # Presidio hits are treated as blocking (high-confidence NER)
            all_blocking.extend(presidio_hits)
            all_findings.extend(presidio_hits)

    unique = tuple(sorted(set(all_findings)))
    return PHIGateResult(blocked=len(set(all_blocking)) > 0, findings=unique)
