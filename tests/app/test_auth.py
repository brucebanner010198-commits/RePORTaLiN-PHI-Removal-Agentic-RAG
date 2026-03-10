"""
Tests for Authentication Component

Tests for app/components/auth.py — config-driven local auth.
"""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture
def _users_file(tmp_path: Path) -> Path:
    """Create a temporary users.json for testing."""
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
    f = tmp_path / "users.json"
    f.write_text(json.dumps(users))
    return f


@pytest.fixture
def auth_manager(_users_file: Path):
    from app.components.auth import AuthManager

    return AuthManager(users_file=_users_file)


class TestAuthManager:
    """Tests for AuthManager class."""

    def test_authenticate_valid_admin(self, auth_manager):
        success, role, error = auth_manager.authenticate("admin", "admin123")
        assert success is True
        assert role == "admin"
        assert error is None

    def test_authenticate_valid_analyst(self, auth_manager):
        success, role, error = auth_manager.authenticate("analyst", "analyst123")
        assert success is True
        assert role == "analyst"
        assert error is None

    def test_authenticate_valid_clinician(self, auth_manager):
        success, role, error = auth_manager.authenticate("clinician", "clinician123")
        assert success is True
        assert role == "clinician"
        assert error is None

    def test_authenticate_invalid_password(self, auth_manager):
        success, role, error = auth_manager.authenticate("admin", "wrongpassword")
        assert success is False
        assert role is None
        assert error is not None

    def test_authenticate_invalid_user(self, auth_manager):
        success, role, error = auth_manager.authenticate("nonexistent", "password")
        assert success is False
        assert role is None
        assert error is not None

    def test_authenticate_empty_credentials(self, auth_manager):
        success, role, error = auth_manager.authenticate("", "")
        assert success is False
        assert error is not None

    def test_get_user_info(self, auth_manager):
        user_info = auth_manager.get_user_info("admin")
        assert user_info is not None
        assert "display_name" in user_info
        assert "email" in user_info
        assert "role" in user_info
        assert "password_hash" not in user_info

    def test_get_user_info_nonexistent(self, auth_manager):
        assert auth_manager.get_user_info("nonexistent") is None

    def test_has_permission_analyst(self, auth_manager):
        assert auth_manager.has_permission("analyst", "view_all_data") is True
        assert auth_manager.has_permission("analyst", "run_code") is True
        assert auth_manager.has_permission("analyst", "export_data") is True
        assert auth_manager.has_permission("analyst", "view_raw_schema") is True

    def test_has_permission_clinician(self, auth_manager):
        assert auth_manager.has_permission("clinician", "view_summarized_data") is True
        assert auth_manager.has_permission("clinician", "chat_query") is True
        assert auth_manager.has_permission("clinician", "view_all_data") is False
        assert auth_manager.has_permission("clinician", "run_code") is False

    def test_has_permission_invalid_role(self, auth_manager):
        assert auth_manager.has_permission("invalid_role", "any_permission") is False

    def test_get_role_permissions(self, auth_manager):
        analyst_perms = auth_manager.get_role_permissions("analyst")
        assert len(analyst_perms) > 0
        assert "view_all_data" in analyst_perms

        clinician_perms = auth_manager.get_role_permissions("clinician")
        assert len(clinician_perms) > 0
        assert len(clinician_perms) < len(analyst_perms)

    def test_role_definitions(self):
        from app.components.auth import AuthManager

        for _role_name, role_config in AuthManager.ROLES.items():
            assert "name" in role_config
            assert "permissions" in role_config
            assert "description" in role_config
            assert isinstance(role_config["permissions"], list)

    def test_legacy_data_scientist_alias(self, auth_manager):
        """Legacy 'data_scientist' role maps to 'analyst'."""
        assert auth_manager.has_permission("data_scientist", "view_all_data") is True
        assert auth_manager.has_permission("data_scientist", "run_code") is True


class TestAuthHelpers:
    """Tests for auth helper functions."""

    def test_check_permission_mock_session(self):
        from app.components.auth import check_permission

        with patch("app.components.auth.st") as mock_st:
            mock_st.session_state = {"authenticated": True, "user_role": "analyst"}
            assert check_permission("view_all_data") is True

    def test_check_permission_unauthenticated(self):
        from app.components.auth import check_permission

        with patch("app.components.auth.st") as mock_st:
            mock_st.session_state = {"authenticated": False}
            assert check_permission("view_all_data") is False


@pytest.fixture
def mock_session_state():
    return {
        "authenticated": False,
        "username": None,
        "user_role": None,
        "user_name": None,
        "user_email": None,
        "login_time": None,
    }


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
