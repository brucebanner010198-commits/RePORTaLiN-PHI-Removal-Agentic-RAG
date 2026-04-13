"""Interactive CLI (REPL) for the RePORTaLiN agentic RAG system.

Commands:
    :quit / :exit -- End the session.
    :reset -- Clear conversation history and start a new thread.
    :thread -- Show current thread ID.
    :good / :bad -- Rate the last response.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

import config
from scripts.rag.agent_graph import reset_agent, stream_query

logger = logging.getLogger(__name__)


def _print_answer(text: str) -> None:
    """Print the answer with visual formatting."""
    print(f"\n{'─' * 72}")
    print(text)
    print(f"{'─' * 72}\n")


def _handle_command(
    cmd: str,
    *,
    thread_id: str,
) -> tuple[str, bool]:
    """Handle REPL commands. Returns (thread_id, should_continue)."""
    if cmd in (":quit", ":exit"):
        print("Goodbye!")
        return thread_id, False

    if cmd == ":reset":
        new_thread = str(uuid.uuid4())
        reset_agent()
        print(f"Conversation reset. New thread: {new_thread[:8]}…")
        return new_thread, True

    if cmd == ":thread":
        print(f"Thread: {thread_id}")
        return thread_id, True

    if cmd == ":good":
        logger.info("Positive feedback for thread %s", thread_id)
        print("Thanks for the feedback!")
        return thread_id, True

    if cmd == ":bad":
        logger.info("Negative feedback for thread %s", thread_id)
        print("Sorry about that. Feedback recorded.")
        return thread_id, True

    print(f"Unknown command: {cmd}")
    print("Available: :quit, :exit, :reset, :thread, :good, :bad")
    return thread_id, True


def run_repl() -> None:
    """Start the interactive REPL loop."""
    print(f"\nRePORTaLiN RAG Assistant — {config.STUDY_NAME}")
    print("Type your question, or :quit to exit.\n")

    thread_id = str(uuid.uuid4())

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
            thread_id, should_continue = _handle_command(
                user_input,
                thread_id=thread_id,
            )
            if not should_continue:
                break
            continue

        # Stream through the ReAct agent
        try:
            answer = ""
            for state_update in stream_query(
                user_input,
                thread_id=thread_id,
                callbacks=callbacks if callbacks else None,
            ):
                # ReAct stream yields node-keyed dicts like {"agent": {...}}
                for node_output in state_update.values():
                    if not isinstance(node_output, dict):
                        continue
                    messages: list[BaseMessage] = node_output.get("messages", [])
                    for msg in reversed(messages):
                        if isinstance(msg, AIMessage) and msg.content:
                            answer = str(msg.content)
                            break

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
