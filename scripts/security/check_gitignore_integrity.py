"""Pre-commit hook: verify .gitignore contains all critical PHI/security patterns.

This script is invoked by the ``gitignore-integrity`` pre-commit hook whenever
``.gitignore`` is modified.  It ensures that essential patterns protecting PHI
artifacts, encryption keys, and sensitive output directories are never
accidentally removed.

Exit code:
    0 — all required patterns present.
    1 — one or more required patterns missing (commit is blocked).
"""

from __future__ import annotations

import sys
from pathlib import Path

# Patterns that MUST appear in .gitignore (substring match on each line).
# These protect encryption keys, PHI mapping files, vault artifacts, raw data,
# and the output directory from accidental commit.
REQUIRED_PATTERNS: list[str] = [
    # Encryption keys
    "*.key",
    "*.pem",
    "*.fernet",
    "*.secret",
    # Environment secrets
    ".env",
    "!.env.example",
    # PHI mapping artifacts
    "*_mappings.json",
    "*_mappings.json.enc",
    "*_deidentification_key.key",
    # Raw data zone
    "data/raw/**",
    # Output directory
    "output/",
    # Credentials
    "credentials.json",
]


def main() -> int:
    gitignore = Path(".gitignore")
    if not gitignore.is_file():
        print("ERROR: .gitignore not found in repository root.", file=sys.stderr)
        return 1

    content = gitignore.read_text(encoding="utf-8")
    lines = [line.strip() for line in content.splitlines()]

    missing: list[str] = []
    for pattern in REQUIRED_PATTERNS:
        if pattern not in lines:
            missing.append(pattern)

    if missing:
        print("❌ .gitignore integrity check FAILED.", file=sys.stderr)
        print("   The following critical patterns are missing:\n", file=sys.stderr)
        for p in missing:
            print(f"     {p}", file=sys.stderr)
        print(
            "\n   These patterns protect PHI artifacts and encryption keys.",
            file=sys.stderr,
        )
        print("   Restore them before committing.", file=sys.stderr)
        return 1

    print("✅ .gitignore integrity check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
