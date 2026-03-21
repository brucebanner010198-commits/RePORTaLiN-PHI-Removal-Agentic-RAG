"""Variable registry module for RePORTaLiN.

Phase 4 (main.instructions.md §4):
  * Build deterministic variable registry from Trio sources.
  * Output to output/{study}/clean/variables/variables.jsonl.
  * Rich metadata (description, allowed_values, notes) fused from all sources.
  * Per-form schemas are intermediate data, garbage-collected after registry build.

Phase 6 (main.instructions.md §6):
  * Match variables in evidence via registry exact matching.
  * Compute ALLOWED_VARIABLES + deterministic warnings.
"""

from .registry_builder import VariableRegistryBuilderError, build_variable_registry
from .variable_matcher import (
    MatchedVariable,
    VariableMatcherError,
    load_registry,
    match_variables,
)

__all__ = [
    "build_variable_registry",
    "MatchedVariable",
    "load_registry",
    "match_variables",
    "VariableMatcherError",
    "VariableRegistryBuilderError",
]
