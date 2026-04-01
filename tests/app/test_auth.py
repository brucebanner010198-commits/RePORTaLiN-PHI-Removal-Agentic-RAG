"""Authentication-component tests for the active RePORTaLiN app runtime.

These tests verify the current config-driven local authentication behavior in
``app.components.auth``:
- username/password authentication (argon2id primary, SHA-256 legacy fallback)
- transparent SHA-256 → argon2id rehash on first successful login
- role and permission resolution (including ``rectifier`` and legacy aliases)
- user-info filtering
- session timeout enforcement
- login rate limiting / exponential back-off
- Streamlit session-state permission helpers

Why this shape is correct:
- ``pytest`` fixtures keep temporary user fixtures isolated per test.
- ``unittest.mock.patch`` must target the namespace where the object is looked up.
- The tests should match the live auth contract, not older role naming or legacy UI behavior.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture()
def users_file(tmp_path: Path) -> Path:
    """Create a temporary users.json file for auth tests.

    Uses SHA-256 hashes so we can also verify the transparent rehash path.
    """
    users = {
        "users": [
            {
                "user_id": "rectifier",
                "username": "rectifier",
                "display_name": "Rectifier",
                "email": "rectifier@reportalin.local",
                "password_hash": hashlib.sha256(b"rectifier123").hexdigest(),
                "role": "rectifier",
            },
            {
                "user_id": "analyst",
                "username": "analyst",
                "display_name": "Data Analyst",
                "email": "analyst@reportalin.local",
                "password_hash": hashlib.sha256(b"analyst123").hexdigest(),
                "role": "analyst",
            },
            {
                "user_id": "clinician",
                "username": "clinician",
                "display_name": "Clinical User",
                "email": "clinician@reportalin.local",
                "password_hash": hashlib.sha256(b"clinician123").hexdigest(),
                "role": "clinician",
            },
        ]
    }
    path = tmp_path / "users.json"
    path.write_text(json.dumps(users), encoding="utf-8")
    return path


@pytest.fixture()
def auth_manager(users_file: Path):
    """Return an AuthManager bound to the temporary users file."""
    from app.components.auth import AuthManager

    return AuthManager(users_file=users_file)


@pytest.fixture(autouse=True)
def _clear_rate_limit_state():
    """Reset the in-memory rate-limit tracker between tests."""
    import app.components.auth as auth_mod

    auth_mod._login_failures.clear()
    yield
    auth_mod._login_failures.clear()


@pytest.fixture()
def mock_session_state() -> dict[str, object]:
    """Return a baseline Streamlit session-state payload."""
    return {
        "authenticated": False,
        "username": None,
        "user_role": None,
        "user_name": None,
        "user_email": None,
        "login_time": None,
        "last_activity": None,
    }


class TestAuthManager:
    """Tests for the AuthManager class."""

    def test_authenticate_valid_rectifier(self, auth_manager) -> None:
        success, role, error = auth_manager.authenticate("rectifier", "rectifier123")
        assert success is True
        assert role == "rectifier"
        assert error is None

    def test_authenticate_valid_analyst(self, auth_manager) -> None:
        success, role, error = auth_manager.authenticate("analyst", "analyst123")
        assert success is True
        assert role == "analyst"
        assert error is None

    def test_authenticate_valid_clinician(self, auth_manager) -> None:
        success, role, error = auth_manager.authenticate("clinician", "clinician123")
        assert success is True
        assert role == "clinician"
        assert error is None

    def test_authenticate_invalid_password(self, auth_manager) -> None:
        success, role, error = auth_manager.authenticate("rectifier", "wrongpassword")
        assert success is False
        assert role is None
        assert error is not None

    def test_authenticate_invalid_user(self, auth_manager) -> None:
        success, role, error = auth_manager.authenticate("nonexistent", "password")
        assert success is False
        assert role is None
        assert error is not None

    def test_authenticate_empty_credentials(self, auth_manager) -> None:
        success, role, error = auth_manager.authenticate("", "")
        assert success is False
        assert role is None
        assert error is not None

    def test_get_user_info(self, auth_manager) -> None:
        user_info = auth_manager.get_user_info("rectifier")
        assert user_info is not None
        assert user_info["display_name"] == "Rectifier"
        assert user_info["email"] == "rectifier@reportalin.local"
        assert user_info["role"] == "rectifier"
        assert "password_hash" not in user_info

    def test_get_user_info_nonexistent(self, auth_manager) -> None:
        assert auth_manager.get_user_info("nonexistent") is None

    def test_has_permission_rectifier(self, auth_manager) -> None:
        assert auth_manager.has_permission("rectifier", "view_all_data") is True
        assert auth_manager.has_permission("rectifier", "access_phi_vault") is True
        assert auth_manager.has_permission("rectifier", "manage_users") is True

    def test_has_permission_analyst(self, auth_manager) -> None:
        assert auth_manager.has_permission("analyst", "view_all_data") is True
        assert auth_manager.has_permission("analyst", "run_code") is True
        assert auth_manager.has_permission("analyst", "export_data") is True
        assert auth_manager.has_permission("analyst", "view_raw_schema") is True
        assert auth_manager.has_permission("analyst", "access_phi_vault") is False

    def test_has_permission_clinician(self, auth_manager) -> None:
        assert auth_manager.has_permission("clinician", "view_summarized_data") is True
        assert auth_manager.has_permission("clinician", "chat_query") is True
        assert auth_manager.has_permission("clinician", "view_all_data") is False
        assert auth_manager.has_permission("clinician", "run_code") is False

    def test_has_permission_invalid_role(self, auth_manager) -> None:
        assert auth_manager.has_permission("invalid_role", "any_permission") is False

    def test_get_role_permissions(self, auth_manager) -> None:
        rectifier_perms = auth_manager.get_role_permissions("rectifier")
        assert "access_phi_vault" in rectifier_perms

        analyst_permissions = auth_manager.get_role_permissions("analyst")
        assert len(analyst_permissions) > 0
        assert "view_all_data" in analyst_permissions

        clinician_permissions = auth_manager.get_role_permissions("clinician")
        assert len(clinician_permissions) > 0
        assert len(clinician_permissions) < len(analyst_permissions)

    def test_role_definitions(self) -> None:
        from app.components.auth import AuthManager

        for _role_name, role_config in AuthManager.ROLES.items():
            assert "name" in role_config
            assert "permissions" in role_config
            assert "description" in role_config
            assert isinstance(role_config["permissions"], list)

    def test_legacy_data_scientist_alias(self, auth_manager) -> None:
        """Legacy `data_scientist` role maps to `analyst`."""
        assert auth_manager.has_permission("data_scientist", "view_all_data") is True
        assert auth_manager.has_permission("data_scientist", "run_code") is True

    def test_legacy_admin_alias(self, auth_manager) -> None:
        """Legacy `admin` role maps to `rectifier`."""
        assert auth_manager.has_permission("admin", "access_phi_vault") is True
        assert auth_manager.has_permission("admin", "manage_users") is True


class TestPasswordRehash:
    """Verify transparent SHA-256 → argon2id password upgrade."""

    def test_sha256_rehash_on_login(self, auth_manager, users_file) -> None:
        """After a successful login with a SHA-256 hash, the stored hash
        should be upgraded to argon2id (if available)."""
        import app.components.auth as auth_mod

        if not auth_mod._ARGON2_AVAILABLE:
            pytest.skip("argon2-cffi not installed")

        # Verify initial hash is SHA-256 (64 hex chars)
        raw_before = json.loads(users_file.read_text())
        rec = next(u for u in raw_before["users"] if u["username"] == "analyst")
        assert not rec["password_hash"].startswith("$argon2")

        # Authenticate — triggers rehash
        auth_manager.authenticate("analyst", "analyst123")

        # Reload and check
        raw_after = json.loads(users_file.read_text())
        rec_after = next(u for u in raw_after["users"] if u["username"] == "analyst")
        assert rec_after["password_hash"].startswith("$argon2")

        # Can still log in with the new hash
        auth2 = auth_mod.AuthManager(users_file=users_file)
        success, role, err = auth2.authenticate("analyst", "analyst123")
        assert success is True
        assert role == "analyst"


class TestRateLimiting:
    """Verify login rate limiting with exponential back-off."""

    def test_lockout_after_max_failures(self, auth_manager) -> None:
        import app.components.auth as auth_mod

        for _ in range(auth_mod._MAX_FAILED_ATTEMPTS):
            auth_manager.authenticate("rectifier", "wrong")

        # Next attempt should be rate-limited
        success, role, error = auth_manager.authenticate("rectifier", "rectifier123")
        assert success is False
        assert "locked" in (error or "").lower()

    def test_lockout_clears_after_timeout(self, auth_manager) -> None:
        import app.components.auth as auth_mod

        for _ in range(auth_mod._MAX_FAILED_ATTEMPTS):
            auth_manager.authenticate("rectifier", "wrong")

        # Simulate time passing beyond the lockout window
        rec = auth_mod._login_failures["rectifier"]
        rec["locked_until"] = time.time() - 1  # expired

        success, role, error = auth_manager.authenticate("rectifier", "rectifier123")
        assert success is True
        assert role == "rectifier"

    def test_successful_login_resets_failures(self, auth_manager) -> None:
        import app.components.auth as auth_mod

        # Accumulate some failures (but below threshold)
        auth_manager.authenticate("analyst", "wrong")
        auth_manager.authenticate("analyst", "wrong")
        assert "analyst" in auth_mod._login_failures

        # Successful login resets the counter
        auth_manager.authenticate("analyst", "analyst123")
        assert "analyst" not in auth_mod._login_failures


class TestSessionTimeout:
    """Verify session expiration logic."""

    def test_check_session_timeout_valid(self) -> None:
        from app.components.auth import _check_session_timeout

        with patch("app.components.auth.st") as mock_st:
            mock_st.session_state = {"last_activity": time.time()}
            assert _check_session_timeout() is True

    def test_check_session_timeout_expired(self) -> None:
        from app.components.auth import SESSION_TIMEOUT_MINUTES, _check_session_timeout

        with patch("app.components.auth.st") as mock_st, \
             patch("app.components.auth.logout_user") as mock_logout:
            mock_st.session_state = {
                "last_activity": time.time() - (SESSION_TIMEOUT_MINUTES + 1) * 60,
            }
            result = _check_session_timeout()
            assert result is False
            mock_logout.assert_called_once()


class TestAuthHelpers:
    """Tests for auth helper functions."""

    def test_check_permission_mock_session(self) -> None:
        from app.components.auth import check_permission

        with patch("app.components.auth.st") as mock_st:
            mock_st.session_state = {"authenticated": True, "user_role": "analyst"}
            assert check_permission("view_all_data") is True

    def test_check_permission_unauthenticated(self) -> None:
        from app.components.auth import check_permission

        with patch("app.components.auth.st") as mock_st:
            mock_st.session_state = {"authenticated": False}
            assert check_permission("view_all_data") is False

    def test_check_permission_rectifier_phi_vault(self) -> None:
        from app.components.auth import check_permission

        with patch("app.components.auth.st") as mock_st:
            mock_st.session_state = {"authenticated": True, "user_role": "rectifier"}
            assert check_permission("access_phi_vault") is True

    def test_check_permission_analyst_no_phi_vault(self) -> None:
        from app.components.auth import check_permission

        with patch("app.components.auth.st") as mock_st:
            mock_st.session_state = {"authenticated": True, "user_role": "analyst"}
            assert check_permission("access_phi_vault") is False


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
