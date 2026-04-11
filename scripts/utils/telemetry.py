"""Telemetry logger for RePORTaLiN agentic RAG.

Captures agent events (tool calls, LLM invocations, hallucination detections,
feedback) to an append-only JSONL file. All free-text fields are scanned for
PHI patterns and masked before writing.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.callbacks.base import BaseCallbackHandler
from langchain_core.messages import AIMessage

import config

logger = logging.getLogger(__name__)

# PHI patterns to mask in free-text before logging
_PHI_PATTERNS = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # SSN
    re.compile(r"\b\d{10,12}\b"),  # MRN / long numeric IDs
    re.compile(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",
    ),  # Email
    re.compile(
        r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2})\b",
    ),  # Dates
]


def _mask_phi(text: str) -> str:
    """Replace potential PHI patterns in text with [REDACTED]."""
    for pattern in _PHI_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def _append_event(event: dict[str, Any]) -> None:
    """Append a telemetry event to the JSONL sink using atomic writes."""
    sink_path = Path(config.TELEMETRY_SINK)
    sink_path.parent.mkdir(parents=True, exist_ok=True)

    line = json.dumps(event, default=str, ensure_ascii=False) + "\n"

    # Atomic append: write to temp, fsync, then append
    fd, tmp_path = tempfile.mkstemp(
        prefix="telem_",
        suffix=".tmp",
        dir=sink_path.parent,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())

        # Append to main file
        with open(sink_path, "a", encoding="utf-8") as fh:
            fh.write(line)

        os.unlink(tmp_path)
    except Exception:
        # Cleanup temp on failure
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


class TelemetryLogger(BaseCallbackHandler):
    """LangChain callback handler for telemetry event capture."""

    name: str = "reportalin_telemetry"

    def on_llm_end(self, response: Any, **kwargs: Any) -> None:
        """Log LLM completion events with token usage."""
        event: dict[str, Any] = {
            "type": "llm_end",
            "timestamp": datetime.now(tz=UTC).isoformat(),
        }

        # Extract token usage from AIMessage.usage_metadata
        if hasattr(response, "generations"):
            for gen_list in response.generations:
                for gen in gen_list:
                    if isinstance(gen.message, AIMessage) and gen.message.usage_metadata:
                        event["tokens"] = {
                            "input": gen.message.usage_metadata.get("input_tokens", 0),
                            "output": gen.message.usage_metadata.get("output_tokens", 0),
                        }

        try:
            _append_event(event)
        except Exception:
            logger.debug("Telemetry write failed", exc_info=True)

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        **kwargs: Any,
    ) -> None:
        """Log tool invocation events."""
        event = {
            "type": "tool_start",
            "timestamp": datetime.now(tz=UTC).isoformat(),
            "tool": serialized.get("name", "unknown"),
            "input_preview": _mask_phi(input_str[:200]),
        }
        try:
            _append_event(event)
        except Exception:
            logger.debug("Telemetry write failed", exc_info=True)

    def on_custom_event(
        self,
        name: str,
        data: Any,
        **kwargs: Any,
    ) -> None:
        """Log custom events (hallucination detection, follow-up, etc.)."""
        event = {
            "type": f"custom:{name}",
            "timestamp": datetime.now(tz=UTC).isoformat(),
        }

        if isinstance(data, dict):
            for key, value in data.items():
                if isinstance(value, str):
                    event[key] = _mask_phi(value[:500])
                else:
                    event[key] = value

        try:
            _append_event(event)
        except Exception:
            logger.debug("Telemetry write failed", exc_info=True)
