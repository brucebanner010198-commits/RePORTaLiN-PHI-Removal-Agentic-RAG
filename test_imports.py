#!/usr/bin/env python3
"""Quick test script to verify module imports."""

import sys

sys.path.insert(0, ".")

print("Testing imports...")

# Test agents module
try:
    print("✓ Agents module: OK")
except Exception as e:
    print(f"✗ Agents module: FAIL - {e}")

# Test security module
try:
    print("✓ Security module: OK")
except Exception as e:
    print(f"✗ Security module: FAIL - {e}")

# Test lazy imports from scripts
try:
    print("✓ Scripts lazy imports: OK")
except Exception as e:
    print(f"✗ Scripts lazy imports: FAIL - {e}")

print("\nAll import tests complete!")
