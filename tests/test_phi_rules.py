"""Tests for scripts/security/phi_rules.py — PHI rule registry."""

from __future__ import annotations

import pytest

from scripts.security.phi_rules import (
    FACILITY_GENERALIZATION,
    MARITAL_GENERALIZATION,
    is_clinical_free_text,
    is_clinical_phrase,
    looks_like_real_name,
)


class TestIsClinicalFreeText:
    @pytest.mark.parametrize(
        "text",
        [
            "PATIENT EXPIRED",
            "Patient expired on 29/09/18",
            "expired",
            "died on 2014-07-28",
        ],
    )
    def test_clinical_free_text_returns_true(self, text: str) -> None:
        assert is_clinical_free_text(text)

    @pytest.mark.parametrize(
        "text",
        [
            "John Smith",
            "SUBJID",
            "",
            "age at enrollment",
        ],
    )
    def test_non_clinical_returns_false(self, text: str) -> None:
        assert not is_clinical_free_text(text)


class TestIsClinicalPhrase:
    def test_clinical_phrases_pass(self) -> None:
        assert is_clinical_phrase("sputum culture")
        assert is_clinical_phrase("Treatment Completed")

    def test_non_clinical_fail(self) -> None:
        assert not is_clinical_phrase("John Smith")
        assert not is_clinical_phrase("")


class TestLooksLikeRealName:
    def test_real_name_detected(self) -> None:
        assert looks_like_real_name("John Smith")
        assert looks_like_real_name("Maria Garcia")

    def test_variable_name_not_detected(self) -> None:
        assert not looks_like_real_name("SUBJID")
        assert not looks_like_real_name("AGE_YRS")
        assert not looks_like_real_name("")


class TestGeneralizationMaps:
    def test_facility_generalization_exists(self) -> None:
        assert isinstance(FACILITY_GENERALIZATION, dict)
        assert len(FACILITY_GENERALIZATION) > 0

    def test_marital_generalization_exists(self) -> None:
        assert isinstance(MARITAL_GENERALIZATION, dict)
        assert len(MARITAL_GENERALIZATION) > 0

    def test_marital_keys_are_strings(self) -> None:
        for k, v in MARITAL_GENERALIZATION.items():
            assert isinstance(k, str)
            assert isinstance(v, str)
