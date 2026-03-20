"""Canonical session-export component for RePORTaLiN.

This module packages the current Streamlit session into an in-memory ZIP bundle
containing chat history, lightweight session metadata, configuration, and any
existing generated artifact files.

Design rules:
- Export generation is local and in-memory.
- Missing artifact files are skipped instead of crashing the export.
- Export helpers read only from Streamlit session state and do not mutate it.
- UI helpers stay thin and delegate bundle construction to ``SessionExporter``.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

EXPORT_VERSION = "2.0"
"""Current export bundle format version."""


class SessionExporter:
    """Export one Streamlit session as a ZIP bundle."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.timestamp = datetime.now()

    def _format_chat_markdown(self, messages: list[dict[str, Any]]) -> str:
        """Return a Markdown export of the chat transcript."""
        lines = [
            "# RePORTaLiN Chat Export",
            "",
            f"**Session ID:** {self.session_id}",
            f"**Exported:** {self.timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
            f"**Total Messages:** {len(messages)}",
            "",
            "---",
            "",
        ]

        for message in messages:
            role = message.get("role", "unknown")
            content = str(message.get("content", ""))
            timestamp = message.get("timestamp", "")

            if role == "user":
                lines.append("## 👤 User")
            elif role == "assistant":
                lines.append("## 🤖 Assistant")
            else:
                lines.append(f"## {str(role).title()}")

            if timestamp:
                lines.append(f"*{timestamp}*")

            lines.append("")
            lines.append(content)
            lines.append("")

            citations = message.get("citations", [])
            if citations:
                lines.append("**Sources:**")
                for citation in citations:
                    source = citation.get("source", "Unknown")
                    lines.append(f"- {source}")
                lines.append("")

            lines.append("---")
            lines.append("")

        return "\n".join(lines)

    def _format_chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        """Return a JSON-serializable export of the chat transcript."""
        normalized_messages = []
        for message in messages:
            normalized_messages.append(
                {
                    "id": message.get("id"),
                    "role": message.get("role"),
                    "content": message.get("content"),
                    "timestamp": message.get("timestamp"),
                    "citations": message.get("citations", []),
                    "confidence": message.get("confidence"),
                    "metadata": {
                        key: value
                        for key, value in message.items()
                        if key
                        not in {"id", "role", "content", "timestamp", "citations", "confidence"}
                    },
                }
            )

        return {
            "session_id": self.session_id,
            "exported_at": self.timestamp.isoformat(),
            "message_count": len(messages),
            "messages": normalized_messages,
        }

    def export_to_zip(
        self,
        messages: list[dict[str, Any]],
        artifacts: list[dict[str, Any]],
        config: dict[str, Any],
    ) -> bytes:
        """Build and return the ZIP export as bytes."""
        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
            session_info = {
                "session_id": self.session_id,
                "exported_at": self.timestamp.isoformat(),
                "version": EXPORT_VERSION,
                "contents": {
                    "messages": len(messages),
                    "artifacts": len(artifacts),
                },
            }
            archive.writestr("session_info.json", json.dumps(session_info, indent=2))
            archive.writestr(
                "chat_history.json", json.dumps(self._format_chat_json(messages), indent=2)
            )
            archive.writestr("chat_history.md", self._format_chat_markdown(messages))

            config_export = {
                "session_id": self.session_id,
                "exported_at": self.timestamp.isoformat(),
                "llm_provider": config.get("llm_provider"),
                "llm_model": config.get("llm_model"),
                "output_path": config.get("output_path"),
            }
            archive.writestr("config.json", json.dumps(config_export, indent=2))

            manifest_records: list[dict[str, Any]] = []
            for artifact in artifacts:
                record = {
                    "id": artifact.get("id"),
                    "type": artifact.get("type"),
                    "name": artifact.get("name"),
                    "created_at": artifact.get("created_at"),
                }

                artifact_path = artifact.get("path")
                if artifact_path:
                    file_path = Path(str(artifact_path))
                    if file_path.is_file():
                        archive_name = f"artifacts/{file_path.name}"
                        archive.write(file_path, archive_name)
                        record["archive_path"] = archive_name

                manifest_records.append(record)

            archive.writestr(
                "artifacts/manifest.json",
                json.dumps({"artifacts": manifest_records}, indent=2),
            )

            readme = f"""# RePORTaLiN Session Export

## Session Information
- **Session ID:** {self.session_id}
- **Exported:** {self.timestamp.strftime("%Y-%m-%d %H:%M:%S")}
- **Messages:** {len(messages)}
- **Artifacts:** {len(artifacts)}

## Contents

- `session_info.json` - Session metadata
- `chat_history.json` - Chat messages in JSON format
- `chat_history.md` - Chat messages in Markdown format
- `config.json` - Session configuration
- `artifacts/` - Generated files (plots, tables, code)
  - `manifest.json` - Artifact manifest

## Usage

The JSON files can be imported back into RePORTaLiN or processed
with external tools. The Markdown chat history is human-readable
and can be viewed in any text editor or Markdown viewer.

---
Generated by RePORTaLiN v{EXPORT_VERSION}
"""
            archive.writestr("README.md", readme)

        zip_buffer.seek(0)
        return zip_buffer.getvalue()


def export_current_session() -> bytes | None:
    """Export the current Streamlit session, or return ``None`` if absent."""
    session_id = st.session_state.get("session_id")
    if not session_id:
        return None

    messages = st.session_state.get("messages", [])
    artifacts = st.session_state.get("artifacts", [])
    config = {
        "llm_provider": st.session_state.get("llm_provider"),
        "llm_model": st.session_state.get("llm_model"),
        "output_path": st.session_state.get("output_path"),
    }

    exporter = SessionExporter(str(session_id))
    return exporter.export_to_zip(messages=messages, artifacts=artifacts, config=config)


def render_export_dialog() -> None:
    """Render the full export panel for the current session."""
    st.markdown("### 📦 Export Session")

    session_id = st.session_state.get("session_id")
    if not session_id:
        st.warning("No active session to export.")
        return

    messages = st.session_state.get("messages", [])
    artifacts = st.session_state.get("artifacts", [])

    col1, col2 = st.columns(2)
    with col1:
        st.metric("Messages", len(messages))
    with col2:
        st.metric("Artifacts", len(artifacts))

    st.markdown("---")

    if st.button("📥 Download Export", use_container_width=True, type="primary"):
        with st.spinner("Preparing export..."):
            zip_data = export_current_session()
            if zip_data is None:
                st.error("Failed to create export")
            else:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                filename = f"reportalin_session_{session_id}_{timestamp}.zip"
                st.download_button(
                    label="💾 Save ZIP File",
                    data=zip_data,
                    file_name=filename,
                    mime="application/zip",
                    use_container_width=True,
                )
                st.success(f"✅ Export ready: {filename}")

    with st.expander("ℹ️ Export Contents"):
        st.markdown(
            """
            The export ZIP contains:

            - **chat_history.json** - Machine-readable chat log
            - **chat_history.md** - Human-readable Markdown
            - **config.json** - Session configuration
            - **artifacts/** - Generated plots, tables, code
            - **README.md** - Export documentation
            """
        )


def render_export_button() -> None:
    """Render a compact sidebar export button."""
    session_id = st.session_state.get("session_id")
    if not session_id:
        return

    if st.button("📦 Export Session", use_container_width=True):
        zip_data = export_current_session()
        if zip_data is not None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"reportalin_{session_id}_{timestamp}.zip"
            st.download_button(
                label="💾 Download",
                data=zip_data,
                file_name=filename,
                mime="application/zip",
                use_container_width=True,
            )


__all__ = [
    "EXPORT_VERSION",
    "SessionExporter",
    "export_current_session",
    "render_export_button",
    "render_export_dialog",
]
