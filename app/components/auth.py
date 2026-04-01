"""Canonical authentication component for RePORTaLiN.

This module provides config-driven local authentication for the active
Streamlit runtime. Users are loaded from ``config/users.json``, and access
is controlled through a small role-based permission model.

Password storage uses **argon2id** (via ``argon2-cffi``), the winner of the
Password Hashing Competition and the current OWASP recommendation.  A
one-time migration path transparently upgrades legacy SHA-256 hex digests
to argon2id on first successful login.

Design rules:
- Authentication state is stored in Streamlit session state.
- The plaintext password must not be persisted in session state.
- API auth should use a derived token string instead of the raw password.
- Role aliases are resolved centrally so legacy session values remain valid.
- Sessions expire after ``SESSION_TIMEOUT_MINUTES`` minutes of inactivity.
- Failed logins are rate-limited with exponential back-off.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

try:
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError

    _ph = PasswordHasher()
    _ARGON2_AVAILABLE = True
except ImportError:  # pragma: no cover — graceful fallback
    _ARGON2_AVAILABLE = False
    _ph = None  # type: ignore[assignment]

_log = logging.getLogger("reportalin.auth")

_USERS_FILE = Path(__file__).resolve().parents[2] / "config" / "users.json"
"""Default path to the local JSON user store."""

ROLES: dict[str, dict[str, Any]] = {
    "rectifier": {
        "name": "Rectifier",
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
            "access_phi_vault",
        ],
        "description": "Sole PHI vault key holder — full administrative access plus offline PHI vault access via secure CLI",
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

_ROLE_ALIAS: dict[str, str] = {"data_scientist": "analyst", "admin": "rectifier"}
"""Legacy role aliases preserved for backward compatibility.

The ``admin`` → ``rectifier`` alias ensures that any existing session state,
persisted config, or test fixture that still references the old ``admin`` role
name is transparently resolved to the canonical ``rectifier`` role.
"""


def _resolve_role(role: str) -> str:
    """Resolve a runtime role, applying legacy aliases when needed."""
    return _ROLE_ALIAS.get(role, role)


def _make_api_auth_token(username: str, password: str) -> str:
    """Return a Base64-encoded ``username:password`` token string."""
    raw = f"{username}:{password}".encode()
    return base64.b64encode(raw).decode("ascii")


# ---------------------------------------------------------------------------
# Session timeout
# ---------------------------------------------------------------------------

SESSION_TIMEOUT_MINUTES: int = 30
"""Maximum idle time (in minutes) before a session is forcibly logged out."""


# ---------------------------------------------------------------------------
# Login rate limiting
# ---------------------------------------------------------------------------

_MAX_FAILED_ATTEMPTS: int = 5
"""Lock the account for ``_LOCKOUT_SECONDS`` after this many consecutive failures."""

_LOCKOUT_SECONDS: int = 60
"""Initial lockout duration (seconds). Doubles with each successive lockout."""

# In-memory tracker: username → {"count": int, "locked_until": float}
_login_failures: dict[str, dict[str, float]] = {}


def _is_rate_limited(username: str) -> tuple[bool, int]:
    """Return ``(is_locked, remaining_seconds)`` for *username*."""
    rec = _login_failures.get(username)
    if not rec:
        return False, 0
    locked_until = rec.get("locked_until", 0.0)
    remaining = int(locked_until - time.time())
    if remaining > 0:
        return True, remaining
    return False, 0


def _record_failure(username: str) -> None:
    """Increment the failure counter and apply exponential back-off lockout."""
    rec = _login_failures.setdefault(username, {"count": 0, "locked_until": 0.0})
    rec["count"] = int(rec["count"]) + 1
    if int(rec["count"]) >= _MAX_FAILED_ATTEMPTS:
        # Exponential back-off: 60 s, 120 s, 240 s, …
        multiplier = 2 ** (int(rec["count"]) // _MAX_FAILED_ATTEMPTS - 1)
        rec["locked_until"] = time.time() + _LOCKOUT_SECONDS * multiplier
        _log.warning(
            "Account '%s' locked for %d s after %d failed attempts",
            username,
            _LOCKOUT_SECONDS * multiplier,
            int(rec["count"]),
        )


def _clear_failures(username: str) -> None:
    """Reset the failure counter on successful authentication."""
    _login_failures.pop(username, None)


# ---------------------------------------------------------------------------
# Password hashing helpers
# ---------------------------------------------------------------------------

def _is_argon2_hash(h: str) -> bool:
    """Return whether *h* looks like an argon2id hash string."""
    return h.startswith("$argon2")


def _verify_password(password: str, stored_hash: str) -> bool:
    """Verify *password* against *stored_hash* (argon2id or legacy SHA-256)."""
    if _ARGON2_AVAILABLE and _is_argon2_hash(stored_hash):
        try:
            return _ph.verify(stored_hash, password)
        except VerifyMismatchError:
            return False

    # Legacy SHA-256 path — constant-time comparison
    candidate = hashlib.sha256(password.encode("utf-8")).hexdigest()
    return hmac.compare_digest(candidate, stored_hash)


def _hash_password(password: str) -> str:
    """Return an argon2id hash of *password*, or SHA-256 if argon2 unavailable."""
    if _ARGON2_AVAILABLE:
        return _ph.hash(password)
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def _needs_rehash(stored_hash: str) -> bool:
    """Return whether *stored_hash* should be upgraded to argon2id."""
    if not _ARGON2_AVAILABLE:
        return False
    if _is_argon2_hash(stored_hash):
        return _ph.check_needs_rehash(stored_hash)
    # Legacy SHA-256 → always needs rehash
    return True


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
        """Authenticate one username/password pair against the local user store.

        Supports both argon2id and legacy SHA-256 hashes.  On a successful
        login with a legacy hash, the stored hash is transparently upgraded
        to argon2id (if the library is available) and ``config/users.json``
        is rewritten atomically.

        Rate limiting is enforced: after ``_MAX_FAILED_ATTEMPTS`` consecutive
        failures the account is locked with exponential back-off.
        """
        if not username or not password:
            return False, None, "Please enter both username and password"

        # --- Rate limiting ---
        locked, remaining = _is_rate_limited(username)
        if locked:
            return False, None, f"Account locked. Try again in {remaining} seconds."

        user = self.users.get(username)
        if not user:
            _record_failure(username)
            return False, None, "Invalid username or password"

        expected = user.get("password_hash", "")
        if not isinstance(expected, str) or not _verify_password(password, expected):
            _record_failure(username)
            return False, None, "Invalid username or password"

        _clear_failures(username)

        # --- Transparent rehash to argon2id ---
        if _needs_rehash(expected):
            new_hash = _hash_password(password)
            user["password_hash"] = new_hash
            self._persist_users()
            _log.info("Upgraded password hash for '%s' to argon2id", username)

        role = _resolve_role(str(user.get("role", "clinician")))
        return True, role, None

    def _persist_users(self) -> None:
        """Atomically rewrite ``config/users.json`` with current user data."""
        payload = {"users": list(self.users.values())}
        tmp_path = self._users_file.with_suffix(".tmp")
        try:
            tmp_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            tmp_path.replace(self._users_file)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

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
    st.session_state.last_activity = time.time()

    info = auth.get_user_info(username)
    if info:
        st.session_state.user_name = info.get("display_name", username)
        st.session_state.user_email = info.get("email", "")
    else:
        st.session_state.user_name = username
        st.session_state.user_email = ""

    st.session_state.pop("password", None)
    return True


def _check_session_timeout() -> bool:
    """Return ``True`` if the session is still valid, ``False`` if expired."""
    last = st.session_state.get("last_activity")
    if last is None:
        return True  # no activity tracked yet — let require_auth handle auth

    elapsed_minutes = (time.time() - last) / 60.0
    if elapsed_minutes > SESSION_TIMEOUT_MINUTES:
        _log.info(
            "Session expired for '%s' after %.1f min idle",
            st.session_state.get("username", "?"),
            elapsed_minutes,
        )
        logout_user()
        return False

    # Touch the activity timestamp
    st.session_state["last_activity"] = time.time()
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
        "last_activity",
    ):
        st.session_state.pop(key, None)

    st.session_state.authenticated = False
    st.session_state.user_role = None
    st.session_state.username = None


def require_auth() -> bool:
    """Stop the Streamlit run unless the current session is authenticated.

    Also enforces session timeout — idle sessions beyond
    ``SESSION_TIMEOUT_MINUTES`` are automatically logged out.
    """
    if not st.session_state.get("authenticated", False):
        st.warning("🔒 Please log in to access this page.")
        st.stop()
        return False

    if not _check_session_timeout():
        st.warning("⏰ Your session has expired due to inactivity. Please log in again.")
        st.stop()
        return False

    return True


def require_role(required_role: str) -> bool:
    """Stop the Streamlit run unless the current session has *required_role*."""
    if not require_auth():
        return False

    current = _resolve_role(st.session_state.get("user_role", ""))
    if current == "rectifier":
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
    if role in ("rectifier", "analyst"):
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
    "SESSION_TIMEOUT_MINUTES",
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
