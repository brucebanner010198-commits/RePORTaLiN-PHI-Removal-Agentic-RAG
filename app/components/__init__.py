"""App component package for RePORTaLiN.

This package groups the active Streamlit component layer, including
authentication, session-state handling, and session export helpers. The file
stays intentionally minimal.

Why keep this file:
- pytest and Python package tooling use ``__init__.py`` to treat directories as
  packages and preserve fully qualified import names when package-style imports
  are used. citeturn799301search0turn799301search3
- A minimal package marker here is enough; heavy imports in package initializers
  are unnecessary and can create import-time side effects during app startup. citeturn799301search0turn799301search1
"""

__all__: list[str] = []
