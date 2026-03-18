"""Backward-compatible shim — canonical code lives in ``scripts.extraction.load_dictionary``.

All public symbols are re-exported so that existing ``from scripts.load_dictionary import …``
statements continue to work.
"""

from scripts.extraction.load_dictionary import *  # noqa: F401,F403
from scripts.extraction.load_dictionary import __all__  # noqa: F401
