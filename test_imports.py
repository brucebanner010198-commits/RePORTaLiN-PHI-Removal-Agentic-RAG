#!/usr/bin/env python3
"""Quick test script to verify module imports."""

import sys
sys.path.insert(0, '.')

print("Testing imports...")

# Test agents module
try:
    from scripts.agents import AnalystAgent, SandboxExecutor, OutputRenderer
    print("✓ Agents module: OK")
except Exception as e:
    print(f"✗ Agents module: FAIL - {e}")

# Test security module
try:
    from scripts.security import RBAC, Role, Permission, NuclearClean, EncryptedLogger
    print("✓ Security module: OK")
except Exception as e:
    print(f"✗ Security module: FAIL - {e}")

# Test lazy imports from scripts
try:
    from scripts import load_study_dictionary, extract_excel_to_jsonl
    print("✓ Scripts lazy imports: OK")
except Exception as e:
    print(f"✗ Scripts lazy imports: FAIL - {e}")

print("\nAll import tests complete!")
