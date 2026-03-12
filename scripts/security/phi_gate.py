"""Query-time PHI gate — blocks PHI-like tokens before any LLM call.

Phase 3.4 (main.instructions.md §3.4):
  * Before any LLM call: scan user question + retrieved evidence chunks.
  * Block or redact further if PHI-like tokens found.

Uses the centralized jurisdiction-aware registry (:mod:`scripts.security.phi_rules`)
for both hard-coded regex patterns (authoritative) and Presidio (supporting).

Pattern tiers:
  * **BLOCKING** — high-confidence PHI (SSN, email, phone, MRN, Aadhaar, IP,
    titled names like "Dr. Smith"). Any match → blocked=True.
  * **WARN-ONLY** — lower-confidence heuristics (bare numeric IDs, plain two-word
    capitalized strings, M/D/Y dates). These produce findings for logging but do
    NOT block the request, reducing false positives on legitimate clinical queries.

Jurisdiction support:
  * Default jurisdiction is loaded from :data:`config.PHI_JURISDICTION` (``"IN"``
    for India DPDPA, ``"US"`` for US HIPAA).
  * Callers can override jurisdiction per-call via the ``jurisdiction`` parameter.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from scripts.security.phi_rules import (
    get_all_patterns,
    get_blocking_patterns,
    get_warn_patterns,
)
from scripts.utils.logging_system import phi_audit_event

__all__ = ["PHIGateResult", "phi_gate_check"]

# ---------------------------------------------------------------------------
# Resolve default jurisdiction once at import time
# ---------------------------------------------------------------------------
try:
    from config import PHI_JURISDICTION as _DEFAULT_JURISDICTION
except Exception:  # noqa: BLE001
    _DEFAULT_JURISDICTION = "IN"

# ---------------------------------------------------------------------------
# Backward-compatible module-level pattern lists (used by phi_sanitizer)
# ---------------------------------------------------------------------------
# These are initialized for the default jurisdiction so that existing code
# that imports ``_PHI_PATTERNS`` or ``_BLOCKING_PATTERNS`` keeps working.
_BLOCKING_PATTERNS: list[tuple[str, re.Pattern[str]]] = get_blocking_patterns(_DEFAULT_JURISDICTION)
_WARN_PATTERNS: list[tuple[str, re.Pattern[str]]] = get_warn_patterns(_DEFAULT_JURISDICTION)
_PHI_PATTERNS: list[tuple[str, re.Pattern[str]]] = get_all_patterns(_DEFAULT_JURISDICTION)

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
    jurisdiction: str = _DEFAULT_JURISDICTION

    def __bool__(self) -> bool:  # noqa: D105
        return not self.blocked  # truthy = safe


def _scan_regex(
    text: str,
    blocking: list[tuple[str, re.Pattern[str]]],
    warn: list[tuple[str, re.Pattern[str]]],
) -> tuple[list[str], list[str]]:
    """Return (blocking_hits, warn_hits) from regex scan."""
    blocking_hits: list[str] = []
    warnings: list[str] = []
    for label, pat in blocking:
        if pat.search(text):
            blocking_hits.append(label)
    for label, pat in warn:
        if pat.search(text):
            warnings.append(label)
    return blocking_hits, warnings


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
    jurisdiction: str | None = None,
) -> PHIGateResult:
    """Scan *texts* for PHI. Returns blocked=True only for high-confidence PHI.

    Low-confidence heuristics (NUMERIC_ID, DATE_MDY, PERSON_NAME) are recorded
    in ``findings`` for audit logging but do **not** trigger blocking, reducing
    false positives on legitimate clinical research queries.

    Args:
        texts: Single string or sequence of strings to scan.
        presidio: Also run Presidio analyzer (if available). Default True.
        threshold: Minimum Presidio confidence score. Default 0.6.
        jurisdiction: ISO 3166-1 alpha-2 country code (``"IN"`` or ``"US"``).
            Defaults to :data:`config.PHI_JURISDICTION`.

    Returns:
        PHIGateResult with blocked flag, list of finding labels, and
        the jurisdiction used for the scan.
    """
    jur = (jurisdiction or _DEFAULT_JURISDICTION).upper()

    # Load patterns for the requested jurisdiction
    blocking_pats = get_blocking_patterns(jur)
    warn_pats = get_warn_patterns(jur)

    if isinstance(texts, str):
        texts = [texts]

    all_blocking: list[str] = []
    all_findings: list[str] = []
    for t in texts:
        blocking, warnings = _scan_regex(t, blocking_pats, warn_pats)
        all_blocking.extend(blocking)
        all_findings.extend(blocking)
        all_findings.extend(warnings)
        if presidio:
            presidio_hits = _scan_presidio(t, threshold)
            # Presidio hits are treated as blocking (high-confidence NER)
            all_blocking.extend(presidio_hits)
            all_findings.extend(presidio_hits)

    unique = tuple(sorted(set(all_findings)))
    is_blocked = len(set(all_blocking)) > 0

    # Emit structured PHI audit event
    if unique:
        phi_audit_event(
            "gate_block" if is_blocked else "gate_warn",
            jurisdiction=jur,
            blocked=is_blocked,
            findings=list(unique),
        )

    return PHIGateResult(
        blocked=is_blocked,
        findings=unique,
        jurisdiction=jur,
    )
