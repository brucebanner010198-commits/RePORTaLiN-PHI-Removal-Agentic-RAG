"""Canonical query-time PHI gate for RePORTaLiN.

This module is the single supported PHI gate used before any retrieval-backed
LLM call. It scans user queries and retrieved clean evidence text for PHI-like
content using the jurisdiction-aware regex registry from ``phi_rules`` and,
optionally, Microsoft Presidio as a supporting detector.

Detection tiers:
- blocking patterns: high-confidence PHI findings that must block the request
- warn-only patterns: lower-confidence heuristics that are logged but do not block
- optional Presidio findings: supporting NER-based findings treated as blocking

Design rules:
- Blocking behavior is deterministic for the configured regex registry.
- Presidio is optional and must degrade gracefully when unavailable.
- Findings are normalized, deduplicated, and audit-logged.
- Query-time callers receive a typed result object only; no exceptions for normal matches.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from scripts.security.phi_rules import (
    get_all_patterns,
    get_blocking_patterns,
    get_warn_patterns,
)
from scripts.utils import logging_system as log
from scripts.utils.logging_system import phi_audit_event

__all__ = ["PHIGateConfigError", "PHIGateResult", "phi_gate_check"]


class PHIGateConfigError(ValueError):
    """Raised when PHI gate configuration input is malformed."""


# ---------------------------------------------------------------------------
# Resolve default jurisdiction once at import time
# ---------------------------------------------------------------------------


def _resolve_default_jurisdiction() -> str:
    try:
        from config import PHI_JURISDICTION

        return str(PHI_JURISDICTION)
    except Exception:
        return "IN"


_DEFAULT_JURISDICTION: str = _resolve_default_jurisdiction()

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
def _init_presidio() -> tuple[bool, Any]:
    try:
        from presidio_analyzer import AnalyzerEngine

        return True, AnalyzerEngine()
    except Exception:
        log.debug("Presidio AnalyzerEngine unavailable; falling back to regex-only PHI gate")
        return False, None


_PRESIDIO_READY, _presidio_analyzer = _init_presidio()


@dataclass(frozen=True, slots=True)
class PHIGateResult:
    """Outcome of a PHI gate scan."""

    blocked: bool
    findings: tuple[str, ...]
    jurisdiction: str = _DEFAULT_JURISDICTION

    def __bool__(self) -> bool:
        return not self.blocked  # truthy = safe


def _normalize_threshold(threshold: float) -> float:
    """Validate and normalize the Presidio score threshold."""
    if not isinstance(threshold, (int, float)):  # type: ignore[reportUnnecessaryIsinstance]  # runtime guard
        raise PHIGateConfigError("threshold must be numeric")
    value = float(threshold)
    if not 0.0 <= value <= 1.0:
        raise PHIGateConfigError("threshold must be between 0.0 and 1.0")
    return value


def _normalize_jurisdiction(jurisdiction: str | None) -> str:
    """Validate and normalize the requested jurisdiction code."""
    jur = (jurisdiction or _DEFAULT_JURISDICTION).strip().upper()
    if not jur:
        raise PHIGateConfigError("jurisdiction must not be empty")
    return jur


def _normalize_texts(texts: str | Sequence[str]) -> list[str]:
    """Normalize input text payloads into a validated list of strings."""
    if isinstance(texts, str):
        return [texts]
    if not isinstance(texts, Sequence):  # type: ignore[reportUnnecessaryIsinstance]  # runtime guard
        raise PHIGateConfigError("texts must be a string or a sequence of strings")

    normalized: list[str] = []
    for idx, item in enumerate(texts):
        if not isinstance(item, str):  # type: ignore[reportUnnecessaryIsinstance]  # runtime guard
            raise PHIGateConfigError(f"texts[{idx}] must be a string")
        normalized.append(item)
    return normalized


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
    """Return Presidio findings above threshold, or an empty list if unavailable."""
    if not _PRESIDIO_READY or _presidio_analyzer is None:
        return []
    results = _presidio_analyzer.analyze(
        text=text,
        language="en",
        score_threshold=threshold,
    )
    return [str(r.entity_type) for r in results]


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
    jur = _normalize_jurisdiction(jurisdiction)
    score_threshold = _normalize_threshold(threshold)

    texts = _normalize_texts(texts)

    # Load patterns for the requested jurisdiction
    blocking_pats = get_blocking_patterns(jur)
    warn_pats = get_warn_patterns(jur)

    all_blocking: list[str] = []
    all_findings: list[str] = []
    for t in texts:
        blocking, warnings = _scan_regex(t, blocking_pats, warn_pats)
        all_blocking.extend(blocking)
        all_findings.extend(blocking)
        all_findings.extend(warnings)
        if presidio:
            presidio_hits = _scan_presidio(t, score_threshold)
            # Presidio hits are treated as blocking (high-confidence NER)
            all_blocking.extend(presidio_hits)
            all_findings.extend(presidio_hits)

    unique = tuple(sorted(set(all_findings)))
    is_blocked = bool(set(all_blocking))

    # Emit structured PHI audit event
    if unique:
        phi_audit_event(
            "gate_block" if is_blocked else "gate_warn",
            jurisdiction=jur,
            blocked=is_blocked,
            findings=list(unique),
        )

    if not unique:
        return PHIGateResult(
            blocked=False,
            findings=(),
            jurisdiction=jur,
        )

    return PHIGateResult(
        blocked=is_blocked,
        findings=unique,
        jurisdiction=jur,
    )
