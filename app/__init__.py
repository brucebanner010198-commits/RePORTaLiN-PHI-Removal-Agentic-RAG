"""App package for RePORTaLiN.

This package contains the active Streamlit application layer, including the
entrypoint, reusable UI components, and page modules. The file stays
intentionally minimal.

Why keep this file:
- Python package tooling uses ``__init__.py`` to mark a regular package.
- In package-style layouts, preserving fully qualified import names helps avoid
  duplicate-name import issues during pytest collection.
- A minimal package marker here is enough; heavy imports in package initializers
  are unnecessary and can create import-time side effects.
"""

__all__: list[str] = []
