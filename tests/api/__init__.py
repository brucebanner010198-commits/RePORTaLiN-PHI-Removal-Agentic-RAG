"""API test package for RePORTaLiN.

This package groups tests for the active FastAPI surface and query-pipeline
contracts. The file stays intentionally minimal.

Why keep this file:
- pytest treats directories with ``__init__.py`` as packages, which preserves
  fully qualified import names for tests under package-style collection.
- A minimal package marker here is enough; heavy imports in test package
  initializers are unnecessary and can create side effects during collection.
"""

__all__: list[str] = []
