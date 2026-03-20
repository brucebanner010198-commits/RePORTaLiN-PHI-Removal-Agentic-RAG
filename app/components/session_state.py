"""Canonical session-state component for RePORTaLiN.

This module manages ephemeral Streamlit session state for the active local UI.
It provides a lightweight ``SessionManager`` for temporary workspace handling,
artifact tracking, chat message storage, and session export helpers.

Design rules:
- Streamlit session state is the source of truth for UI session values.
- Temporary files are created under an OS-managed temp directory.
- Cleanup must tolerate missing files and partial failures.
- Artifact helpers should keep in-memory metadata lightweight and serializable.
"""

from __future__ import annotations

import contextlib
import shutil
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st


class SessionManager:
    """Manage ephemeral session state and temp files for one UI session."""

    def __init__(self, session_id: str | None = None):
        self.session_id = session_id or str(uuid.uuid4())[:8]
        self.created_at = datetime.now()
        self.temp_dir: Path | None = None
        self.artifacts: list[dict[str, Any]] = []
        self.metadata: dict[str, Any] = {}

    def init_temp_directory(self) -> Path:
        """Create and return the per-session temporary directory."""
        if self.temp_dir is None or not self.temp_dir.exists():
            self.temp_dir = Path(tempfile.mkdtemp(prefix=f"reportalin_{self.session_id}_"))
        return self.temp_dir

    def get_temp_path(self, filename: str) -> Path:
        """Return a path inside the per-session temporary directory."""
        return self.init_temp_directory() / filename

    def add_artifact(
        self,
        artifact_type: str,
        name: str,
        path: Path | None = None,
        content: Any | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Register an artifact created during the session."""
        artifact = {
            "id": str(uuid.uuid4())[:8],
            "type": artifact_type,
            "name": name,
            "path": str(path) if path else None,
            "created_at": datetime.now().isoformat(),
            "metadata": metadata or {},
        }

        if content is not None and path is None:
            artifact["_content"] = content

        self.artifacts.append(artifact)
        return artifact

    def get_artifacts(self, artifact_type: str | None = None) -> list[dict[str, Any]]:
        """Return all artifacts, optionally filtered by type."""
        if artifact_type is None:
            return self.artifacts
        return [artifact for artifact in self.artifacts if artifact["type"] == artifact_type]

    def remove_artifact(self, artifact_id: str) -> bool:
        """Remove an artifact by ID and delete its file if present."""
        for index, artifact in enumerate(self.artifacts):
            if artifact["id"] != artifact_id:
                continue

            artifact_path = artifact.get("path")
            if artifact_path:
                path = Path(artifact_path)
                with contextlib.suppress(Exception):
                    if path.exists() and path.is_file():
                        path.unlink()

            self.artifacts.pop(index)
            return True
        return False

    def set_metadata(self, key: str, value: Any) -> None:
        """Store one metadata value for the session."""
        self.metadata[key] = value

    def get_metadata(self, key: str, default: Any = None) -> Any:
        """Return one metadata value from the session."""
        return self.metadata.get(key, default)

    def to_dict(self) -> dict[str, Any]:
        """Return a serializable snapshot of the session manager."""
        return {
            "session_id": self.session_id,
            "created_at": self.created_at.isoformat(),
            "artifacts": [
                {key: value for key, value in artifact.items() if not key.startswith("_")}
                for artifact in self.artifacts
            ],
            "metadata": self.metadata,
        }

    def cleanup(self, secure: bool = False) -> None:
        """Delete the session temp directory and reset the manager pointer."""
        if self.temp_dir and self.temp_dir.exists():
            if secure:
                for file_path in self.temp_dir.rglob("*"):
                    if not file_path.is_file():
                        continue
                    try:
                        size = file_path.stat().st_size
                        with open(file_path, "wb") as handle:
                            handle.write(b"\x00" * size)
                        file_path.unlink()
                    except Exception:
                        pass

            with contextlib.suppress(Exception):
                shutil.rmtree(self.temp_dir)

        self.temp_dir = None


# Global session manager instance retained for backward compatibility.
_session_manager: SessionManager | None = None


def init_session_state() -> None:
    """Initialize Streamlit session state with repository defaults."""
    defaults = {
        "session_id": None,
        "session_manager": None,
        "authenticated": False,
        "user_role": None,
        "username": None,
        "user_name": None,
        "user_email": None,
        "login_time": None,
        "api_auth_token": None,
        "api_base_url": "http://localhost:8000",
        "study_id": None,
        "setup_complete": False,
        "llm_configured": False,
        "llm_provider": None,
        "llm_model": None,
        "llm_adapter": None,
        "global_index_path": None,
        "session_index_path": None,
        "user_data_path": None,
        "output_path": None,
        "messages": [],
        "current_query": "",
        "artifacts": [],
        "exports": [],
        "chat_history": [],
        "retriever": None,
        "current_page": "login",
        "sidebar_expanded": True,
        "active_study": None,
        "active_study_path": None,
    }

    for key, default_value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = default_value

    if st.session_state.session_manager is None:
        st.session_state.session_manager = SessionManager()
        st.session_state.session_id = st.session_state.session_manager.session_id


def get_session_manager() -> SessionManager:
    """Return the current session manager, initializing state if needed."""
    if st.session_state.get("session_manager") is None:
        init_session_state()
    return st.session_state.session_manager


def add_message(role: str, content: str, **kwargs) -> dict[str, Any]:
    """Append one chat message to session state and return it."""
    message = {
        "id": str(uuid.uuid4())[:8],
        "role": role,
        "content": content,
        "timestamp": datetime.now().isoformat(),
        **kwargs,
    }

    if "messages" not in st.session_state:
        st.session_state.messages = []

    st.session_state.messages.append(message)
    return message


def get_messages() -> list[dict[str, Any]]:
    """Return all chat messages from session state."""
    return st.session_state.get("messages", [])


def clear_messages() -> None:
    """Clear all chat messages from session state."""
    st.session_state.messages = []


def add_artifact(
    artifact_type: str,
    name: str,
    path: Path | None = None,
    content: Any | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Add an artifact to the current session and mirror it into session state."""
    manager = get_session_manager()
    artifact = manager.add_artifact(artifact_type, name, path, content, metadata)

    if "artifacts" not in st.session_state:
        st.session_state.artifacts = []
    st.session_state.artifacts.append(artifact)
    return artifact


def get_artifacts(artifact_type: str | None = None) -> list[dict[str, Any]]:
    """Return session artifacts, optionally filtered by type."""
    manager = get_session_manager()
    return manager.get_artifacts(artifact_type)


def get_temp_path(filename: str) -> Path:
    """Return a path inside the current session temp directory."""
    manager = get_session_manager()
    return manager.get_temp_path(filename)


def export_session_state() -> dict[str, Any]:
    """Return a serializable export of the current UI session state."""
    manager = get_session_manager()
    return {
        "session": manager.to_dict(),
        "messages": get_messages(),
        "config": {
            "llm_provider": st.session_state.get("llm_provider"),
            "llm_model": st.session_state.get("llm_model"),
            "user_data_path": st.session_state.get("user_data_path"),
            "output_path": st.session_state.get("output_path"),
        },
        "user": {
            "username": st.session_state.get("username"),
            "role": st.session_state.get("user_role"),
        },
        "exported_at": datetime.now().isoformat(),
    }


def cleanup_session(secure: bool = False) -> None:
    """Clean up the current session manager and reset key session-state values."""
    manager = get_session_manager()
    manager.cleanup(secure=secure)

    st.session_state.session_manager = None
    st.session_state.session_id = None
    st.session_state.messages = []
    st.session_state.artifacts = []


def render_session_info() -> None:
    """Render compact session information in the sidebar."""
    if st.session_state.get("session_id"):
        st.markdown("---")
        st.markdown("### 📋 Session")
        st.caption(f"ID: `{st.session_state.session_id}`")

        artifacts = get_artifacts()
        if artifacts:
            st.caption(f"Artifacts: {len(artifacts)}")

        messages = get_messages()
        if messages:
            st.caption(f"Messages: {len(messages)}")


__all__ = [
    "SessionManager",
    "init_session_state",
    "get_session_manager",
    "add_message",
    "get_messages",
    "clear_messages",
    "add_artifact",
    "get_artifacts",
    "get_temp_path",
    "export_session_state",
    "cleanup_session",
    "render_session_info",
]
