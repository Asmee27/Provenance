import enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.report import ReportSegmentSchema


class ClaimCategory(str, enum.Enum):
    """Supported technical categories for extracted implementation claims."""

    TECHNOLOGY = "technology"
    FRAMEWORK = "framework"
    API = "api"
    DATABASE = "database"
    AUTHENTICATION = "authentication"
    ALGORITHM = "algorithm"
    FEATURE = "feature"
    TESTING = "testing"


class ClaimSourceSchema(BaseModel):
    """Source location and supporting text linking a claim back to the report."""

    source_type: Literal["pdf_page", "docx_paragraph"]
    segment_index: int = Field(ge=0)
    page_number: int | None = Field(default=None, ge=1)
    paragraph_index: int | None = Field(default=None, ge=0)
    location_label: str = Field(min_length=1)
    source_text: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_location_fields(self) -> "ClaimSourceSchema":
        if self.source_type == "pdf_page":
            if self.page_number is None or self.paragraph_index is not None:
                raise ValueError(
                    "pdf_page claims must set page_number and leave paragraph_index unset."
                )
        elif self.source_type == "docx_paragraph":
            if self.paragraph_index is None or self.page_number is not None:
                raise ValueError(
                    "docx_paragraph claims must set paragraph_index and leave page_number unset."
                )
        return self


class ExtractedClaimSchema(BaseModel):
    """Atomic, verifiable technical implementation claim extracted from a report."""

    claim_index: int = Field(ge=0)
    claim_text: str = Field(min_length=1)
    category: ClaimCategory
    technologies: list[str] = Field(default_factory=list)
    is_atomic: bool = True
    source: ClaimSourceSchema


class ClaimExtractionRequest(BaseModel):
    """Request payload accepting parsed report segments from Phase 1 ingestion."""

    filename: str | None = None
    file_type: Literal["pdf", "docx"] | None = None
    segments: list[ReportSegmentSchema] = Field(min_length=1)


class ClaimExtractionResponse(BaseModel):
    """Structured response containing extracted atomic technical claims."""

    filename: str | None = None
    file_type: Literal["pdf", "docx"] | None = None
    total_segments_processed: int = Field(ge=1)
    total_claims: int = Field(ge=0)
    provider: str
    model: str
    claims: list[ExtractedClaimSchema]


class LLMExtractedClaimItem(BaseModel):
    """Expected per-claim JSON structure returned by the LLM provider."""

    segment_index: int = Field(ge=0)
    claim_text: str = Field(min_length=1)
    category: ClaimCategory
    technologies: list[str] = Field(default_factory=list)
    supporting_text: str = Field(min_length=1)

    @field_validator("category", mode="before")
    @classmethod
    def _normalize_category(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("technologies", mode="before")
    @classmethod
    def _coerce_null_technologies(cls, value: object) -> object:
        if value is None:
            return []
        return value


class LLMClaimExtractionBatch(BaseModel):
    """Expected batch-level JSON envelope returned by the LLM provider."""

    claims: list[LLMExtractedClaimItem] = Field(default_factory=list)
