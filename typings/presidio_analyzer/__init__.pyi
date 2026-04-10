# Minimal type stubs for presidio-analyzer.
# Only the surface used by RePORTaLiN is typed here.

from typing import Any

class RecognizerResult:
    entity_type: str
    start: int
    end: int
    score: float

class AnalyzerEngine:
    def __init__(self, **kwargs: Any) -> None: ...
    def analyze(
        self,
        text: str,
        *,
        language: str = ...,
        entities: list[str] | None = ...,
        score_threshold: float = ...,
        **kwargs: Any,
    ) -> list[RecognizerResult]: ...
