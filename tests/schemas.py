"""Pydantic models for validating extractor JSONL output schemas.

Each model reflects the *current* JSONL record shape produced by the extractors.
Do NOT redesign these schemas — they lock the existing output format.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ExcelOriginalRecord(BaseModel):
    """One row from extract_data original output (all columns + source_file)."""

    model_config = ConfigDict(extra="allow")
    source_file: str


class ExcelCleanedRecord(BaseModel):
    """One row from extract_data cleaned output (duplicates removed + source_file)."""

    model_config = ConfigDict(extra="allow")
    source_file: str


class DictionaryRecord(BaseModel):
    """One row from load_dictionary JSONL output."""

    model_config = ConfigDict(populate_by_name=True)

    Variable: str
    Label: str
    Type: str
    Table: str
    sheet: str = Field(alias="__sheet__")
    table_name: str = Field(alias="__table__")
    source_file: str = Field(alias="__source_file__")


class PDFChunkMetadata(BaseModel):
    """Nested metadata block inside a PDF original chunk record."""

    model_config = ConfigDict(extra="allow")
    source_type: str
    filename: str


class PDFAnnotationRecord(BaseModel):
    """One annotation-context entry attached to a PDF chunk."""

    model_config = ConfigDict(extra="allow")
    variable_name: str
    normalized_name: str | None = None
    annotation_class: str = "variable"
    page_number: int
    x0: float
    top: float
    x1: float
    bottom: float
    nearby_text: str


class PDFOriginalRecord(BaseModel):
    """One chunk from extract_pdf_data original output."""

    source: str
    form_code: str | None
    form_title: str | None
    chunk_index: int
    page_number: int
    section_title: str
    text: str
    token_count: int
    chunk_strategy: str
    folder_path: str
    annotations: list[PDFAnnotationRecord]
    metadata: PDFChunkMetadata


class PDFSectionRecord(BaseModel):
    """One section from extract_pdf_data by_section output."""

    source: str
    form_code: str | None
    form_title: str | None
    section_title: str
    page_numbers: list[int]
    text: str
    total_tokens: int
    sections_count: int
