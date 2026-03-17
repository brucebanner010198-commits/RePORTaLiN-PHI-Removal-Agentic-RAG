"""
Session Export Component

Export session data as ZIP bundle containing chat history,
artifacts, and configuration.
"""

import io
import json
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st


class SessionExporter:
    """
    Exports session data as a ZIP bundle.

    Bundle contents:
    - session_info.json: Session metadata
    - chat_history.json: All chat messages
    - chat_history.md: Markdown-formatted chat
    - artifacts/: Generated files (plots, tables, etc.)
    - config.json: Session configuration
    """

    def __init__(self, session_id: str):
        """
        Initialize session exporter.

        Args:
            session_id: Session ID for naming
        """
        self.session_id = session_id
        self.timestamp = datetime.now()

    def _format_chat_markdown(self, messages: list[dict[str, Any]]) -> str:
        """
        Format chat messages as Markdown.

        Args:
            messages: List of chat messages

        Returns:
            Markdown-formatted string
        """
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

        for msg in messages:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            timestamp = msg.get("timestamp", "")

            # Format role header
            if role == "user":
                lines.append("## 👤 User")
            elif role == "assistant":
                lines.append("## 🤖 Assistant")
            else:
                lines.append(f"## {role.title()}")

            if timestamp:
                lines.append(f"*{timestamp}*")

            lines.append("")
            lines.append(content)
            lines.append("")

            # Add citations if present
            citations = msg.get("citations", [])
            if citations:
                lines.append("**Sources:**")
                for cite in citations:
                    source = cite.get("source", "Unknown")
                    lines.append(f"- {source}")
                lines.append("")

            lines.append("---")
            lines.append("")

        return "\n".join(lines)

    def _format_chat_json(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        """
        Format chat messages for JSON export.

        Args:
            messages: List of chat messages

        Returns:
            JSON-serializable dictionary
        """
        return {
            "session_id": self.session_id,
            "exported_at": self.timestamp.isoformat(),
            "message_count": len(messages),
            "messages": [
                {
                    "id": msg.get("id"),
                    "role": msg.get("role"),
                    "content": msg.get("content"),
                    "timestamp": msg.get("timestamp"),
                    "citations": msg.get("citations", []),
                    "confidence": msg.get("confidence"),
                    "metadata": {
                        k: v
                        for k, v in msg.items()
                        if k
                        not in ["id", "role", "content", "timestamp", "citations", "confidence"]
                    },
                }
                for msg in messages
            ],
        }

    def export_to_zip(
        self,
        messages: list[dict[str, Any]],
        artifacts: list[dict[str, Any]],
        config: dict[str, Any],
    ) -> bytes:
        """
        Export session to ZIP bundle.

        Args:
            messages: Chat messages
            artifacts: Session artifacts
            config: Session configuration

        Returns:
            ZIP file bytes
        """
        # Create in-memory ZIP
        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            # Session info
            session_info = {
                "session_id": self.session_id,
                "exported_at": self.timestamp.isoformat(),
                "version": "2.0",
                "contents": {
                    "messages": len(messages),
                    "artifacts": len(artifacts),
                },
            }
            zf.writestr("session_info.json", json.dumps(session_info, indent=2))

            # Chat history - JSON
            chat_json = self._format_chat_json(messages)
            zf.writestr("chat_history.json", json.dumps(chat_json, indent=2))

            # Chat history - Markdown
            chat_md = self._format_chat_markdown(messages)
            zf.writestr("chat_history.md", chat_md)

            # Configuration
            config_export = {
                "session_id": self.session_id,
                "exported_at": self.timestamp.isoformat(),
                "llm_provider": config.get("llm_provider"),
                "llm_model": config.get("llm_model"),
                "output_path": config.get("output_path"),
            }
            zf.writestr("config.json", json.dumps(config_export, indent=2))

            # Artifacts
            artifacts_manifest = []
            for artifact in artifacts:
                artifact_record = {
                    "id": artifact.get("id"),
                    "type": artifact.get("type"),
                    "name": artifact.get("name"),
                    "created_at": artifact.get("created_at"),
                }

                # Include artifact file if exists
                artifact_path = artifact.get("path")
                if artifact_path and Path(artifact_path).exists():
                    file_path = Path(artifact_path)
                    archive_name = f"artifacts/{file_path.name}"
                    zf.write(file_path, archive_name)
                    artifact_record["archive_path"] = archive_name

                artifacts_manifest.append(artifact_record)

            zf.writestr(
                "artifacts/manifest.json", json.dumps({"artifacts": artifacts_manifest}, indent=2)
            )

            # README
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
Generated by RePORTaLiN v2.0
"""
            zf.writestr("README.md", readme)

        zip_buffer.seek(0)
        return zip_buffer.getvalue()


def export_current_session() -> bytes | None:
    """
    Export the current Streamlit session.

    Returns:
        ZIP file bytes or None if no session
    """
    session_id = st.session_state.get("session_id")
    if not session_id:
        return None

    # Gather session data
    messages = st.session_state.get("messages", [])
    artifacts = st.session_state.get("artifacts", [])

    config = {
        "llm_provider": st.session_state.get("llm_provider"),
        "llm_model": st.session_state.get("llm_model"),
        "output_path": st.session_state.get("output_path"),
    }

    # Create exporter and export
    exporter = SessionExporter(session_id)
    return exporter.export_to_zip(
        messages=messages,
        artifacts=artifacts,
        config=config,
    )


def render_export_dialog():
    """Render session export dialog."""

    st.markdown("### 📦 Export Session")

    session_id = st.session_state.get("session_id")
    if not session_id:
        st.warning("No active session to export.")
        return

    # Session stats
    messages = st.session_state.get("messages", [])
    artifacts = st.session_state.get("artifacts", [])

    col1, col2 = st.columns(2)
    with col1:
        st.metric("Messages", len(messages))
    with col2:
        st.metric("Artifacts", len(artifacts))

    st.markdown("---")

    # Export button
    if st.button("📥 Download Export", use_container_width=True, type="primary"):
        with st.spinner("Preparing export..."):
            zip_data = export_current_session()

            if zip_data:
                # Generate filename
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
            else:
                st.error("Failed to create export")

    # Export format info
    with st.expander("ℹ️ Export Contents"):
        st.markdown("""
        The export ZIP contains:

        - **chat_history.json** - Machine-readable chat log
        - **chat_history.md** - Human-readable Markdown
        - **config.json** - Session configuration
        - **artifacts/** - Generated plots, tables, code
        - **README.md** - Export documentation
        """)


def render_export_button():
    """Render compact export button for sidebar."""

    session_id = st.session_state.get("session_id")
    if not session_id:
        return

    if st.button("📦 Export Session", use_container_width=True):
        zip_data = export_current_session()

        if zip_data:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"reportalin_{session_id}_{timestamp}.zip"

            st.download_button(
                label="💾 Download",
                data=zip_data,
                file_name=filename,
                mime="application/zip",
                use_container_width=True,
            )


# Export public interface
__all__ = [
    "SessionExporter",
    "export_current_session",
    "render_export_dialog",
    "render_export_button",
]
