"""Session-state tests for the active RePORTaLiN app runtime.

These tests verify the current session and artifact state behavior implemented in
``app.components.session_state``:
- session ID and temp-directory lifecycle
- artifact creation, filtering, and removal
- metadata storage and serialization
- Streamlit-backed message helpers

Why this shape is correct:
- ``pytest`` fixtures isolate temp directories and cleanup behavior.
- ``unittest.mock.patch`` must target the namespace where Streamlit is looked up.
- The tests should match the live session-state contract, not older UI/session wording.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest


class SessionStateMock(dict):
    """Mock Streamlit session_state supporting dict and attribute access."""

    def __getattr__(self, key: str):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(f"'SessionStateMock' object has no attribute '{key}'") from exc

    def __setattr__(self, key: str, value) -> None:
        self[key] = value

    def __delattr__(self, key: str) -> None:
        try:
            del self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc


@pytest.fixture()
def session_manager():
    """Create a SessionManager and always clean it up after the test."""
    from app.components.session_state import SessionManager

    manager = SessionManager()
    yield manager
    manager.cleanup()


@pytest.fixture()
def temp_dir() -> Path:
    """Create a temporary directory for file-based tests."""
    temp = Path(tempfile.mkdtemp())
    yield temp
    shutil.rmtree(temp, ignore_errors=True)


class TestSessionManager:
    """Tests for the SessionManager class."""

    def test_session_id_generation(self) -> None:
        from app.components.session_state import SessionManager

        manager = SessionManager()
        try:
            assert manager.session_id is not None
            assert len(manager.session_id) == 8
        finally:
            manager.cleanup()

    def test_custom_session_id(self) -> None:
        from app.components.session_state import SessionManager

        custom_id = "test1234"
        manager = SessionManager(session_id=custom_id)
        try:
            assert manager.session_id == custom_id
        finally:
            manager.cleanup()

    def test_temp_directory_creation(self) -> None:
        from app.components.session_state import SessionManager

        manager = SessionManager()
        try:
            temp_path = manager.init_temp_directory()
            assert temp_path.exists()
            assert temp_path.is_dir()
            assert manager.session_id in str(temp_path)
        finally:
            manager.cleanup()

    def test_get_temp_path(self) -> None:
        from app.components.session_state import SessionManager

        manager = SessionManager()
        try:
            path = manager.get_temp_path("test_file.txt")
            assert path.name == "test_file.txt"
            assert path.parent.exists()
        finally:
            manager.cleanup()

    def test_add_artifact(self, session_manager) -> None:
        artifact = session_manager.add_artifact(
            artifact_type="plot",
            name="Test Plot",
            metadata={"width": 800, "height": 600},
        )

        assert artifact["type"] == "plot"
        assert artifact["name"] == "Test Plot"
        assert artifact["id"] is not None
        assert artifact["metadata"]["width"] == 800
        assert len(session_manager.artifacts) == 1

    def test_add_artifact_with_path(self, session_manager) -> None:
        temp_path = session_manager.get_temp_path("test.png")
        temp_path.write_bytes(b"fake image data")

        artifact = session_manager.add_artifact(
            artifact_type="plot",
            name="Test Image",
            path=temp_path,
        )

        assert artifact["path"] == str(temp_path)

    def test_get_artifacts_all(self, session_manager) -> None:
        session_manager.add_artifact("plot", "Plot 1")
        session_manager.add_artifact("table", "Table 1")
        session_manager.add_artifact("plot", "Plot 2")

        all_artifacts = session_manager.get_artifacts()
        assert len(all_artifacts) == 3

    def test_get_artifacts_filtered(self, session_manager) -> None:
        session_manager.add_artifact("plot", "Plot 1")
        session_manager.add_artifact("table", "Table 1")
        session_manager.add_artifact("plot", "Plot 2")

        plots = session_manager.get_artifacts("plot")
        assert len(plots) == 2

        tables = session_manager.get_artifacts("table")
        assert len(tables) == 1

    def test_remove_artifact(self, session_manager) -> None:
        artifact = session_manager.add_artifact("plot", "Test Plot")
        artifact_id = artifact["id"]

        assert len(session_manager.artifacts) == 1
        result = session_manager.remove_artifact(artifact_id)

        assert result is True
        assert len(session_manager.artifacts) == 0

    def test_remove_artifact_nonexistent(self, session_manager) -> None:
        result = session_manager.remove_artifact("nonexistent")
        assert result is False

    def test_metadata(self, session_manager) -> None:
        session_manager.set_metadata("key1", "value1")
        session_manager.set_metadata("key2", {"nested": "data"})

        assert session_manager.get_metadata("key1") == "value1"
        assert session_manager.get_metadata("key2")["nested"] == "data"
        assert session_manager.get_metadata("nonexistent") is None
        assert session_manager.get_metadata("nonexistent", "default") == "default"

    def test_to_dict(self, session_manager) -> None:
        session_manager.add_artifact("plot", "Test Plot")
        session_manager.set_metadata("test_key", "test_value")

        data = session_manager.to_dict()

        assert "session_id" in data
        assert "created_at" in data
        assert "artifacts" in data
        assert "metadata" in data
        assert len(data["artifacts"]) == 1
        assert data["metadata"]["test_key"] == "test_value"

    def test_cleanup(self) -> None:
        from app.components.session_state import SessionManager

        manager = SessionManager()
        temp_path = manager.init_temp_directory()
        test_file = temp_path / "test.txt"
        test_file.write_text("test content", encoding="utf-8")

        assert temp_path.exists()
        assert test_file.exists()

        manager.cleanup()

        assert not temp_path.exists()
        assert manager.temp_dir is None

    def test_cleanup_secure(self) -> None:
        from app.components.session_state import SessionManager

        manager = SessionManager()
        temp_path = manager.init_temp_directory()
        test_file = temp_path / "sensitive.txt"
        test_file.write_text("sensitive data", encoding="utf-8")

        manager.cleanup(secure=True)
        assert not temp_path.exists()


class TestSessionHelpers:
    """Tests for Streamlit-backed session helper functions."""

    def test_add_message(self) -> None:
        with patch("app.components.session_state.st") as mock_st:
            mock_st.session_state = SessionStateMock({"messages": []})

            from app.components.session_state import add_message

            message = add_message("user", "Hello!")

            assert message["role"] == "user"
            assert message["content"] == "Hello!"
            assert message["id"] is not None
            assert "timestamp" in message
            assert len(mock_st.session_state["messages"]) == 1

    def test_add_message_with_kwargs(self) -> None:
        with patch("app.components.session_state.st") as mock_st:
            mock_st.session_state = SessionStateMock({"messages": []})

            from app.components.session_state import add_message

            message = add_message(
                "assistant",
                "Here's the answer",
                citations=[{"source": "doc1.pdf"}],
                confidence=0.85,
            )

            assert message["citations"] == [{"source": "doc1.pdf"}]
            assert message["confidence"] == 0.85

    def test_get_messages(self) -> None:
        with patch("app.components.session_state.st") as mock_st:
            test_messages = [
                {"role": "user", "content": "Hi"},
                {"role": "assistant", "content": "Hello!"},
            ]
            mock_st.session_state = SessionStateMock({"messages": test_messages})

            from app.components.session_state import get_messages

            messages = get_messages()
            assert len(messages) == 2
            assert messages[0]["role"] == "user"

    def test_clear_messages(self) -> None:
        with patch("app.components.session_state.st") as mock_st:
            mock_st.session_state = SessionStateMock(
                {"messages": [{"role": "user", "content": "Hi"}]}
            )

            from app.components.session_state import clear_messages

            clear_messages()
            assert mock_st.session_state["messages"] == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
