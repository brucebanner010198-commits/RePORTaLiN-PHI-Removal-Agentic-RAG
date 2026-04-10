"""Smoke tests for core RePORTaLiN modules.

These tests verify that the main modules import correctly and that their
core functions behave as expected without requiring external files or services.
"""

from __future__ import annotations

import re
from datetime import datetime

# ---------------------------------------------------------------------------
# __version__ smoke tests
# ---------------------------------------------------------------------------


def test_version_is_valid_semver() -> None:
    """__version__ must be a valid MAJOR.MINOR.PATCH string."""
    from __version__ import __version__, __version_info__

    semver_re = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
    assert semver_re.fullmatch(__version__), f"Invalid semver: {__version__!r}"
    assert isinstance(__version_info__, tuple)
    assert len(__version_info__) == 3
    assert all(isinstance(n, int) for n in __version_info__)


# ---------------------------------------------------------------------------
# clinical_dates smoke tests
# ---------------------------------------------------------------------------


def test_parse_date_iso() -> None:
    """ISO-format dates are parsed correctly."""
    from scripts.extraction.io.clinical_dates import parse_date

    result = parse_date("2014-07-28")
    assert result is not None
    assert result.dt == datetime(2014, 7, 28)
    assert result.format == "iso"
    assert not result.has_time


def test_parse_date_mdy_slash() -> None:
    """M/D/YYYY slash dates are parsed as month-first by default."""
    from scripts.extraction.io.clinical_dates import parse_date

    result = parse_date("7/28/2014")
    assert result is not None
    assert result.dt == datetime(2014, 7, 28)
    assert result.format == "mdy"


def test_parse_date_dmy_slash() -> None:
    """D/M/YYYY slash dates are parsed day-first for known DMY variables."""
    from scripts.extraction.io.clinical_dates import parse_date

    result = parse_date("28/05/2014", field_name="IC_VISDAT")
    assert result is not None
    assert result.dt == datetime(2014, 5, 28)
    assert result.format == "dmy"


def test_parse_date_invalid_returns_none() -> None:
    """Non-date strings return None."""
    from scripts.extraction.io.clinical_dates import parse_date

    assert parse_date("not-a-date") is None
    assert parse_date("") is None
    assert parse_date("   ") is None


def test_jitter_date_iso() -> None:
    """jitter_date shifts an ISO date by the expected number of days."""
    from scripts.extraction.io.clinical_dates import jitter_date

    result = jitter_date("2014-07-28", 5)
    assert result == "2014-08-02"


def test_jitter_date_slash() -> None:
    """jitter_date shifts a slash-delimited date and preserves M/D/YYYY output."""
    from scripts.extraction.io.clinical_dates import jitter_date

    result = jitter_date("7/28/2014", 1)
    assert result == "7/29/2014"


def test_jitter_date_invalid_returns_none() -> None:
    """jitter_date returns None for unparseable input."""
    from scripts.extraction.io.clinical_dates import jitter_date

    assert jitter_date("not-a-date", 5) is None


def test_value_looks_like_date() -> None:
    """value_looks_like_date correctly identifies date-like strings."""
    from scripts.extraction.io.clinical_dates import value_looks_like_date

    assert value_looks_like_date("2014-07-28")
    assert value_looks_like_date("7/28/2014")
    assert not value_looks_like_date("hello world")
    assert not value_looks_like_date("123")


def test_dmy_variables_set() -> None:
    """DMY_VARIABLES is a non-empty frozenset of known variable names."""
    from scripts.extraction.io.clinical_dates import DMY_VARIABLES

    assert isinstance(DMY_VARIABLES, frozenset)
    assert "IC_VISDAT" in DMY_VARIABLES
    assert "IT_IGRADAT" in DMY_VARIABLES


# ---------------------------------------------------------------------------
# phi_rules smoke tests
# ---------------------------------------------------------------------------


def test_phi_rules_constants() -> None:
    """Core PHI-rules constants are accessible and sane."""
    from scripts.security.phi_rules import (
        AGE_CAP_LABEL,
        AGE_CAP_THRESHOLD,
        DATE_JITTER_DAYS,
        SUPPORTED_JURISDICTIONS,
    )

    assert isinstance(DATE_JITTER_DAYS, int) and DATE_JITTER_DAYS > 0
    assert isinstance(AGE_CAP_THRESHOLD, int) and AGE_CAP_THRESHOLD > 0
    assert isinstance(AGE_CAP_LABEL, str) and AGE_CAP_LABEL
    assert "IN" in SUPPORTED_JURISDICTIONS
    assert "US" in SUPPORTED_JURISDICTIONS


def test_get_field_rules_in_jurisdiction() -> None:
    """get_field_rules returns a non-empty list for the IN jurisdiction."""
    from scripts.security.phi_rules import get_field_rules

    rules = get_field_rules("IN")
    assert isinstance(rules, list)
    assert len(rules) > 0
    # Each rule is (compiled_pattern, category_str, action_str)
    pattern, category, action = rules[0]
    assert hasattr(pattern, "search")
    assert isinstance(category, str)
    assert isinstance(action, str)


def test_get_field_rules_unsupported_jurisdiction_raises() -> None:
    """get_field_rules raises PHIRulesError for unsupported jurisdiction."""
    import pytest

    from scripts.security.phi_rules import PHIRulesError, get_field_rules

    with pytest.raises(PHIRulesError):
        get_field_rules("ZZ")


def test_get_all_patterns_returns_list() -> None:
    """get_all_patterns returns a non-empty list of compiled regex patterns."""
    from scripts.security.phi_rules import get_all_patterns

    patterns = get_all_patterns("IN")
    assert isinstance(patterns, list)
    assert len(patterns) > 0
    label, pattern = patterns[0]
    assert isinstance(label, str)
    assert hasattr(pattern, "search")


def test_get_file_exclusions_returns_patterns() -> None:
    """get_file_exclusions returns a non-empty list of patterns."""
    from scripts.security.phi_rules import get_file_exclusions

    exclusions = get_file_exclusions()
    assert isinstance(exclusions, list)
    assert len(exclusions) > 0


def test_get_drop_columns_returns_patterns() -> None:
    """get_drop_columns returns a non-empty list of patterns for IN jurisdiction."""
    from scripts.security.phi_rules import get_drop_columns

    drops = get_drop_columns("IN")
    assert isinstance(drops, list)
    assert len(drops) > 0
