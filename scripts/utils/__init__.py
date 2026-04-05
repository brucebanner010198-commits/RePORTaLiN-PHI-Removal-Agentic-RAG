"""Canonical utilities package for RePORTaLiN.

This package exposes the active shared utility boundary for the single-study,
privacy-first, local-first runtime. Its public surface is intentionally narrow
and currently centered on the centralized logging system.

Public API:
- logger setup and retrieval helpers
- convenience log functions for common levels
- success-level logging support
- current package version marker

Design rules:
- Package exports must match the live runtime utility surface.
- ``__init__.py`` should stay minimal and avoid heavy initialization.
- Utilities are re-exported here only when they are broadly used across the project.
"""

from __version__ import __version__

from .logging_system import (
    critical,
    debug,
    error,
    exception,
    get_log_file_path,
    get_logger,
    info,
    reset_logging,
    setup_logger,
    setup_logging,
    step_progress,
    success,
    warning,
)

__all__ = [
    "__version__",
    "critical",
    "debug",
    "error",
    "exception",
    "get_log_file_path",
    "get_logger",
    "info",
    "reset_logging",
    "setup_logger",
    "setup_logging",
    "step_progress",
    "success",
    "warning",
]
