"""Root conftest.py — pytest collection configuration."""

# Exclude non-test scripts from collection (pytest global variable, not an ini option).
collect_ignore: list[str] = [
    "tests/fixtures/generate_fixtures.py",
    "tests/fixtures/generate_golden.py",
]

# Exclude generated __pycache__ dirs and any future fixture generators.
collect_ignore_glob: list[str] = [
    "**/__pycache__/*",
]
