"""Variable registry module for RePORTaLiN.

Phase 4 (main.instructions.md §4):
  * Build deterministic variable registry from Trio sources.
  * Output to output/{study}/clean/variables/variables.jsonl.

Phase 6 (main.instructions.md §6):
  * Match variables in evidence via registry exact matching.
  * Compute ALLOWED_VARIABLES + deterministic warnings.
"""

from .registry_builder import build_variable_registry
from .variable_matcher import MatchedVariable, load_registry, match_variables

__all__ = [
    "build_variable_registry",
    "MatchedVariable",
    "load_registry",
    "match_variables",
]

"""Canonical variable package for RePORTaLiN.

This package contains the deterministic, registry-backed variable layer used by
the active single-study, privacy-first, local-first runtime. It exposes:

- ``build_variable_registry``: build the study-scoped ``variables.jsonl`` source of truth
- ``build_form_schemas``: build deterministic per-form ``.schema.json`` companion artifacts
- ``load_registry``: load and validate the variable registry
- ``match_variables``: match retrieved evidence against registry variables deterministically
- ``MatchedVariable``: typed matched-variable result structure
- ``VariableMatcherError``: explicit registry/matcher validation error
- ``VariableRegistryBuilderError``: explicit registry-builder validation error
- ``FormSchemaBuilderError``: explicit form-schema validation error

Design rules:
  - The registry is authoritative for variable existence.
  - Matching is code-only and deterministic.
  - Per-form schemas enrich known variables but do not invent new ones.
  - This package must not expose legacy or alternate variable paths.
"""

from .form_schema_builder import FormSchemaBuilderError, build_form_schemas
from .registry_builder import VariableRegistryBuilderError
from .variable_matcher import (
    VariableMatcherError,
)

__all__ = [
    "build_variable_registry",
    "build_form_schemas",
    "MatchedVariable",
    "load_registry",
    "match_variables",
    "VariableMatcherError",
    "VariableRegistryBuilderError",
    "FormSchemaBuilderError",
]
