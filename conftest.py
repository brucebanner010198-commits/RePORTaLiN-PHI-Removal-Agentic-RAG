"""Root pytest collection configuration for RePORTaLiN.

This file customizes global test collection behavior for the repository.

Why this shape is correct:
- ``collect_ignore`` can be declared in ``conftest.py`` to exclude specific
  files or directories from collection.
- ``collect_ignore_glob`` can be declared in ``conftest.py`` to exclude paths
  using Unix shell-style glob patterns.
- Fixture-generation utilities under ``tests/fixtures/`` are support scripts,
  not test modules, so they should be ignored during collection.
"""

from __future__ import annotations

# Exclude fixture-generation utilities from pytest collection.
collect_ignore: list[str] = [
    "tests/fixtures/generate_fixtures.py",
    "tests/fixtures/generate_golden.py",
]

# Exclude Python cache directories and compiled cache artifacts.
collect_ignore_glob: list[str] = [
    "**/__pycache__/*",
    "**/*.pyc",
]
