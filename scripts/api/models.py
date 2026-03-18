"""Pydantic request/response models for the RePORTaLiN API.

Phase 7.1 (main.instructions.md §7.1):
  POST /query, GET /variables/search, GET /variables/{var_name}
"""

from __future__ import annotations

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Query endpoint
# ---------------------------------------------------------------------------


class QueryRequest(BaseModel):
    """POST /query request body."""

    study_id: str = Field(default="", description="Study identifier (defaults to configured study)")
    question: str = Field(min_length=1, max_length=2000, description="User question")


class Citation(BaseModel):
    chunk_id: str
    reason: str


class PlotTableSuggestion(BaseModel):
    type: str  # "plot" | "table"
    variables: list[str]
    description: str


class VariableWarning(BaseModel):
    variable: str
    warnings: list[str]


class QueryResponse(BaseModel):
    """POST /query response body."""

    answer_markdown: str
    citations: list[Citation] = []
    variables_used: list[str] = []
    variable_warnings: list[VariableWarning] = []
    plot_table_suggestions: list[PlotTableSuggestion] = []
    warnings: list[str] = []


# ---------------------------------------------------------------------------
# Variable endpoints
# ---------------------------------------------------------------------------


class VariableRecord(BaseModel):
    variable: str
    label: str = ""
    type: str = ""
    table: str = ""
    in_dictionary: bool = False
    in_dataset: bool = False
    in_pdf: bool = False
    warnings: list[str] = []


class VariableSearchResponse(BaseModel):
    results: list[VariableRecord]
    total: int
