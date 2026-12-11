from typing import Literal

from pydantic import BaseModel, Field


class ReportSegmentSchema(BaseModel):
    """Normalized text segment with traceable document source location."""

    segment_index: int = Field(ge=0)
    source_type: Literal["pdf_page", "docx_paragraph"]
    page_number: int | None = Field(default=None, ge=1)
    paragraph_index: int | None = Field(default=None, ge=0)
    location_label: str
    text: str
    char_count: int = Field(ge=1)


class ReportSourceMetadataSchema(BaseModel):
    """Document-level source structure metadata."""

    page_count: int | None = Field(default=None, ge=1)
    paragraph_count: int | None = Field(default=None, ge=0)
    non_empty_segments: int = Field(ge=1)


class ReportIngestionResponse(BaseModel):
    """Response payload returned after report validation and text extraction."""

    filename: str
    file_type: Literal["pdf", "docx"]
    size_bytes: int = Field(ge=1)
    sha256: str
    total_segments: int = Field(ge=1)
    total_characters: int = Field(ge=1)
    source_metadata: ReportSourceMetadataSchema
    normalized_text: str
    segments: list[ReportSegmentSchema]
