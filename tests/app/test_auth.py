"""
Tests for Authentication Component

Tests for app/components/auth.py
"""

import pytest
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class TestAuthManager:
    """Tests for AuthManager class."""

    def test_authenticate_valid_user(self):
        """Test authentication with valid credentials."""
        from app.components.auth import AuthManager

        auth = AuthManager()
        success, role, error = auth.authenticate("admin", "admin123")

        assert success is True
        assert role == "data_scientist"
        assert error is None

    def test_authenticate_invalid_password(self):
        """Test authentication with wrong password."""
        from app.components.auth import AuthManager

        auth = AuthManager()
        success, role, error = auth.authenticate("admin", "wrongpassword")

        assert success is False
        assert role is None
        assert error is not None

    def test_authenticate_invalid_user(self):
        """Test authentication with non-existent user."""
        from app.components.auth import AuthManager

        auth = AuthManager()
        success, role, error = auth.authenticate("nonexistent", "password")

        assert success is False
        assert role is None
        assert error is not None

    def test_authenticate_empty_credentials(self):
        """Test authentication with empty credentials."""
        from app.components.auth import AuthManager

        auth = AuthManager()
        success, role, error = auth.authenticate("", "")

        assert success is False
        assert error is not None

    def test_get_user_info(self):
        """Test getting user information."""
        from app.components.auth import AuthManager

        auth = AuthManager()
        user_info = auth.get_user_info("admin")

        assert user_info is not None
        assert "name" in user_info
        assert "email" in user_info
        assert "role" in user_info
        assert "password" not in user_info  # Should not expose password

    def test_get_user_info_nonexistent(self):
        """Test getting info for non-existent user."""
        from app.components.auth import AuthManager

        auth = AuthManager()
        user_info = auth.get_user_info("nonexistent")

        assert user_info is None

    def test_has_permission_data_scientist(self):
        """Test data scientist permissions."""
        from app.components.auth import AuthManager

        auth = AuthManager()

        assert auth.has_permission("data_scientist", "view_all_data") is True
        assert auth.has_permission("data_scientist", "run_code") is True
        assert auth.has_permission("data_scientist", "export_data") is True
        assert auth.has_permission("data_scientist", "view_raw_schema") is True

    def test_has_permission_clinician(self):
        """Test clinician permissions."""
        from app.components.auth import AuthManager

        auth = AuthManager()

        assert auth.has_permission("clinician", "view_summarized_data") is True
        assert auth.has_permission("clinician", "chat_query") is True
        assert auth.has_permission("clinician", "view_all_data") is False
        assert auth.has_permission("clinician", "run_code") is False

    def test_has_permission_invalid_role(self):
        """Test permissions for invalid role."""
        from app.components.auth import AuthManager

        auth = AuthManager()

        assert auth.has_permission("invalid_role", "any_permission") is False

    def test_get_role_permissions(self):
        """Test getting all permissions for a role."""
        from app.components.auth import AuthManager

        auth = AuthManager()

        ds_perms = auth.get_role_permissions("data_scientist")
        assert len(ds_perms) > 0
        assert "view_all_data" in ds_perms

        clinician_perms = auth.get_role_permissions("clinician")
        assert len(clinician_perms) > 0
        assert len(clinician_perms) < len(ds_perms)  # Clinician has fewer permissions

    def test_role_definitions(self):
        """Test that role definitions are complete."""
        from app.components.auth import AuthManager

        for role_name, role_config in AuthManager.ROLES.items():
            assert "name" in role_config
            assert "permissions" in role_config
            assert "description" in role_config
            assert isinstance(role_config["permissions"], list)


class TestAuthHelpers:
    """Tests for auth helper functions."""

    def test_check_permission_mock_session(self):
        """Test check_permission with mocked session state."""
        from app.components.auth import check_permission

        # Mock streamlit session state
        with patch('app.components.auth.st') as mock_st:
            mock_st.session_state = {
                "authenticated": True,
                "user_role": "data_scientist"
            }

            # This should work with mocked session
            result = check_permission("view_all_data")
            assert result is True

    def test_check_permission_unauthenticated(self):
        """Test check_permission when not authenticated."""
        from app.components.auth import check_permission

        with patch('app.components.auth.st') as mock_st:
            mock_st.session_state = {
                "authenticated": False
            }

            result = check_permission("view_all_data")
            assert result is False


# Pytest fixtures
@pytest.fixture
def auth_manager():
    """Create a fresh AuthManager instance."""
    from app.components.auth import AuthManager
    return AuthManager()


@pytest.fixture
def mock_session_state():
    """Create a mock session state."""
    return {
        "authenticated": False,
        "username": None,
        "user_role": None,
        "user_name": None,
        "user_email": None,
        "login_time": None
    }


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
