"""Canonical intake package for RePORTaLiN.

This package contains the active clean-intake assembly logic for the
single-study, privacy-first, local-first runtime. At the current runtime stage,
its public surface is intentionally narrow:

- ``build_initial_trio_bundle``: assemble the deterministic pre-dataset Trio manifest
- ``TrioBundleError``: explicit validation error for malformed intake inputs

Design rules:
- This package must expose only the current intake path, not legacy flows.
- The Trio bundle is deterministic and excludes dataset content by design.
- Package exports should make the supported intake boundary explicit.
"""

from .trio_bundle import TrioBundleError, build_initial_trio_bundle

__all__ = ["build_initial_trio_bundle", "TrioBundleError"]
