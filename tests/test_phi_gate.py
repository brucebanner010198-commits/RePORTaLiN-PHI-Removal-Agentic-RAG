"""Tests for scripts/security/phi_gate.py — query-time PHI blocking."""

from __future__ import annotations

import pytest

from scripts.security.phi_gate import PHIGateResult, phi_gate_check


class TestPHIGateCheck:
    def test_clean_text_not_blocked(self) -> None:
        result = phi_gate_check("What is the average age of participants?")
        assert isinstance(result, PHIGateResult)
        assert not result.blocked

    def test_ssn_pattern_blocked(self) -> None:
        result = phi_gate_check("Patient SSN is 123-45-6789")
        assert result.blocked
        assert len(result.findings) > 0

    def test_email_pattern_blocked(self) -> None:
        result = phi_gate_check("Contact john@hospital.org for results")
        assert result.blocked

    def test_phone_pattern_blocked(self) -> None:
        result = phi_gate_check("Call 555-123-4567 for the patient")
        assert result.blocked

    def test_sequence_of_texts(self) -> None:
        result = phi_gate_check(["clean text", "also clean"])
        assert not result.blocked

    def test_sequence_with_phi_blocked(self) -> None:
        result = phi_gate_check(["clean text", "SSN: 123-45-6789"])
        assert result.blocked

    def test_jurisdiction_returned(self) -> None:
        result = phi_gate_check("hello", jurisdiction="IN")
        assert result.jurisdiction == "IN"

    def test_empty_string_not_blocked(self) -> None:
        result = phi_gate_check("")
        assert not result.blocked

    def test_threshold_affects_sensitivity(self) -> None:
        # Higher threshold = less sensitive
        text = "Patient Date: 2014-07-28"
        result_strict = phi_gate_check(text, threshold=0.3)
        result_lenient = phi_gate_check(text, threshold=0.99)
        # Strict should catch more (or same) as lenient
        assert len(result_strict.findings) >= len(result_lenient.findings)

    def test_findings_are_strings(self) -> None:
        result = phi_gate_check("SSN: 123-45-6789")
        for finding in result.findings:
            assert isinstance(finding, str)

    def test_result_is_frozen(self) -> None:
        result = phi_gate_check("test")
        with pytest.raises(AttributeError):
            result.blocked = True  # type: ignore[misc]
