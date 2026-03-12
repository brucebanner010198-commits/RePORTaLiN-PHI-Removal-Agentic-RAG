"""Variable registry module for RePORTaLiN.

Phase 4 (main.instructions.md §4):
  * Build deterministic variable registry from Trio sources.
  * Output to output/clean/variables/{study}/variables.jsonl.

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
