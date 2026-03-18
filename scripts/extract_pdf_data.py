"""Backward-compatible shim — canonical code lives in ``scripts.extraction.extract_pdf_data``.

All public symbols are re-exported so that existing ``from scripts.extract_pdf_data import …``
statements continue to work.
"""

from scripts.extraction.extract_pdf_data import *  # noqa: F401,F403
from scripts.extraction.extract_pdf_data import __all__  # noqa: F401
