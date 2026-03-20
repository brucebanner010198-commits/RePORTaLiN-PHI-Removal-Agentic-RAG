"""Session-export tests for the active RePORTaLiN app runtime.

These tests verify the current export behavior implemented in
``app.components.export``:
- chat markdown and JSON formatting
- ZIP bundle structure and manifest contents
- config/session metadata export
- artifact file inclusion
- current-session export from Streamlit session state

Why this shape is correct:
- ``pytest`` fixtures isolate temporary files and sample payloads.
- ``unittest.mock.patch`` must target the namespace where Streamlit is looked up.
- The tests should match the live export contract, not older session-packaging wording.
"""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture()
def temp_dir() -> Path:
    """Create a temporary directory for test artifacts."""
    temp = Path(tempfile.mkdtemp())
    yield temp
    shutil.rmtree(temp, ignore_errors=True)


@pytest.fixture()
def sample_messages() -> list[dict[str, object]]:
    """Return sample chat messages for export tests."""
    return [
        {
            "id": "msg1",
            "role": "user",
            "content": "What is the study protocol?",
            "timestamp": "2025-12-08T10:00:00",
        },
        {
            "id": "msg2",
            "role": "assistant",
            "content": "The study protocol describes...",
            "timestamp": "2025-12-08T10:00:05",
            "citations": [{"source": "protocol_v1.pdf", "page": 5}],
            "confidence": 0.92,
        },
    ]


@pytest.fixture()
def sample_artifacts(temp_dir: Path) -> list[dict[str, str]]:
    """Return sample artifact metadata backed by a temporary file."""
    plot_file = temp_dir / "plot.png"
    plot_file.write_bytes(b"fake png")
    return [
        {
            "id": "art1",
            "type": "plot",
            "name": "Demographics Plot",
            "path": str(plot_file),
            "created_at": "2025-12-08T10:05:00",
        }
    ]


class TestSessionExporter:
    """Tests for the SessionExporter class."""

    def test_init_with_session_id(self) -> None:
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")
        assert exporter.session_id == "test123"
        assert exporter.timestamp is not None

    def test_format_chat_markdown(self) -> None:
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")
        messages = [
            {"role": "user", "content": "What is TB-LAM?", "timestamp": "2025-12-08T10:00:00"},
            {
                "role": "assistant",
                "content": "TB-LAM is a urine test for TB.",
                "timestamp": "2025-12-08T10:00:05",
                "citations": [{"source": "protocol.pdf"}],
            },
        ]

        markdown = exporter._format_chat_markdown(messages)
        assert "## 👤 User" in markdown
        assert "## 🤖 Assistant" in markdown
        assert "What is TB-LAM?" in markdown
        assert "TB-LAM is a urine test for TB." in markdown
        assert "protocol.pdf" in markdown

    def test_format_chat_json(self) -> None:
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")
        messages = [
            {"role": "user", "content": "Hello", "id": "msg1"},
            {"role": "assistant", "content": "Hi!", "id": "msg2"},
        ]

        result = exporter._format_chat_json(messages)
        assert result["session_id"] == "test123"
        assert result["message_count"] == 2
        assert len(result["messages"]) == 2
        assert result["messages"][0]["role"] == "user"

    def test_export_to_zip_structure(self) -> None:
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")
        zip_bytes = exporter.export_to_zip(
            messages=[{"role": "user", "content": "Test message"}],
            artifacts=[],
            config={"llm_provider": "openai"},
        )

        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            assert "session_info.json" in names
            assert "chat_history.json" in names
            assert "chat_history.md" in names
            assert "config.json" in names
            assert "artifacts/manifest.json" in names
            assert "README.md" in names

    def test_export_to_zip_session_info(self) -> None:
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")
        zip_bytes = exporter.export_to_zip(
            messages=[{"role": "user", "content": "Test"}],
            artifacts=[{"id": "art1", "type": "plot", "name": "Test Plot"}],
            config={},
        )

        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            session_info = json.loads(zf.read("session_info.json"))
            assert session_info["session_id"] == "test123"
            assert session_info["version"] == "2.0"
            assert session_info["contents"]["messages"] == 1
            assert session_info["contents"]["artifacts"] == 1

    def test_export_to_zip_chat_history(self) -> None:
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")
        zip_bytes = exporter.export_to_zip(
            messages=[
                {"role": "user", "content": "Question?", "id": "q1"},
                {"role": "assistant", "content": "Answer.", "id": "a1"},
            ],
            artifacts=[],
            config={},
        )

        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            chat_json = json.loads(zf.read("chat_history.json"))
            assert chat_json["message_count"] == 2
            assert chat_json["messages"][0]["content"] == "Question?"
            assert chat_json["messages"][1]["content"] == "Answer."

    def test_export_to_zip_config(self) -> None:
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")
        config = {
            "llm_provider": "anthropic",
            "llm_model": "claude-3-opus",
            "output_path": "/output",
        }

        zip_bytes = exporter.export_to_zip(messages=[], artifacts=[], config=config)
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            saved_config = json.loads(zf.read("config.json"))
            assert saved_config["llm_provider"] == "anthropic"
            assert saved_config["llm_model"] == "claude-3-opus"

    def test_export_to_zip_with_artifact_files(self, temp_dir: Path) -> None:
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")
        artifact_file = temp_dir / "plot.png"
        artifact_file.write_bytes(b"fake png data")
        artifacts = [
            {
                "id": "art1",
                "type": "plot",
                "name": "Test Plot",
                "path": str(artifact_file),
                "created_at": "2025-12-08T10:00:00",
            }
        ]

        zip_bytes = exporter.export_to_zip(messages=[], artifacts=artifacts, config={})
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            assert any("plot.png" in name for name in names)
            manifest = json.loads(zf.read("artifacts/manifest.json"))
            assert len(manifest["artifacts"]) == 1
            assert manifest["artifacts"][0]["archive_path"] == "artifacts/plot.png"

    def test_export_readme_content(self) -> None:
        from app.components.export import SessionExporter

        exporter = SessionExporter("test123")
        zip_bytes = exporter.export_to_zip(messages=[], artifacts=[], config={})

        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            readme = zf.read("README.md").decode("utf-8")
            assert "RePORTaLiN" in readme
            assert "test123" in readme
            assert "chat_history.json" in readme


class TestExportHelpers:
    """Tests for export helper functions."""

    def test_export_current_session_no_session(self) -> None:
        with patch("app.components.export.st") as mock_st:
            mock_st.session_state = {}
            from app.components.export import export_current_session

            result = export_current_session()
            assert result is None

    def test_export_current_session_success(self) -> None:
        with patch("app.components.export.st") as mock_st:
            mock_st.session_state = {
                "session_id": "test123",
                "messages": [{"role": "user", "content": "Hi"}],
                "artifacts": [],
                "llm_provider": "openai",
                "llm_model": "gpt-4",
                "output_path": None,
            }
            from app.components.export import export_current_session

            result = export_current_session()
            assert result is not None
            assert isinstance(result, bytes)

            with zipfile.ZipFile(io.BytesIO(result), "r") as zf:
                assert "session_info.json" in zf.namelist()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
