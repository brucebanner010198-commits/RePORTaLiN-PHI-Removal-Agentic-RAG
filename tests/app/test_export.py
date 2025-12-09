"""
Tests for Session Export Component

Tests for app/components/export.py
"""

import pytest
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
import tempfile
import shutil
import zipfile
import json
import io

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class TestSessionExporter:
    """Tests for SessionExporter class."""

    def test_init_with_session_id(self):
        """Test initialization with session ID."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        assert exporter.session_id == "test123"
        assert exporter.timestamp is not None

    def test_format_chat_markdown(self):
        """Test Markdown formatting of chat messages."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        messages = [
            {
                "role": "user",
                "content": "What is TB-LAM?",
                "timestamp": "2025-12-08T10:00:00"
            },
            {
                "role": "assistant",
                "content": "TB-LAM is a urine test for TB.",
                "timestamp": "2025-12-08T10:00:05",
                "citations": [{"source": "protocol.pdf"}]
            }
        ]

        markdown = exporter._format_chat_markdown(messages)

        assert "## 👤 User" in markdown
        assert "## 🤖 Assistant" in markdown
        assert "What is TB-LAM?" in markdown
        assert "TB-LAM is a urine test" in markdown
        assert "protocol.pdf" in markdown

    def test_format_chat_json(self):
        """Test JSON formatting of chat messages."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        messages = [
            {"role": "user", "content": "Hello", "id": "msg1"},
            {"role": "assistant", "content": "Hi!", "id": "msg2"}
        ]

        result = exporter._format_chat_json(messages)

        assert result["session_id"] == "test123"
        assert result["message_count"] == 2
        assert len(result["messages"]) == 2
        assert result["messages"][0]["role"] == "user"

    def test_export_to_zip_structure(self):
        """Test ZIP export contains required files."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        messages = [
            {"role": "user", "content": "Test message"}
        ]
        artifacts = []
        config = {"llm_provider": "openai"}

        zip_bytes = exporter.export_to_zip(messages, artifacts, config)

        # Read the ZIP
        zip_buffer = io.BytesIO(zip_bytes)
        with zipfile.ZipFile(zip_buffer, "r") as zf:
            names = zf.namelist()

            assert "session_info.json" in names
            assert "chat_history.json" in names
            assert "chat_history.md" in names
            assert "config.json" in names
            assert "artifacts/manifest.json" in names
            assert "README.md" in names

    def test_export_to_zip_session_info(self):
        """Test session info in ZIP is correct."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        messages = [{"role": "user", "content": "Test"}]
        artifacts = [{"id": "art1", "type": "plot", "name": "Test Plot"}]
        config = {}

        zip_bytes = exporter.export_to_zip(messages, artifacts, config)

        zip_buffer = io.BytesIO(zip_bytes)
        with zipfile.ZipFile(zip_buffer, "r") as zf:
            session_info = json.loads(zf.read("session_info.json"))

            assert session_info["session_id"] == "test123"
            assert session_info["version"] == "2.0"
            assert session_info["contents"]["messages"] == 1
            assert session_info["contents"]["artifacts"] == 1

    def test_export_to_zip_chat_history(self):
        """Test chat history JSON in ZIP."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        messages = [
            {"role": "user", "content": "Question?", "id": "q1"},
            {"role": "assistant", "content": "Answer.", "id": "a1"}
        ]

        zip_bytes = exporter.export_to_zip(messages, [], {})

        zip_buffer = io.BytesIO(zip_bytes)
        with zipfile.ZipFile(zip_buffer, "r") as zf:
            chat_json = json.loads(zf.read("chat_history.json"))

            assert chat_json["message_count"] == 2
            assert chat_json["messages"][0]["content"] == "Question?"
            assert chat_json["messages"][1]["content"] == "Answer."

    def test_export_to_zip_config(self):
        """Test config in ZIP is correct."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        config = {
            "llm_provider": "anthropic",
            "llm_model": "claude-3-opus",
            "user_data_path": "/data/study",
            "output_path": "/output"
        }

        zip_bytes = exporter.export_to_zip([], [], config)

        zip_buffer = io.BytesIO(zip_bytes)
        with zipfile.ZipFile(zip_buffer, "r") as zf:
            saved_config = json.loads(zf.read("config.json"))

            assert saved_config["llm_provider"] == "anthropic"
            assert saved_config["llm_model"] == "claude-3-opus"

    def test_export_to_zip_with_artifact_files(self):
        """Test export includes artifact files."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        # Create a temporary artifact file
        temp_dir = Path(tempfile.mkdtemp())
        try:
            artifact_file = temp_dir / "plot.png"
            artifact_file.write_bytes(b"fake png data")

            artifacts = [{
                "id": "art1",
                "type": "plot",
                "name": "Test Plot",
                "path": str(artifact_file),
                "created_at": "2025-12-08T10:00:00"
            }]

            zip_bytes = exporter.export_to_zip([], artifacts, {})

            zip_buffer = io.BytesIO(zip_bytes)
            with zipfile.ZipFile(zip_buffer, "r") as zf:
                names = zf.namelist()

                # Should contain the artifact file
                assert any("plot.png" in name for name in names)

                # Check manifest
                manifest = json.loads(zf.read("artifacts/manifest.json"))
                assert len(manifest["artifacts"]) == 1
                assert manifest["artifacts"][0]["archive_path"] == "artifacts/plot.png"
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_export_to_zip_with_uploads(self):
        """Test export includes uploads directory."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        # Create temporary uploads
        uploads_dir = Path(tempfile.mkdtemp())
        try:
            (uploads_dir / "data.csv").write_text("a,b,c\n1,2,3")
            (uploads_dir / "notes.txt").write_text("notes")

            zip_bytes = exporter.export_to_zip(
                [], [], {},
                include_uploads=True,
                uploads_path=uploads_dir
            )

            zip_buffer = io.BytesIO(zip_bytes)
            with zipfile.ZipFile(zip_buffer, "r") as zf:
                names = zf.namelist()

                assert "uploads/data.csv" in names
                assert "uploads/notes.txt" in names
        finally:
            shutil.rmtree(uploads_dir, ignore_errors=True)

    def test_export_readme_content(self):
        """Test README content in export."""
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")

        zip_bytes = exporter.export_to_zip([], [], {})

        zip_buffer = io.BytesIO(zip_bytes)
        with zipfile.ZipFile(zip_buffer, "r") as zf:
            readme = zf.read("README.md").decode()

            assert "RePORTaLiN" in readme
            assert "test123" in readme
            assert "chat_history.json" in readme


class TestExportHelpers:
    """Tests for export helper functions."""

    def test_export_current_session_no_session(self):
        """Test export returns None when no session."""
        with patch('app.components.export.st') as mock_st:
            mock_st.session_state = {}

            from app.components.export import export_current_session

            result = export_current_session()

            assert result is None

    def test_export_current_session_success(self):
        """Test successful session export."""
        with patch('app.components.export.st') as mock_st:
            mock_st.session_state = {
                "session_id": "test123",
                "messages": [{"role": "user", "content": "Hi"}],
                "artifacts": [],
                "llm_provider": "openai",
                "llm_model": "gpt-4",
                "user_data_path": None,
                "output_path": None,
                "session_manager": None
            }

            from app.components.export import export_current_session

            result = export_current_session()

            assert result is not None
            assert isinstance(result, bytes)

            # Verify it's a valid ZIP
            zip_buffer = io.BytesIO(result)
            with zipfile.ZipFile(zip_buffer, "r") as zf:
                assert "session_info.json" in zf.namelist()


# Pytest fixtures
@pytest.fixture
def temp_dir():
    """Create a temporary directory for tests."""
    temp = Path(tempfile.mkdtemp())
    yield temp
    shutil.rmtree(temp, ignore_errors=True)


@pytest.fixture
def sample_messages():
    """Sample chat messages for testing."""
    return [
        {
            "id": "msg1",
            "role": "user",
            "content": "What is the study protocol?",
            "timestamp": "2025-12-08T10:00:00"
        },
        {
            "id": "msg2",
            "role": "assistant",
            "content": "The study protocol describes...",
            "timestamp": "2025-12-08T10:00:05",
            "citations": [
                {"source": "protocol_v1.pdf", "page": 5}
            ],
            "confidence": 0.92
        }
    ]


@pytest.fixture
def sample_artifacts(temp_dir):
    """Sample artifacts for testing."""
    # Create temp files
    plot_file = temp_dir / "plot.png"
    plot_file.write_bytes(b"fake png")

    return [
        {
            "id": "art1",
            "type": "plot",
            "name": "Demographics Plot",
            "path": str(plot_file),
            "created_at": "2025-12-08T10:05:00"
        }
    ]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
