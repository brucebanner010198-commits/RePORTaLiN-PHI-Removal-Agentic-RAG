"""Pages package initialization."""

"""App pages package for RePORTaLiN.

This package groups the active Streamlit page layer, including login, chat,
settings, and variable-explorer pages. The file stays intentionally minimal.

Why keep this file:
- Python package tooling uses ``__init__.py`` to mark regular packages.
- When pytest discovers modules inside package-style layouts, preserving the
  fully qualified import name helps avoid duplicate-name import issues.
- A minimal package marker here is enough; heavy imports in package
  initializers are unnecessary and can create import-time side effects.
"""

__all__: list[str] = []
