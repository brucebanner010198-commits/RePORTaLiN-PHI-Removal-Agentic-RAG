"""Tests for jurisdiction-aware PHI detection (phi_rules + phi_gate + phi_sanitizer).

Validates that:
  * The centralized registry returns correct patterns per jurisdiction.
  * PHI gate uses jurisdiction-specific patterns.
  * PHI sanitizer uses jurisdiction-specific field rules and regex patterns.
  * Default jurisdiction (IN) is applied when not explicitly set.
  * Invalid jurisdictions raise ValueError.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.security.phi_gate import PHIGateResult, phi_gate_check
from scripts.security.phi_rules import (
    SUPPORTED_JURISDICTIONS,
    get_all_patterns,
    get_blocking_patterns,
    get_field_rules,
    get_warn_patterns,
)
from scripts.security.phi_sanitizer import sanitize_raw_jsonl

# ============================================================================
# phi_rules registry tests
# ============================================================================


class TestPhiRulesRegistry:
    """Tests for the centralized jurisdiction-aware PHI pattern registry."""

    def test_supported_jurisdictions(self) -> None:
        assert "IN" in SUPPORTED_JURISDICTIONS
        assert "US" in SUPPORTED_JURISDICTIONS

    def test_invalid_jurisdiction_raises(self) -> None:
        with pytest.raises(ValueError, match="Unsupported jurisdiction"):
            get_blocking_patterns("XX")
        with pytest.raises(ValueError, match="Unsupported jurisdiction"):
            get_warn_patterns("XX")
        with pytest.raises(ValueError, match="Unsupported jurisdiction"):
            get_field_rules("XX")

    @pytest.mark.parametrize("jur", ["IN", "US"])
    def test_blocking_patterns_non_empty(self, jur: str) -> None:
        patterns = get_blocking_patterns(jur)
        assert len(patterns) > 0
        # Every entry is (label, compiled_regex)
        for label, pat in patterns:
            assert isinstance(label, str)
            assert hasattr(pat, "search")

    @pytest.mark.parametrize("jur", ["IN", "US"])
    def test_warn_patterns_non_empty(self, jur: str) -> None:
        patterns = get_warn_patterns(jur)
        assert len(patterns) > 0

    @pytest.mark.parametrize("jur", ["IN", "US"])
    def test_field_rules_non_empty(self, jur: str) -> None:
        rules = get_field_rules(jur)
        assert len(rules) > 0
        for pat, category, action in rules:
            assert hasattr(pat, "search")
            assert isinstance(category, str)
            assert action in ("pseudo", "drop", "jitter", "cap", "mask_year", "tokenize", "tokenize_family", "suppress_small_cell", "flag_review", "keep")

    def test_all_patterns_combines_blocking_and_warn(self) -> None:
        for jur in SUPPORTED_JURISDICTIONS:
            all_pats = get_all_patterns(jur)
            blocking = get_blocking_patterns(jur)
            warn = get_warn_patterns(jur)
            assert len(all_pats) == len(blocking) + len(warn)

    def test_india_has_aadhaar_pattern(self) -> None:
        labels = {label for label, _ in get_blocking_patterns("IN")}
        assert "AADHAAR" in labels

    def test_india_has_pan_pattern(self) -> None:
        labels = {label for label, _ in get_blocking_patterns("IN")}
        assert "PAN" in labels

    def test_us_has_mbi_pattern(self) -> None:
        labels = {label for label, _ in get_blocking_patterns("US")}
        assert "MBI" in labels

    def test_common_patterns_present_in_both(self) -> None:
        """SSN, PHONE, EMAIL, MRN, IP should appear in both jurisdictions."""
        for jur in SUPPORTED_JURISDICTIONS:
            labels = {label for label, _ in get_blocking_patterns(jur)}
            for expected in ("SSN", "PHONE", "EMAIL", "MRN", "IP"):
                assert expected in labels, f"{expected} missing in {jur} blocking"

    def test_india_field_rules_include_aadhaar(self) -> None:
        categories = {cat for _, cat, _ in get_field_rules("IN")}
        assert "AADHAAR" in categories

    def test_us_field_rules_include_health_plan(self) -> None:
        categories = {cat for _, cat, _ in get_field_rules("US")}
        assert "HEALTH_PLAN" in categories

    def test_common_field_rules_in_both(self) -> None:
        """SUBJECT_ID, DOB, SSN, MRN should appear in both jurisdictions' field rules."""
        for jur in SUPPORTED_JURISDICTIONS:
            categories = {cat for _, cat, _ in get_field_rules(jur)}
            for expected in ("SUBJECT_ID", "DOB", "SSN", "MRN"):
                assert expected in categories, f"{expected} missing in {jur} field rules"


# ============================================================================
# phi_gate jurisdiction tests
# ============================================================================


class TestPhiGateJurisdiction:
    """Tests for jurisdiction-aware PHI gate."""

    def test_default_jurisdiction_is_in(self) -> None:
        result = phi_gate_check("Hello world", presidio=False)
        assert result.jurisdiction == "IN"

    def test_explicit_jurisdiction_us(self) -> None:
        result = phi_gate_check("Hello world", presidio=False, jurisdiction="US")
        assert result.jurisdiction == "US"

    def test_aadhaar_blocks_in_india(self) -> None:
        result = phi_gate_check("ID is 1234 5678 9012", presidio=False, jurisdiction="IN")
        assert result.blocked is True
        assert "AADHAAR" in result.findings

    def test_ssn_blocks_in_both_jurisdictions(self) -> None:
        text = "SSN 123-45-6789"
        for jur in ("IN", "US"):
            result = phi_gate_check(text, presidio=False, jurisdiction=jur)
            assert result.blocked is True, f"SSN not blocked in {jur}"
            assert "SSN" in result.findings

    def test_email_blocks_in_both_jurisdictions(self) -> None:
        text = "Contact user@example.com"
        for jur in ("IN", "US"):
            result = phi_gate_check(text, presidio=False, jurisdiction=jur)
            assert result.blocked is True

    def test_safe_text_passes_in_both_jurisdictions(self) -> None:
        text = "What is the enrollment rate?"
        for jur in ("IN", "US"):
            result = phi_gate_check(text, presidio=False, jurisdiction=jur)
            assert result.blocked is False

    def test_result_includes_jurisdiction(self) -> None:
        result = phi_gate_check("test", presidio=False, jurisdiction="US")
        assert isinstance(result, PHIGateResult)
        assert result.jurisdiction == "US"

    def test_case_insensitive_jurisdiction(self) -> None:
        result = phi_gate_check("test", presidio=False, jurisdiction="in")
        assert result.jurisdiction == "IN"


# ============================================================================
# phi_sanitizer jurisdiction tests
# ============================================================================

_INDIA_RECORDS = [
    {
        "SUBJID": "SUBJ-IN-001",
        "aadhaar_no": "1234 5678 9012",
        "pan_number": "ABCDE1234F",
        "IS_BIRTHDAT": "1990-05-15 00:00:00",
        "IS_MUNIC": "Bangalore",
        "notes": "Standard enrollment form completed",
        "source_file": "india_enrollment.xlsx",
    },
]

_US_RECORDS = [
    {
        "SUBJID": "SUBJ-US-001",
        "ssn": "123-45-6789",
        "mrn": "MRN-12345678",
        "IS_BIRTHDAT": "1985-03-20 00:00:00",
        "zip_code": "90210",
        "notes": "Patient enrolled at clinic",
        "source_file": "us_enrollment.xlsx",
    },
]


@pytest.fixture()
def india_raw_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    ds = raw / "datasets" / "cleaned"
    ds.mkdir(parents=True, exist_ok=True)
    (ds / "india_enrollment.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _INDIA_RECORDS) + "\n",
        encoding="utf-8",
    )
    return raw


@pytest.fixture()
def us_raw_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    ds = raw / "datasets" / "cleaned"
    ds.mkdir(parents=True, exist_ok=True)
    (ds / "us_enrollment.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _US_RECORDS) + "\n",
        encoding="utf-8",
    )
    return raw


@pytest.fixture()
def clean_dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Return clean/audit/keyvault paths under the enforced output zone."""
    output_root = tmp_path / "output" / "TestStudy"
    return (
        output_root / "trio_bundle",
        output_root / "audit",
        output_root / "keyvault",
    )


class TestSanitizerJurisdiction:
    """Tests for jurisdiction-aware offline sanitization."""

    def test_india_jurisdiction_sanitizes_aadhaar_field(
        self, india_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        result = sanitize_raw_jsonl(
            india_raw_dir, clean_jsonl, audit, vault, presidio=False, jurisdiction="IN"
        )
        assert result["jurisdiction"] == "IN"
        content = (clean_jsonl / "datasets" / "india_enrollment.jsonl").read_text(encoding="utf-8")
        # Aadhaar value must be pseudonymized
        assert "1234 5678 9012" not in content
        # PAN value must be pseudonymized (via PAN field name rule)
        assert "ABCDE1234F" not in content

    def test_us_jurisdiction_sanitizes_ssn_field(
        self, us_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        result = sanitize_raw_jsonl(
            us_raw_dir, clean_jsonl, audit, vault, presidio=False, jurisdiction="US"
        )
        assert result["jurisdiction"] == "US"
        content = (clean_jsonl / "datasets" / "us_enrollment.jsonl").read_text(encoding="utf-8")
        # SSN value must be pseudonymized
        assert "123-45-6789" not in content
        # MRN value must be pseudonymized
        assert "MRN-12345678" not in content

    def test_audit_report_contains_jurisdiction(
        self, india_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(
            india_raw_dir, clean_jsonl, audit, vault, presidio=False, jurisdiction="IN"
        )
        report = json.loads((audit / "phi_report.json").read_text(encoding="utf-8"))
        assert report["jurisdiction"] == "IN"

    def test_default_jurisdiction_is_india(
        self, india_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """When no jurisdiction is specified, default to IN."""
        clean_jsonl, audit, vault = clean_dirs
        result = sanitize_raw_jsonl(india_raw_dir, clean_jsonl, audit, vault, presidio=False)
        assert result["jurisdiction"] == "IN"

    def test_subject_id_sanitized_in_both_jurisdictions(
        self, india_raw_dir: Path, us_raw_dir: Path, tmp_path: Path
    ) -> None:
        """SUBJID is a COMMON field rule — must be sanitized regardless of jurisdiction."""
        for jur, raw_dir, fname in [
            ("IN", india_raw_dir, "india_enrollment.jsonl"),
            ("US", us_raw_dir, "us_enrollment.jsonl"),
        ]:
            output_root = tmp_path / "output" / f"TestStudy_{jur}"
            clean = output_root / "trio_bundle"
            audit = output_root / "audit"
            vault = output_root / "keyvault"
            sanitize_raw_jsonl(raw_dir, clean, audit, vault, presidio=False, jurisdiction=jur)
            content = (clean / "datasets" / fname).read_text(encoding="utf-8")
            record = json.loads(content.strip().split("\n")[0])
            # SUBJID should be tokenized (SUBJ-0001 format)
            assert record["SUBJID"].startswith("SUBJ-"), (
                f"SUBJID not tokenized in {jur}: {record['SUBJID']}"
            )
