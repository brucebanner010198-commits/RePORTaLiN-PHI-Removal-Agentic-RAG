"""Interactive CLI (REPL) for the RePORTaLiN agentic RAG system.

Commands:
    :quit / :exit -- End the session.
    :reset -- Clear conversation history.
    :thread -- Show current thread ID.
    :good / :bad -- Rate the last response.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from langchain_core.messages import BaseMessage

import config
from scripts.rag.agent_graph import stream_query

logger = logging.getLogger(__name__)


def _print_answer(text: str) -> None:
    """Print the answer with visual formatting."""
    print(f"\n{'─' * 72}")
    print(text)
    print(f"{'─' * 72}\n")


def _handle_command(
    cmd: str,
    *,
    messages: list[BaseMessage],
    last_run_id: str,
) -> tuple[list[BaseMessage], str, bool]:
    """Handle REPL commands. Returns (messages, last_run_id, should_continue)."""
    if cmd in (":quit", ":exit"):
        print("Goodbye!")
        return messages, last_run_id, False

    if cmd == ":reset":
        print("Conversation reset.")
        return [], str(uuid.uuid4()), True

    if cmd == ":thread":
        print(f"Thread: {last_run_id}")
        return messages, last_run_id, True

    if cmd == ":good":
        logger.info("Positive feedback for run %s", last_run_id)
        print("Thanks for the feedback!")
        return messages, last_run_id, True

    if cmd == ":bad":
        logger.info("Negative feedback for run %s", last_run_id)
        print("Sorry about that. Feedback recorded.")
        return messages, last_run_id, True

    print(f"Unknown command: {cmd}")
    print("Available: :quit, :exit, :reset, :thread, :good, :bad")
    return messages, last_run_id, True


def run_repl() -> None:
    """Start the interactive REPL loop."""
    print(f"\nRePORTaLiN RAG Assistant — {config.STUDY_NAME}")
    print("Type your question, or :quit to exit.\n")

    messages: list[BaseMessage] = []
    last_run_id = str(uuid.uuid4())

    # Optional telemetry
    callbacks: list[Any] = []
    try:
        from scripts.utils.telemetry import TelemetryLogger

        callbacks.append(TelemetryLogger())
        logger.debug("Telemetry logger attached")
    except ImportError:
        logger.debug("Telemetry not available")

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not user_input:
            continue

        if user_input.startswith(":"):
            messages, last_run_id, should_continue = _handle_command(
                user_input,
                messages=messages,
                last_run_id=last_run_id,
            )
            if not should_continue:
                break
            continue

        # Stream through agent graph
        try:
            answer = ""
            for state_update in stream_query(
                user_input,
                messages=messages,
                callbacks=callbacks,
            ):
                # Each node returns a partial state dict
                if "answer" in state_update.get("answer", {}):
                    answer = state_update["answer"]["answer"]
                elif isinstance(state_update, dict):
                    for node_output in state_update.values():
                        if isinstance(node_output, dict):
                            if "answer" in node_output:
                                answer = node_output["answer"]
                            if "messages" in node_output:
                                messages = node_output["messages"]
                            if "run_id" in node_output:
                                last_run_id = node_output["run_id"]

            if answer:
                _print_answer(answer)
            else:
                print("\n(No answer generated. Try rephrasing your question.)\n")

        except KeyboardInterrupt:
            print("\n(Interrupted)")
        except Exception as exc:
            logger.exception("Agent error")
            print(f"\nError: {exc}\n")


def main() -> None:
    """Entry point for the CLI."""
    from scripts.utils.logging_system import setup_logging

    setup_logging()
    run_repl()


if __name__ == "__main__":
    main()
