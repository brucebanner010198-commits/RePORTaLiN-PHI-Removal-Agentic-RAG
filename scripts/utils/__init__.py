"""Utility modules for clinical data processing and infrastructure.

This subpackage provides cross-cutting concerns and infrastructure utilities
used throughout the RePORTaLiN pipeline. It includes centralized logging.

Subpackage Architecture:
    **Logging Infrastructure** (logging_system.py):
        Centralized logging with dual output (console + file), color-coded
        severity levels, and configurable verbosity modes.

Public API:
    The utils package exposes the centralized logging system at the top level
    for easy access from any module:

    **Logging Functions**:
        - setup_logger: Configure logger instance
        - get_logger: Retrieve existing logger
        - setup_logging: Legacy setup function (deprecated)
        - get_log_file_path: Get path to log file
        - debug, info, warning, error, critical, success: Direct log functions

Module Attributes:
    __version__ (str): Current package version
    __all__ (list): Exported logging functions

Example:
    >>> # Import logging utilities
    >>> from scripts.utils import setup_logger, info, error
    >>> import logging
    >>>
    >>> # Setup centralized logger
    >>> setup_logger(name='my_pipeline', log_level=logging.INFO, simple_mode=True)
    >>>
    >>> # Log messages
    >>> info("Starting data processing...")  # doctest: +SKIP
    >>> error("File not found: data.xlsx")  # doctest: +SKIP

Notes:
    - Only logging functions are in __all__ (most commonly used)
    - All utilities share the same logger via logging_system

See Also:
    scripts.utils.logging_system: Centralized logging implementation
    main.py: Sets up logging using setup_logger()
"""

from __version__ import __version__

from .logging_system import (
    critical,
    debug,
    error,
    get_log_file_path,
    get_logger,
    info,
    setup_logger,
    setup_logging,
    success,
    warning,
)

__all__ = [
    "get_logger",
    "setup_logging",
    "setup_logger",
    "get_log_file_path",
    "debug",
    "info",
    "warning",
    "error",
    "critical",
    "success",
]
