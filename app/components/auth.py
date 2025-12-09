"""
Authentication Component

Role-based authentication for RePORTaLiN using streamlit-authenticator.
Supports Data Scientist and Clinician roles with different access levels.
"""

import streamlit as st
from pathlib import Path
import sys
import hashlib
import yaml
from typing import Optional, Dict, Any, Tuple
from datetime import datetime

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


# Default user configuration (in production, use secure storage)
DEFAULT_USERS = {
    "users": {
        "admin": {
            "email": "admin@reportalin.local",
            "name": "Admin User",
            "password": "admin123",  # In production: use hashed passwords
            "role": "data_scientist"
        },
        "data_scientist": {
            "email": "ds@reportalin.local",
            "name": "Data Scientist",
            "password": "ds123",
            "role": "data_scientist"
        },
        "clinician": {
            "email": "clinician@reportalin.local",
            "name": "Clinical User",
            "password": "clinician123",
            "role": "clinician"
        }
    }
}


class AuthManager:
    """
    Authentication manager for RePORTaLiN.

    Supports:
    - Username/password authentication
    - Role-based access control (data_scientist, clinician)
    - Session management
    - Logout functionality
    """

    ROLES = {
        "data_scientist": {
            "name": "Data Scientist",
            "permissions": [
                "view_all_data",
                "run_code",
                "export_data",
                "modify_config",
                "view_raw_schema",
                "upload_files",
                "access_analyst_tools"
            ],
            "description": "Full access to all features including code execution and raw data"
        },
        "clinician": {
            "name": "Clinician",
            "permissions": [
                "view_summarized_data",
                "export_reports",
                "chat_query"
            ],
            "description": "View access to summarized data and reports only"
        }
    }

    def __init__(self, config_path: Optional[Path] = None):
        """
        Initialize authentication manager.

        Args:
            config_path: Optional path to YAML config with user credentials
        """
        self.config_path = config_path
        self.users = self._load_users()

    def _load_users(self) -> Dict[str, Any]:
        """Load user configuration."""
        if self.config_path and self.config_path.exists():
            with open(self.config_path) as f:
                config = yaml.safe_load(f)
                return config.get("users", {})
        return DEFAULT_USERS["users"]

    def _hash_password(self, password: str) -> str:
        """Hash a password for storage."""
        return hashlib.sha256(password.encode()).hexdigest()

    def _verify_password(self, username: str, password: str) -> bool:
        """Verify a password against stored hash."""
        if username not in self.users:
            return False

        stored_password = self.users[username].get("password", "")

        # Check if password is already hashed
        if len(stored_password) == 64:  # SHA-256 hash length
            return self._hash_password(password) == stored_password

        # Plain text comparison (demo mode only)
        return password == stored_password

    def authenticate(self, username: str, password: str) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Authenticate a user.

        Args:
            username: Username to authenticate
            password: Password to verify

        Returns:
            Tuple of (success, role, error_message)
        """
        if not username or not password:
            return False, None, "Please enter both username and password"

        if username not in self.users:
            return False, None, "Invalid username or password"

        if not self._verify_password(username, password):
            return False, None, "Invalid username or password"

        user = self.users[username]
        role = user.get("role", "clinician")

        return True, role, None

    def get_user_info(self, username: str) -> Optional[Dict[str, Any]]:
        """Get user information."""
        if username not in self.users:
            return None

        user = self.users[username].copy()
        user.pop("password", None)  # Don't expose password
        return user

    def has_permission(self, role: str, permission: str) -> bool:
        """Check if a role has a specific permission."""
        if role not in self.ROLES:
            return False
        return permission in self.ROLES[role]["permissions"]

    def get_role_permissions(self, role: str) -> list:
        """Get all permissions for a role."""
        if role not in self.ROLES:
            return []
        return self.ROLES[role]["permissions"]


# Global auth manager instance
_auth_manager: Optional[AuthManager] = None


def get_auth_manager() -> AuthManager:
    """Get or create the global auth manager."""
    global _auth_manager
    if _auth_manager is None:
        # Check for config file
        config_path = PROJECT_ROOT / "config" / "auth.yaml"
        _auth_manager = AuthManager(config_path if config_path.exists() else None)
    return _auth_manager


def login_user(username: str, password: str) -> bool:
    """
    Log in a user and update session state.

    Args:
        username: Username to log in
        password: Password to verify

    Returns:
        True if login successful, False otherwise
    """
    auth = get_auth_manager()
    success, role, error = auth.authenticate(username, password)

    if success:
        st.session_state.authenticated = True
        st.session_state.username = username
        st.session_state.user_role = role
        st.session_state.login_time = datetime.now().isoformat()

        user_info = auth.get_user_info(username)
        if user_info:
            st.session_state.user_name = user_info.get("name", username)
            st.session_state.user_email = user_info.get("email", "")

        return True
    else:
        st.error(error or "Login failed")
        return False


def logout_user():
    """Log out the current user and clear session state."""
    # Clear authentication state
    keys_to_clear = [
        "authenticated", "username", "user_role", "user_name",
        "user_email", "login_time"
    ]

    for key in keys_to_clear:
        if key in st.session_state:
            del st.session_state[key]

    # Reset to defaults
    st.session_state.authenticated = False
    st.session_state.user_role = None
    st.session_state.username = None


def require_auth():
    """
    Decorator/guard to require authentication.

    Use at the top of pages that require login:
        if not require_auth():
            return
    """
    if not st.session_state.get("authenticated", False):
        st.warning("🔒 Please log in to access this page.")
        st.stop()
        return False
    return True


def require_role(required_role: str):
    """
    Guard to require a specific role.

    Args:
        required_role: Role required (data_scientist or clinician)

    Use at the top of role-restricted pages:
        if not require_role("data_scientist"):
            return
    """
    if not require_auth():
        return False

    current_role = st.session_state.get("user_role")

    # Data scientist has access to everything
    if current_role == "data_scientist":
        return True

    if current_role != required_role:
        st.error(f"🚫 Access denied. This page requires the '{required_role}' role.")
        st.stop()
        return False

    return True


def check_permission(permission: str) -> bool:
    """
    Check if current user has a specific permission.

    Args:
        permission: Permission to check

    Returns:
        True if user has permission, False otherwise
    """
    if not st.session_state.get("authenticated", False):
        return False

    role = st.session_state.get("user_role")
    if not role:
        return False

    auth = get_auth_manager()
    return auth.has_permission(role, permission)


def render_login_form():
    """Render the login form."""

    st.title("🔐 Login to RePORTaLiN")

    st.markdown("""
    Welcome to RePORTaLiN v2.0. Please log in to continue.
    """)

    # Login form
    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")

        submitted = st.form_submit_button("Login", use_container_width=True)

        if submitted:
            if login_user(username, password):
                st.success("✅ Login successful!")
                st.rerun()

    # Demo credentials info
    with st.expander("ℹ️ Demo Credentials"):
        st.markdown("""
        **Data Scientist** (Full Access):
        - Username: `data_scientist`
        - Password: `ds123`

        **Clinician** (Limited Access):
        - Username: `clinician`
        - Password: `clinician123`

        **Admin** (Full Access):
        - Username: `admin`
        - Password: `admin123`
        """)


def render_user_info():
    """Render current user information in sidebar."""

    if not st.session_state.get("authenticated", False):
        return

    st.markdown("---")
    st.markdown("### 👤 User Info")

    name = st.session_state.get("user_name", st.session_state.get("username", "Unknown"))
    role = st.session_state.get("user_role", "unknown")

    st.markdown(f"**{name}**")

    # Role badge
    role_display = AuthManager.ROLES.get(role, {}).get("name", role)
    if role == "data_scientist":
        st.success(f"🔬 {role_display}")
    else:
        st.info(f"🩺 {role_display}")

    # Permissions summary
    with st.expander("View Permissions"):
        auth = get_auth_manager()
        permissions = auth.get_role_permissions(role)
        for perm in permissions:
            st.markdown(f"- {perm.replace('_', ' ').title()}")


def render_logout_button():
    """Render logout button."""

    if st.session_state.get("authenticated", False):
        if st.button("🚪 Logout", use_container_width=True):
            logout_user()
            st.rerun()


# Export public interface
__all__ = [
    "AuthManager",
    "get_auth_manager",
    "login_user",
    "logout_user",
    "require_auth",
    "require_role",
    "check_permission",
    "render_login_form",
    "render_user_info",
    "render_logout_button"
]
