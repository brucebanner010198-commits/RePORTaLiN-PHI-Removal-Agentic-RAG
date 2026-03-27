"""Tests for context-aware clinical free-text protection.

Validates that clinical death notations (Indian idiom "expired") and their
common misspellings are NOT corrupted by the PHI regex/Presidio sweep.

Real-world CRF data from Indian clinical sites contains frequent typos of
"patient" (patent, patiant, pateint, paitent, ptient) and "expired"
(expird, expierd, expried).  The pipeline must protect ALL of these from
redaction while still catching real PHI embedded nearby.

Coverage:
  1. is_clinical_free_text() — unit tests for pattern matching
  2. is_clinical_phrase() — two-word misspelling combos
  3. _redact_text() — integration: clinical text passes through unmodified
  4. _sanitize_record (via sanitize_raw_jsonl) — end-to-end pipeline
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.security.clinical_allowlist import (
    is_clinical_free_text,
    is_clinical_phrase,
)
from scripts.security.phi_sanitizer import sanitize_raw_jsonl


# ============================================================================
# Helper: sanitize a single record and return the clean JSONL text
# ============================================================================


def _sanitize_record_text(
    tmp_path: Path,
    record: dict,
    filename: str = "test.jsonl",
) -> str:
    """Write one raw record, sanitize it, and return the clean JSONL text."""
    raw = tmp_path / "raw"
    ds = raw / "datasets" / "cleaned"
    ds.mkdir(parents=True, exist_ok=True)
    (ds / filename).write_text(json.dumps(record) + "\n", encoding="utf-8")

    output_root = tmp_path / "output" / "TestStudy"
    clean_jsonl = output_root / "trio_bundle"
    audit = output_root / "audit"
    vault = output_root / "keyvault"

    sanitize_raw_jsonl(
        raw,
        clean_jsonl,
        audit,
        vault,
        presidio=False,
        jurisdiction="IN",
    )
    return (clean_jsonl / "datasets" / filename).read_text(encoding="utf-8")


# ============================================================================
# 1. is_clinical_free_text() — unit tests
# ============================================================================


class TestIsClinicalFreeText:
    """Unit tests for the is_clinical_free_text() function."""

    # ── Correct spellings ──

    @pytest.mark.parametrize(
        "text",
        [
            "EXPIRED",
            "expired",
            "Expired",
            "PATIENT EXPIRED",
            "patient expired",
            "Patient Expired",
            "PARTICIPANT EXPIRED",
            "SUBJECT EXPIRED",
            "PT EXPIRED",
        ],
        ids=lambda x: x[:40],
    )
    def test_correct_spelling_detected(self, text: str) -> None:
        assert is_clinical_free_text(text) is True, f"{text!r} not detected"

    # ── Misspellings of "patient" ──

    @pytest.mark.parametrize(
        "text,desc",
        [
            ("PATENT EXPIRED", "patent for patient"),
            ("PATIANT EXPIRED", "patiant for patient"),
            ("PATEINT EXPIRED", "pateint for patient"),
            ("PAITENT EXPIRED", "paitent for patient"),
            ("Patent expired", "patent title case"),
            ("patent expired", "patent lowercase"),
            ("PATENT EXPIRD", "patent + expird"),
        ],
        ids=lambda x: x if isinstance(x, str) and len(x) < 30 else "",
    )
    def test_patient_misspellings(self, text: str, desc: str) -> None:
        assert is_clinical_free_text(text) is True, f"{text!r} ({desc}) not detected"

    # ── Misspellings of "expired" ──

    @pytest.mark.parametrize(
        "text,desc",
        [
            ("PATIENT EXPIRD", "expird"),
            ("PATIENT EXPIERD", "expierd"),
            ("PATIENT EXPRIED", "expried"),
            ("PT EXPIRD", "pt + expird"),
            ("EXPIRD", "bare expird"),
            ("EXPIERD", "bare expierd"),
            ("EXPRIED", "bare expried"),
        ],
        ids=lambda x: x if isinstance(x, str) and len(x) < 30 else "",
    )
    def test_expired_misspellings(self, text: str, desc: str) -> None:
        assert is_clinical_free_text(text) is True, f"{text!r} ({desc}) not detected"

    # ── Double misspellings (both patient AND expired wrong) ──

    @pytest.mark.parametrize(
        "text",
        [
            "PATENT EXPIRD",
            "PATIANT EXPIERD",
            "PATEINT EXPRIED",
            "PAITENT EXPIRD",
        ],
    )
    def test_double_misspellings(self, text: str) -> None:
        assert is_clinical_free_text(text) is True, f"Double typo {text!r} not detected"

    # ── Death date notations ──

    @pytest.mark.parametrize(
        "text",
        [
            "EXPIRED ON 29/09/18",
            "PATIENT EXPIRED ON 2018-09-29",
            "PATENT EXPIRED ON: 5.07.17",
            "PT EXPIRED ON 12 07 18",
            "EXPIRED ON 29/09/2018",
            "PATIANT EXPIRD ON 01/01/20",
        ],
    )
    def test_death_date_notations(self, text: str) -> None:
        assert is_clinical_free_text(text) is True, f"{text!r} not detected"

    # ── Compound clinical notes ──

    @pytest.mark.parametrize(
        "text",
        [
            "DOTS CARD HANDOVER TO STS PT EXPIRED",
            "TRANSFER TO PHC PATIENT EXPIRED",
            "CARD HANDOVER PATENT EXPIRED",
            "DOTS CARD HANDOVER EXPIRD",
        ],
    )
    def test_compound_notes(self, text: str) -> None:
        assert is_clinical_free_text(text) is True, f"{text!r} not detected"

    # ── "died" / "death" notations ──

    @pytest.mark.parametrize(
        "text",
        [
            "DIED",
            "DIED ON 2018-09-29",
            "DEATH ON 29/09/18",
            "DEATH DUE TO TB",
            "DIED AT HOSPITAL",
            "DEATH IN ICU",
        ],
    )
    def test_died_death_notations(self, text: str) -> None:
        assert is_clinical_free_text(text) is True, f"{text!r} not detected"

    # ── Negative cases: things that should NOT match ──

    @pytest.mark.parametrize(
        "text",
        [
            "PATIENT NAME: JOHN",       # not a death notation
            "ENROLLED ON 29/09/18",      # not expired
            "TREATMENT COMPLETED",       # clinical but not death
            "AGE 45",                    # not related
            "",                          # empty
            "   ",                       # whitespace only
            "12345",                     # number
            "PATENT OFFICE",             # patent in non-clinical context
        ],
    )
    def test_negative_cases(self, text: str) -> None:
        assert is_clinical_free_text(text) is False, f"{text!r} false-positive"


# ============================================================================
# 2. is_clinical_phrase() — two-word misspelling combos
# ============================================================================


class TestIsClinicalPhraseMisspellings:
    """Test that two-word combos with misspellings are clinical phrases."""

    @pytest.mark.parametrize(
        "phrase",
        [
            "patient expired",
            "patent expired",
            "patiant expired",
            "pateint expired",
            "paitent expired",
            "pt expired",
            "participant expired",
            "subject expired",
            "patient expird",
            "patent expird",
            "patient expierd",
            "patent expierd",
        ],
    )
    def test_misspelling_in_phrase_list(self, phrase: str) -> None:
        """Common misspellings are in CLINICAL_PHRASES or pass the single-word check."""
        assert is_clinical_phrase(phrase) is True, f"{phrase!r} not recognized"


# ============================================================================
# 3. End-to-end: sanitizer preserves clinical free-text
# ============================================================================


class TestSanitizerPreservesClinicalFreeText:
    """End-to-end: clinical death notations survive the sanitizer intact."""

    @pytest.mark.parametrize(
        "value",
        [
            "PATIENT EXPIRED",
            "PATENT EXPIRED",
            "PATIANT EXPIRED",
            "PT EXPIRED",
            "EXPIRED",
            "PATIENT EXPIRD",
            "PATENT EXPIRD",
        ],
    )
    def test_death_notation_preserved(self, tmp_path: Path, value: str) -> None:
        record = {
            "FUA_CNTCNDSP": value,
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        parsed = json.loads(content.strip())
        assert parsed["FUA_CNTCNDSP"] == value, (
            f"Clinical notation {value!r} was corrupted: got {parsed['FUA_CNTCNDSP']!r}"
        )

    def test_death_date_notation_preserved(self, tmp_path: Path) -> None:
        record = {
            "TC_NOCARDSP": "EXPIRED ON 29/09/18",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        parsed = json.loads(content.strip())
        assert parsed["TC_NOCARDSP"] == "EXPIRED ON 29/09/18"

    def test_compound_note_preserved(self, tmp_path: Path) -> None:
        record = {
            "FUA_CNTCNDSP": "DOTS CARD HANDOVER TO STS PT EXPIRED",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        parsed = json.loads(content.strip())
        assert parsed["FUA_CNTCNDSP"] == "DOTS CARD HANDOVER TO STS PT EXPIRED"

    def test_misspelled_death_date_preserved(self, tmp_path: Path) -> None:
        record = {
            "notes": "PATENT EXPIRD ON 01/01/20",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        parsed = json.loads(content.strip())
        assert parsed["notes"] == "PATENT EXPIRD ON 01/01/20"

    def test_real_phi_still_redacted(self, tmp_path: Path) -> None:
        """Ensure real PHI in non-clinical fields is still caught."""
        record = {
            "patient_name": "Ravi Kumar",
            "notes": "PATIENT EXPIRED",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        parsed = json.loads(content.strip())
        # The name should be pseudonymized
        assert "Ravi Kumar" not in content
        # But the clinical note should be preserved
        assert parsed["notes"] == "PATIENT EXPIRED"
