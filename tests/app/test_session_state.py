"""
Tests for Session State Component

Tests for app/components/session_state.py
"""

import pytest
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
import tempfile
import shutil

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class SessionStateMock(dict):
    """Mock for Streamlit session_state that supports both dict and attribute access."""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(f"'SessionStateMock' object has no attribute '{key}'")

    def __setattr__(self, key, value):
        self[key] = value

    def __delattr__(self, key):
        try:
            del self[key]
        except KeyError:
            raise AttributeError(key)


class TestSessionManager:
    """Tests for SessionManager class."""

    def test_session_id_generation(self):
        """Test that session ID is generated."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        assert manager.session_id is not None
        assert len(manager.session_id) == 8

    def test_custom_session_id(self):
        """Test creating session with custom ID."""
        from app.components.session_state import SessionManager

        custom_id = "test1234"
        manager = SessionManager(session_id=custom_id)

        assert manager.session_id == custom_id

    def test_temp_directory_creation(self):
        """Test temporary directory creation."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        try:
            temp_dir = manager.init_temp_directory()

            assert temp_dir.exists()
            assert temp_dir.is_dir()
            assert manager.session_id in str(temp_dir)
        finally:
            manager.cleanup()

    def test_get_temp_path(self):
        """Test getting temporary file path."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        try:
            path = manager.get_temp_path("test_file.txt")

            assert path.name == "test_file.txt"
            assert path.parent.exists()
        finally:
            manager.cleanup()

    def test_add_artifact(self):
        """Test adding an artifact."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        artifact = manager.add_artifact(
            artifact_type="plot",
            name="Test Plot",
            metadata={"width": 800, "height": 600}
        )

        assert artifact["type"] == "plot"
        assert artifact["name"] == "Test Plot"
        assert artifact["id"] is not None
        assert artifact["metadata"]["width"] == 800
        assert len(manager.artifacts) == 1

        manager.cleanup()

    def test_add_artifact_with_path(self):
        """Test adding artifact with file path."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        try:
            # Create a temp file
            temp_path = manager.get_temp_path("test.png")
            temp_path.write_bytes(b"fake image data")

            artifact = manager.add_artifact(
                artifact_type="plot",
                name="Test Image",
                path=temp_path
            )

            assert artifact["path"] == str(temp_path)
        finally:
            manager.cleanup()

    def test_get_artifacts_all(self):
        """Test getting all artifacts."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        manager.add_artifact("plot", "Plot 1")
        manager.add_artifact("table", "Table 1")
        manager.add_artifact("plot", "Plot 2")

        all_artifacts = manager.get_artifacts()
        assert len(all_artifacts) == 3

        manager.cleanup()

    def test_get_artifacts_filtered(self):
        """Test getting artifacts by type."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        manager.add_artifact("plot", "Plot 1")
        manager.add_artifact("table", "Table 1")
        manager.add_artifact("plot", "Plot 2")

        plots = manager.get_artifacts("plot")
        assert len(plots) == 2

        tables = manager.get_artifacts("table")
        assert len(tables) == 1

        manager.cleanup()

    def test_remove_artifact(self):
        """Test removing an artifact."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        artifact = manager.add_artifact("plot", "Test Plot")
        artifact_id = artifact["id"]

        assert len(manager.artifacts) == 1

        result = manager.remove_artifact(artifact_id)

        assert result is True
        assert len(manager.artifacts) == 0

        manager.cleanup()

    def test_remove_artifact_nonexistent(self):
        """Test removing non-existent artifact."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        result = manager.remove_artifact("nonexistent")

        assert result is False

        manager.cleanup()

    def test_metadata(self):
        """Test session metadata."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        manager.set_metadata("key1", "value1")
        manager.set_metadata("key2", {"nested": "data"})

        assert manager.get_metadata("key1") == "value1"
        assert manager.get_metadata("key2")["nested"] == "data"
        assert manager.get_metadata("nonexistent") is None
        assert manager.get_metadata("nonexistent", "default") == "default"

        manager.cleanup()

    def test_to_dict(self):
        """Test serialization to dictionary."""
        from app.components.session_state import SessionManager

        manager = SessionManager()

        manager.add_artifact("plot", "Test Plot")
        manager.set_metadata("test_key", "test_value")

        data = manager.to_dict()

        assert "session_id" in data
        assert "created_at" in data
        assert "artifacts" in data
        assert "metadata" in data
        assert len(data["artifacts"]) == 1
        assert data["metadata"]["test_key"] == "test_value"

        manager.cleanup()

    def test_cleanup(self):
        """Test cleanup removes temp directory."""
        from app.components.session_state import SessionManager

        manager = SessionManager()
        temp_dir = manager.init_temp_directory()

        # Create a file in the temp directory
        test_file = temp_dir / "test.txt"
        test_file.write_text("test content")

        assert temp_dir.exists()
        assert test_file.exists()

        manager.cleanup()

        assert not temp_dir.exists()
        assert manager.temp_dir is None

    def test_cleanup_secure(self):
        """Test secure cleanup with overwrite."""
        from app.components.session_state import SessionManager

        manager = SessionManager()
        temp_dir = manager.init_temp_directory()

        # Create a file with content
        test_file = temp_dir / "sensitive.txt"
        test_file.write_text("sensitive data")

        manager.cleanup(secure=True)

        assert not temp_dir.exists()


class TestSessionHelpers:
    """Tests for session helper functions."""

    def test_add_message(self):
        """Test adding a message."""
        with patch('app.components.session_state.st') as mock_st:
            mock_st.session_state = SessionStateMock({"messages": []})

            from app.components.session_state import add_message

            message = add_message("user", "Hello!")

            assert message["role"] == "user"
            assert message["content"] == "Hello!"
            assert message["id"] is not None
            assert "timestamp" in message
            assert len(mock_st.session_state["messages"]) == 1

    def test_add_message_with_kwargs(self):
        """Test adding message with extra fields."""
        with patch('app.components.session_state.st') as mock_st:
            mock_st.session_state = SessionStateMock({"messages": []})

            from app.components.session_state import add_message

            message = add_message(
                "assistant",
                "Here's the answer",
                citations=[{"source": "doc1.pdf"}],
                confidence=0.85
            )

            assert message["citations"] == [{"source": "doc1.pdf"}]
            assert message["confidence"] == 0.85

    def test_get_messages(self):
        """Test getting all messages."""
        with patch('app.components.session_state.st') as mock_st:
            test_messages = [
                {"role": "user", "content": "Hi"},
                {"role": "assistant", "content": "Hello!"}
            ]
            mock_st.session_state = SessionStateMock({"messages": test_messages})

            from app.components.session_state import get_messages

            messages = get_messages()

            assert len(messages) == 2
            assert messages[0]["role"] == "user"

    def test_clear_messages(self):
        """Test clearing messages."""
        with patch('app.components.session_state.st') as mock_st:
            mock_st.session_state = SessionStateMock({"messages": [{"role": "user", "content": "Hi"}]})

            from app.components.session_state import clear_messages

            clear_messages()

            assert mock_st.session_state["messages"] == []


# Pytest fixtures
@pytest.fixture
def session_manager():
    """Create a SessionManager and cleanup after test."""
    from app.components.session_state import SessionManager

    manager = SessionManager()
    yield manager
    manager.cleanup()


@pytest.fixture
def temp_dir():
    """Create a temporary directory for tests."""
    temp = Path(tempfile.mkdtemp())
    yield temp
    shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
