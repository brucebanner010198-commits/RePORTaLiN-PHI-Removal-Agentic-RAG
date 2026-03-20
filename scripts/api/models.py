"""Pydantic request/response models for the RePORTaLiN API.

These models define the canonical API contract for the active single-study,
privacy-first, local-first runtime. They are used by the FastAPI layer and the
retrieval-backed query pipeline.

Design rules:
  - Request and response shapes are explicit and validated.
  - Unknown fields are rejected.
  - List defaults use ``default_factory``.
  - The API contract stays deterministic and registry-backed.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Query endpoint
# ---------------------------------------------------------------------------


class _StrictModel(BaseModel):
    """Base model that forbids undeclared fields in API payloads."""

    model_config = ConfigDict(extra="forbid")


class QueryRequest(_StrictModel):
    """POST /query request body."""

    study_id: str = Field(
        default="", max_length=200, description="Study identifier (defaults to configured study)"
    )
    question: str = Field(min_length=1, max_length=2000, description="User question")


class Citation(_StrictModel):
    chunk_id: str = Field(min_length=1, max_length=500)
    reason: str = Field(default="", max_length=2000)


class PlotTableSuggestion(_StrictModel):
    type: str = Field(default="table", max_length=50)  # "plot" | "table"
    variables: list[str] = Field(default_factory=list)
    description: str = Field(default="", max_length=2000)


class VariableWarning(_StrictModel):
    variable: str = Field(min_length=1, max_length=500)
    warnings: list[str] = Field(default_factory=list)


class QueryResponse(_StrictModel):
    """POST /query response body."""

    answer_markdown: str = Field(default="", max_length=50000)
    citations: list[Citation] = Field(default_factory=list)
    variables_used: list[str] = Field(default_factory=list)
    variable_warnings: list[VariableWarning] = Field(default_factory=list)
    plot_table_suggestions: list[PlotTableSuggestion] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Variable endpoints
# ---------------------------------------------------------------------------


class VariableRecord(_StrictModel):
    variable: str = Field(min_length=1, max_length=500)
    label: str = Field(default="", max_length=2000)
    type: str = Field(default="", max_length=200)
    table: str = Field(default="", max_length=500)
    in_dictionary: bool = False
    in_dataset: bool = False
    in_pdf: bool = False
    warnings: list[str] = Field(default_factory=list)


class VariableSearchResponse(_StrictModel):
    results: list[VariableRecord] = Field(default_factory=list)
    total: int = Field(ge=0)
