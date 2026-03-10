"""
Authentication Component

Config-driven local authentication for RePORTaLiN.
Users are defined in ``config/users.json`` (SHA-256 hashed passwords).
Supports role-based access control aligned with ``scripts.security.rbac``.
"""

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

# Default path to the user store referenced by config.yaml → security.rbac.users_file
_USERS_FILE = Path(__file__).parent.parent.parent / "config" / "users.json"

# ── Role definitions (aligned with scripts.security.rbac.Role values) ─────

ROLES: dict[str, dict[str, Any]] = {
    "admin": {
        "name": "Admin",
        "permissions": [
            "view_all_data",
            "run_code",
            "export_data",
            "modify_config",
            "view_raw_schema",
            "upload_files",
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
            "upload_files",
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

# Legacy role alias so existing session_state values still resolve
_ROLE_ALIAS: dict[str, str] = {"data_scientist": "analyst"}


def _resolve_role(role: str) -> str:
    return _ROLE_ALIAS.get(role, role)


# ── User store I/O ────────────────────────────────────────────────────────


def _load_users_from_file(path: Path) -> dict[str, dict[str, Any]]:
    """Load the user list from *config/users.json* and index by username."""
    if not path.is_file():
        return {}
    data = json.loads(path.read_text())
    return {u["username"]: u for u in data.get("users", [])}


# ── AuthManager ───────────────────────────────────────────────────────────


class AuthManager:
    """Config-driven authentication manager.

    Users are loaded from ``config/users.json`` at instantiation.  Passwords
    must be stored as SHA-256 hex digests.  The ``role`` field must match one
    of the keys in ``ROLES`` (or an alias in ``_ROLE_ALIAS``).
    """

    ROLES = ROLES  # class-level alias for backward-compat (tests reference it)

    def __init__(self, users_file: Path | None = None):
        self._users_file = users_file or _USERS_FILE
        self.users: dict[str, dict[str, Any]] = _load_users_from_file(self._users_file)

    # ── Core auth ─────────────────────────────────────────────────────

    def authenticate(self, username: str, password: str) -> tuple[bool, str | None, str | None]:
        if not username or not password:
            return False, None, "Please enter both username and password"
        user = self.users.get(username)
        if not user:
            return False, None, "Invalid username or password"
        expected = user.get("password_hash", "")
        if hashlib.sha256(password.encode()).hexdigest() != expected:
            return False, None, "Invalid username or password"
        role = _resolve_role(user.get("role", "clinician"))
        return True, role, None

    def get_user_info(self, username: str) -> dict[str, Any] | None:
        user = self.users.get(username)
        if not user:
            return None
        safe = {k: v for k, v in user.items() if k != "password_hash"}
        return safe

    # ── Permission helpers ────────────────────────────────────────────

    def has_permission(self, role: str, permission: str) -> bool:
        role = _resolve_role(role)
        return permission in ROLES.get(role, {}).get("permissions", [])

    def get_role_permissions(self, role: str) -> list[str]:
        role = _resolve_role(role)
        return list(ROLES.get(role, {}).get("permissions", []))


# ── Global singleton ──────────────────────────────────────────────────────

_auth_manager: AuthManager | None = None


def get_auth_manager() -> AuthManager:
    global _auth_manager
    if _auth_manager is None:
        _auth_manager = AuthManager()
    return _auth_manager


# ── Session helpers ───────────────────────────────────────────────────────


def login_user(username: str, password: str) -> bool:
    auth = get_auth_manager()
    success, role, error = auth.authenticate(username, password)
    if success:
        st.session_state.authenticated = True
        st.session_state.username = username
        st.session_state.password = password  # needed for API Bearer token
        st.session_state.user_role = role
        st.session_state.login_time = datetime.now().isoformat()
        info = auth.get_user_info(username)
        if info:
            st.session_state.user_name = info.get("display_name", username)
            st.session_state.user_email = info.get("email", "")
        return True
    st.error(error or "Login failed")
    return False


def logout_user():
    for key in (
        "authenticated",
        "username",
        "password",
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
    if not st.session_state.get("authenticated", False):
        st.warning("🔒 Please log in to access this page.")
        st.stop()
        return False
    return True


def require_role(required_role: str) -> bool:
    if not require_auth():
        return False
    current = _resolve_role(st.session_state.get("user_role", ""))
    # admin has access to everything
    if current == "admin":
        return True
    if current != _resolve_role(required_role):
        st.error(f"🚫 Access denied. This page requires the '{required_role}' role.")
        st.stop()
        return False
    return True


def check_permission(permission: str) -> bool:
    if not st.session_state.get("authenticated", False):
        return False
    role = st.session_state.get("user_role")
    if not role:
        return False
    return get_auth_manager().has_permission(role, permission)


# ── Streamlit UI fragments ────────────────────────────────────────────────


def render_login_form():
    st.title("🔐 Login to RePORTaLiN")
    st.markdown("Credentials are managed in `config/users.json`.")

    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Login", use_container_width=True)
        if submitted and login_user(username, password):
            st.success("✅ Login successful!")
            st.rerun()


def render_user_info():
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
        for perm in get_auth_manager().get_role_permissions(role):
            st.markdown(f"- {perm.replace('_', ' ').title()}")


def render_logout_button():
    if st.session_state.get("authenticated", False) and st.button(
        "🚪 Logout", use_container_width=True
    ):
        logout_user()
        st.rerun()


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
    "render_logout_button",
]
