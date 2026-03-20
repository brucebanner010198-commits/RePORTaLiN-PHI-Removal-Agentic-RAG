"""Authentication-component tests for the active RePORTaLiN app runtime.

These tests verify the current config-driven local authentication behavior in
``app.components.auth``:
- username/password authentication
- role and permission resolution
- user-info filtering
- Streamlit session-state permission helpers

Why this shape is correct:
- ``pytest`` fixtures keep temporary user fixtures isolated per test.
- ``unittest.mock.patch`` must target the namespace where the object is looked up.
- The tests should match the live auth contract, not older role naming or legacy UI behavior.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture()
def users_file(tmp_path: Path) -> Path:
    """Create a temporary users.json file for auth tests."""
    users = {
        "users": [
            {
                "user_id": "admin",
                "username": "admin",
                "display_name": "Admin User",
                "email": "admin@reportalin.local",
                "password_hash": hashlib.sha256(b"admin123").hexdigest(),
                "role": "admin",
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
    }


class TestAuthManager:
    """Tests for the AuthManager class."""

    def test_authenticate_valid_admin(self, auth_manager) -> None:
        success, role, error = auth_manager.authenticate("admin", "admin123")
        assert success is True
        assert role == "admin"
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
        success, role, error = auth_manager.authenticate("admin", "wrongpassword")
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
        user_info = auth_manager.get_user_info("admin")
        assert user_info is not None
        assert user_info["display_name"] == "Admin User"
        assert user_info["email"] == "admin@reportalin.local"
        assert user_info["role"] == "admin"
        assert "password_hash" not in user_info

    def test_get_user_info_nonexistent(self, auth_manager) -> None:
        assert auth_manager.get_user_info("nonexistent") is None

    def test_has_permission_analyst(self, auth_manager) -> None:
        assert auth_manager.has_permission("analyst", "view_all_data") is True
        assert auth_manager.has_permission("analyst", "run_code") is True
        assert auth_manager.has_permission("analyst", "export_data") is True
        assert auth_manager.has_permission("analyst", "view_raw_schema") is True

    def test_has_permission_clinician(self, auth_manager) -> None:
        assert auth_manager.has_permission("clinician", "view_summarized_data") is True
        assert auth_manager.has_permission("clinician", "chat_query") is True
        assert auth_manager.has_permission("clinician", "view_all_data") is False
        assert auth_manager.has_permission("clinician", "run_code") is False

    def test_has_permission_invalid_role(self, auth_manager) -> None:
        assert auth_manager.has_permission("invalid_role", "any_permission") is False

    def test_get_role_permissions(self, auth_manager) -> None:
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


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
