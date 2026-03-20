"""Canonical authentication component for RePORTaLiN.

This module provides config-driven local authentication for the active
Streamlit runtime. Users are loaded from ``config/users.json`` with SHA-256
hex digests, and access is controlled through a small role-based permission
model.

Design rules:
- Authentication state is stored in Streamlit session state.
- The plaintext password must not be persisted in session state.
- API auth should use a derived token string instead of the raw password.
- Role aliases are resolved centrally so legacy session values remain valid.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

_USERS_FILE = Path(__file__).resolve().parents[2] / "config" / "users.json"
"""Default path to the local JSON user store."""

ROLES: dict[str, dict[str, Any]] = {
    "admin": {
        "name": "Admin",
        "permissions": [
            "view_all_data",
            "run_code",
            "export_data",
            "modify_config",
            "view_raw_schema",
            "run_pipeline",
            "access_analyst_tools",
            "manage_users",
            "view_audit_logs",
        ],
        "description": "Full administrative access",
    },
    "analyst": {
        "name": "Data Analyst",
        "permissions": [
            "view_all_data",
            "run_code",
            "export_data",
            "modify_config",
            "view_raw_schema",
            "run_pipeline",
            "access_analyst_tools",
        ],
        "description": "Full access to analysis features including code execution and raw data",
    },
    "clinician": {
        "name": "Clinician",
        "permissions": ["view_summarized_data", "export_reports", "chat_query"],
        "description": "View access to summarized data and reports only",
    },
}
"""Canonical role registry for the Streamlit runtime."""

_ROLE_ALIAS: dict[str, str] = {"data_scientist": "analyst"}
"""Legacy role aliases preserved for backward compatibility."""


def _resolve_role(role: str) -> str:
    """Resolve a runtime role, applying legacy aliases when needed."""
    return _ROLE_ALIAS.get(role, role)


def _make_api_auth_token(username: str, password: str) -> str:
    """Return a Base64-encoded ``username:password`` token string."""
    raw = f"{username}:{password}".encode()
    return base64.b64encode(raw).decode("ascii")


def _load_users_from_file(path: Path) -> dict[str, dict[str, Any]]:
    """Load ``config/users.json`` and index users by username.

    Invalid or missing user records are ignored instead of crashing the app.
    """
    if not path.is_file():
        return {}

    payload = json.loads(path.read_text(encoding="utf-8"))
    users: dict[str, dict[str, Any]] = {}
    for user in payload.get("users", []):
        username = user.get("username")
        if not isinstance(username, str) or not username.strip():
            continue
        users[username] = user
    return users


class AuthManager:
    """Config-driven authentication manager."""

    ROLES = ROLES

    def __init__(self, users_file: Path | None = None) -> None:
        self._users_file = users_file or _USERS_FILE
        self.users: dict[str, dict[str, Any]] = _load_users_from_file(self._users_file)

    def authenticate(self, username: str, password: str) -> tuple[bool, str | None, str | None]:
        """Authenticate one username/password pair against the local user store."""
        if not username or not password:
            return False, None, "Please enter both username and password"

        user = self.users.get(username)
        if not user:
            return False, None, "Invalid username or password"

        expected = user.get("password_hash", "")
        candidate = hashlib.sha256(password.encode("utf-8")).hexdigest()
        if not isinstance(expected, str) or not hmac.compare_digest(candidate, expected):
            return False, None, "Invalid username or password"

        role = _resolve_role(str(user.get("role", "clinician")))
        return True, role, None

    def get_user_info(self, username: str) -> dict[str, Any] | None:
        """Return non-sensitive user metadata for one user."""
        user = self.users.get(username)
        if not user:
            return None
        return {key: value for key, value in user.items() if key != "password_hash"}

    def has_permission(self, role: str, permission: str) -> bool:
        """Return whether *role* grants *permission*."""
        resolved_role = _resolve_role(role)
        return permission in ROLES.get(resolved_role, {}).get("permissions", [])

    def get_role_permissions(self, role: str) -> list[str]:
        """Return the granted permissions for *role*."""
        resolved_role = _resolve_role(role)
        return list(ROLES.get(resolved_role, {}).get("permissions", []))


_auth_manager: AuthManager | None = None


def get_auth_manager() -> AuthManager:
    """Return the singleton authentication manager."""
    global _auth_manager
    if _auth_manager is None:
        _auth_manager = AuthManager()
    return _auth_manager


def login_user(username: str, password: str) -> bool:
    """Authenticate the user and populate session-state auth metadata."""
    auth = get_auth_manager()
    success, role, error = auth.authenticate(username, password)
    if not success:
        st.error(error or "Login failed")
        return False

    st.session_state.authenticated = True
    st.session_state.username = username
    st.session_state.api_auth_token = _make_api_auth_token(username, password)
    st.session_state.user_role = role
    st.session_state.login_time = datetime.now().isoformat()

    info = auth.get_user_info(username)
    if info:
        st.session_state.user_name = info.get("display_name", username)
        st.session_state.user_email = info.get("email", "")
    else:
        st.session_state.user_name = username
        st.session_state.user_email = ""

    st.session_state.pop("password", None)
    return True


def logout_user() -> None:
    """Clear authentication-related values from session state."""
    for key in (
        "authenticated",
        "username",
        "password",
        "api_auth_token",
        "user_role",
        "user_name",
        "user_email",
        "login_time",
    ):
        st.session_state.pop(key, None)

    st.session_state.authenticated = False
    st.session_state.user_role = None
    st.session_state.username = None


def require_auth() -> bool:
    """Stop the Streamlit run unless the current session is authenticated."""
    if not st.session_state.get("authenticated", False):
        st.warning("🔒 Please log in to access this page.")
        st.stop()
        return False
    return True


def require_role(required_role: str) -> bool:
    """Stop the Streamlit run unless the current session has *required_role*."""
    if not require_auth():
        return False

    current = _resolve_role(st.session_state.get("user_role", ""))
    if current == "admin":
        return True

    target = _resolve_role(required_role)
    if current != target:
        st.error(f"🚫 Access denied. This page requires the '{required_role}' role.")
        st.stop()
        return False
    return True


def check_permission(permission: str) -> bool:
    """Return whether the current session has *permission*."""
    if not st.session_state.get("authenticated", False):
        return False

    role = st.session_state.get("user_role")
    if not role:
        return False
    return get_auth_manager().has_permission(role, permission)


def get_api_auth_header() -> dict[str, str]:
    """Return the current session's API Authorization header.

    The header uses the app's current Base64-encoded credential token format.
    Returns an empty dict when no authenticated token is present.
    """
    token = st.session_state.get("api_auth_token")
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


def render_login_form() -> None:
    """Render the login form fragment."""
    st.title("🔐 Login to RePORTaLiN")
    st.markdown("Credentials are managed in `config/users.json`.")

    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Login", use_container_width=True)
        if submitted and login_user(username, password):
            st.success("✅ Login successful!")
            st.rerun()


def render_user_info() -> None:
    """Render the authenticated-user info fragment."""
    if not st.session_state.get("authenticated", False):
        return

    st.markdown("---")
    st.markdown("### 👤 User Info")
    name = st.session_state.get("user_name", st.session_state.get("username", "Unknown"))
    role = _resolve_role(st.session_state.get("user_role", "unknown"))

    st.markdown(f"**{name}**")
    role_display = ROLES.get(role, {}).get("name", role)
    if role in ("admin", "analyst"):
        st.success(f"🔬 {role_display}")
    else:
        st.info(f"🩺 {role_display}")

    with st.expander("View Permissions"):
        for permission in get_auth_manager().get_role_permissions(role):
            st.markdown(f"- {permission.replace('_', ' ').title()}")


def render_logout_button() -> None:
    """Render the logout button fragment."""
    if st.session_state.get("authenticated", False) and st.button(
        "🚪 Logout",
        use_container_width=True,
    ):
        logout_user()
        st.rerun()


__all__ = [
    "AuthManager",
    "ROLES",
    "check_permission",
    "get_api_auth_header",
    "get_auth_manager",
    "login_user",
    "logout_user",
    "render_login_form",
    "render_logout_button",
    "render_user_info",
    "require_auth",
    "require_role",
]
