"""Backward-compatible shim — canonical code lives in ``scripts.extraction.extract_dataset``.

All public symbols are re-exported so that existing ``from scripts.extract_dataset import …``
statements continue to work.
"""

from scripts.extraction.extract_dataset import *  # noqa: F401,F403
from scripts.extraction.extract_dataset import __all__  # noqa: F401
