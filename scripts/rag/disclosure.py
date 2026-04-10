"""Tiered disclosure system for RePORTaLiN.

Tier 1 — Availability: Study-context preamble (first turn).
Tier 2 — Integrity (age): 90+ age-cap reminder when age-related queries detected.
Tier 3 — Confidentiality: PHI methodology explanation when data-privacy queries detected.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# Keywords that trigger Tier 2 (age-cap disclosure)
AGE_INTENT_KEYWORDS = re.compile(
    r"\b(age|elderly|geriatric|older\s+adult|year[s]?\s*old|pediatric|infant|"
    r"child|adolescent|senior|centenarian|nonagenarian|octogenarian|"
    r"age[\s_-]?(group|range|distribution|bracket|category))\b",
    re.IGNORECASE,
)

# Keywords that trigger Tier 3 (PHI methodology disclosure)
PHI_INTENT_KEYWORDS = re.compile(
    r"\b(phi|protected\s+health|de-?identif|anonym|pseudonym|privacy|"
    r"hipaa|dpdpa|rectifier|re-?identify|original\s+(name|id|date)|"
    r"real\s+(name|identity)|patient\s+name|subject\s+id)\b",
    re.IGNORECASE,
)

TIER1_PREAMBLE = (
    "This response is based on the de-identified {study_name} study data. "
    "All clinical dates have been removed and ages ≥90 are capped to protect privacy."
)

TIER2_AGE_CAP_NOTICE = (
    "Note: Ages 90 and above are capped to '90+' in this dataset. "
    "Any analysis involving age groups should account for this ceiling effect."
)

TIER3_PHI_METHODOLOGY = (
    "This study uses a multi-layer de-identification pipeline: "
    "field-name-aware column drops, sequential tokenization of identifiers, "
    "Presidio NER scanning, and regex pattern sweeps. "
    "A Rectifier holds the sole decryption key for reversing pseudonymized IDs "
    "under strict regulatory justification only."
)


def get_disclosure(
    query: str,
    *,
    study_name: str = "Indo-VAP",
    is_first_turn: bool = False,
) -> str:
    """Determine which disclosure tier(s) to include.

    Args:
        query: The user's current query.
        study_name: Study name for the preamble.
        is_first_turn: Whether this is the first message in the session.

    Returns:
        Disclosure text to prepend to the response (empty if none triggered).
    """
    parts: list[str] = []

    # Tier 1 — first turn preamble
    if is_first_turn:
        parts.append(TIER1_PREAMBLE.format(study_name=study_name))

    # Tier 2 — age-cap notice
    if AGE_INTENT_KEYWORDS.search(query):
        parts.append(TIER2_AGE_CAP_NOTICE)
        logger.debug("Tier 2 disclosure triggered for query: %.60s", query)

    # Tier 3 — PHI methodology
    if PHI_INTENT_KEYWORDS.search(query):
        parts.append(TIER3_PHI_METHODOLOGY)
        logger.debug("Tier 3 disclosure triggered for query: %.60s", query)

    return "\n\n".join(parts)
