"""Variable registry module for RePORTaLiN.

Phase 4 (main.instructions.md §4):
  * Build deterministic variable registry from Trio sources.
  * Output to data/clean/variables/{study}/variables.jsonl.
"""

from .registry_builder import build_variable_registry

__all__ = ["build_variable_registry"]
