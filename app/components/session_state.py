"""
Session State Manager

Ephemeral session management for RePORTaLiN.
Handles session initialization, artifact tracking, and cleanup.
"""

import streamlit as st
from pathlib import Path
import sys
import uuid
import tempfile
import shutil
from datetime import datetime
from typing import Optional, Dict, Any, List
import json

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class SessionManager:
    """
    Manages ephemeral session state for RePORTaLiN.

    Features:
    - Unique session IDs
    - Temporary directory management
    - Artifact tracking
    - Session persistence/export
    - Automatic cleanup
    """

    def __init__(self, session_id: Optional[str] = None):
        """
        Initialize session manager.

        Args:
            session_id: Optional existing session ID to restore
        """
        self.session_id = session_id or str(uuid.uuid4())[:8]
        self.created_at = datetime.now()
        self.temp_dir: Optional[Path] = None
        self.artifacts: List[Dict[str, Any]] = []
        self.metadata: Dict[str, Any] = {}

    def init_temp_directory(self) -> Path:
        """Create and return temporary directory for session."""
        if self.temp_dir is None or not self.temp_dir.exists():
            self.temp_dir = Path(tempfile.mkdtemp(prefix=f"reportalin_{self.session_id}_"))
        return self.temp_dir

    def get_temp_path(self, filename: str) -> Path:
        """Get path for a temporary file in session directory."""
        return self.init_temp_directory() / filename

    def add_artifact(
        self,
        artifact_type: str,
        name: str,
        path: Optional[Path] = None,
        content: Optional[Any] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Add an artifact to the session.

        Args:
            artifact_type: Type of artifact (plot, table, code, file)
            name: Display name for the artifact
            path: Optional file path
            content: Optional in-memory content
            metadata: Optional additional metadata

        Returns:
            Artifact record
        """
        artifact = {
            "id": str(uuid.uuid4())[:8],
            "type": artifact_type,
            "name": name,
            "path": str(path) if path else None,
            "created_at": datetime.now().isoformat(),
            "metadata": metadata or {}
        }

        # Store content if provided and no path
        if content is not None and path is None:
            artifact["_content"] = content

        self.artifacts.append(artifact)
        return artifact

    def get_artifacts(self, artifact_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Get artifacts, optionally filtered by type.

        Args:
            artifact_type: Optional type to filter by

        Returns:
            List of matching artifacts
        """
        if artifact_type is None:
            return self.artifacts
        return [a for a in self.artifacts if a["type"] == artifact_type]

    def remove_artifact(self, artifact_id: str) -> bool:
        """
        Remove an artifact by ID.

        Args:
            artifact_id: Artifact ID to remove

        Returns:
            True if removed, False if not found
        """
        for i, artifact in enumerate(self.artifacts):
            if artifact["id"] == artifact_id:
                # Remove file if exists
                if artifact.get("path"):
                    path = Path(artifact["path"])
                    if path.exists():
                        path.unlink()
                self.artifacts.pop(i)
                return True
        return False

    def set_metadata(self, key: str, value: Any):
        """Set session metadata."""
        self.metadata[key] = value

    def get_metadata(self, key: str, default: Any = None) -> Any:
        """Get session metadata."""
        return self.metadata.get(key, default)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize session state to dictionary."""
        return {
            "session_id": self.session_id,
            "created_at": self.created_at.isoformat(),
            "artifacts": [
                {k: v for k, v in a.items() if not k.startswith("_")}
                for a in self.artifacts
            ],
            "metadata": self.metadata
        }

    def cleanup(self, secure: bool = False):
        """
        Clean up session temporary files.

        Args:
            secure: If True, use secure deletion (shred)
        """
        if self.temp_dir and self.temp_dir.exists():
            if secure:
                # Secure deletion - overwrite before removing
                for file in self.temp_dir.rglob("*"):
                    if file.is_file():
                        try:
                            # Overwrite with random data
                            size = file.stat().st_size
                            with open(file, "wb") as f:
                                f.write(b"\x00" * size)
                            file.unlink()
                        except Exception:
                            pass

            try:
                shutil.rmtree(self.temp_dir)
            except Exception:
                pass

            self.temp_dir = None


# Global session manager instance
_session_manager: Optional[SessionManager] = None


def init_session_state():
    """
    Initialize Streamlit session state with defaults.

    Call this at the start of your app.
    """
    defaults = {
        # Session management
        "session_id": None,
        "session_manager": None,

        # Authentication
        "authenticated": False,
        "user_role": None,
        "username": None,
        "user_name": None,
        "user_email": None,
        "login_time": None,

        # Configuration
        "setup_complete": False,
        "llm_provider": None,
        "llm_model": None,
        "llm_adapter": None,

        # Paths
        "global_index_path": None,
        "session_index_path": None,
        "user_data_path": None,
        "output_path": None,

        # Chat state
        "messages": [],
        "current_query": "",

        # Artifacts
        "artifacts": [],
        "exports": [],

        # RAG components
        "rag_graph": None,
        "retriever": None,

        # UI state
        "current_page": "login",
        "sidebar_expanded": True,
    }

    for key, default_value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = default_value

    # Initialize session manager if not exists
    if st.session_state.session_manager is None:
        st.session_state.session_manager = SessionManager()
        st.session_state.session_id = st.session_state.session_manager.session_id


def get_session_manager() -> SessionManager:
    """Get the current session manager."""
    if st.session_state.get("session_manager") is None:
        init_session_state()
    return st.session_state.session_manager


def add_message(role: str, content: str, **kwargs) -> Dict[str, Any]:
    """
    Add a message to chat history.

    Args:
        role: Message role (user, assistant, system)
        content: Message content
        **kwargs: Additional message fields (citations, confidence, etc.)

    Returns:
        Message record
    """
    message = {
        "id": str(uuid.uuid4())[:8],
        "role": role,
        "content": content,
        "timestamp": datetime.now().isoformat(),
        **kwargs
    }

    if "messages" not in st.session_state:
        st.session_state.messages = []

    st.session_state.messages.append(message)
    return message


def get_messages() -> List[Dict[str, Any]]:
    """Get all chat messages."""
    return st.session_state.get("messages", [])


def clear_messages():
    """Clear all chat messages."""
    st.session_state.messages = []


def add_artifact(
    artifact_type: str,
    name: str,
    path: Optional[Path] = None,
    content: Optional[Any] = None,
    metadata: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Add an artifact to the session.

    Args:
        artifact_type: Type of artifact
        name: Display name
        path: Optional file path
        content: Optional in-memory content
        metadata: Optional metadata

    Returns:
        Artifact record
    """
    manager = get_session_manager()
    artifact = manager.add_artifact(artifact_type, name, path, content, metadata)

    # Also add to session state list for easy access
    if "artifacts" not in st.session_state:
        st.session_state.artifacts = []
    st.session_state.artifacts.append(artifact)

    return artifact


def get_artifacts(artifact_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """Get session artifacts."""
    manager = get_session_manager()
    return manager.get_artifacts(artifact_type)


def get_temp_path(filename: str) -> Path:
    """Get path for temporary file."""
    manager = get_session_manager()
    return manager.get_temp_path(filename)


def export_session_state() -> Dict[str, Any]:
    """
    Export current session state for persistence.

    Returns:
        Serializable session state dictionary
    """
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
        "exported_at": datetime.now().isoformat()
    }


def cleanup_session(secure: bool = False):
    """
    Clean up current session.

    Args:
        secure: If True, use secure deletion
    """
    manager = get_session_manager()
    manager.cleanup(secure=secure)

    # Reset session state
    st.session_state.session_manager = None
    st.session_state.session_id = None
    st.session_state.messages = []
    st.session_state.artifacts = []


def render_session_info():
    """Render session information in sidebar."""

    if st.session_state.get("session_id"):
        st.markdown("---")
        st.markdown("### 📋 Session")
        st.caption(f"ID: `{st.session_state.session_id}`")

        # Artifact count
        artifacts = get_artifacts()
        if artifacts:
            st.caption(f"Artifacts: {len(artifacts)}")

        # Message count
        messages = get_messages()
        if messages:
            st.caption(f"Messages: {len(messages)}")


# Export public interface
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
    "render_session_info"
]
