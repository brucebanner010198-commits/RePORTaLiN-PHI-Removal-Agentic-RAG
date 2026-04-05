"""Canonical intake package for RePORTaLiN.

This package contains the active clean-intake assembly logic for the
single-study, privacy-first, local-first runtime. At the current runtime stage,
its public surface is intentionally narrow:

- ``build_initial_trio_bundle``: assemble the deterministic Trio manifest
- ``load_trio_bundle_manifest``: load and validate a manifest from disk
- ``TrioBundleError``: explicit validation error for malformed intake inputs
- ``TrioBundleManifest``: aggregated manifest data model
- ``TrioBundleRecord``: single record entry in the manifest

Design rules:
- This package must expose only the current intake path, not legacy flows.
- The Trio bundle is deterministic and includes integrity verification.
- Package exports should make the supported intake boundary explicit.
"""

from .trio_bundle import (
    TrioBundleError,
    TrioBundleManifest,
    TrioBundleRecord,
    build_initial_trio_bundle,
    load_trio_bundle_manifest,
)

__all__ = [
    "TrioBundleError",
    "TrioBundleManifest",
    "TrioBundleRecord",
    "build_initial_trio_bundle",
    "load_trio_bundle_manifest",
]
