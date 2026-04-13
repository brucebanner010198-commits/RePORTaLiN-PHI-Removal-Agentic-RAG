"""Agent configuration types for RePORTaLiN.

The ReAct agent (``create_react_agent``) manages its own internal state
(messages, tool calls, etc.).  This module defines only the lightweight
configuration types passed at invocation time.
"""

from __future__ import annotations

from typing import TypedDict


class AgentConfig(TypedDict, total=False):
    """Invocation-time configuration for the ReAct agent.

    Attributes:
        thread_id: Unique conversation thread ID for MemorySaver persistence.
        study_name: Name of the active study (for prompt formatting).
    """

    thread_id: str
    study_name: str
