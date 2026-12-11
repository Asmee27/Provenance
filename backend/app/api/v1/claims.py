import logging
from collections.abc import Sequence
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.api.v1.reports import parse_uploaded_report, parsed_report_to_response
from app.schemas.claim import ClaimExtractionRequest, ClaimExtractionResponse
from app.schemas.report import ReportSegmentSchema
from app.services.claim_extractor import ClaimExtractorService, MalformedLLMOutputError
from app.services.llm_provider import (
    LLMConfigurationError,
    LLMProviderError,
    get_llm_provider,
)

router = APIRouter(prefix="/claims", tags=["claims"])
logger = logging.getLogger(__name__)


def get_claim_extractor_service() -> ClaimExtractorService:
    """Provide a ClaimExtractorService backed by the configured LLM provider."""
    try:
        provider = get_llm_provider()
    except LLMConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ClaimExtractorService(llm_provider=provider)


async def _run_claim_extraction(
    *,
    extractor: ClaimExtractorService,
    filename: str | None,
    file_type: Literal["pdf", "docx"] | None,
    segments: Sequence[ReportSegmentSchema],
) -> ClaimExtractionResponse:
    try:
        claims = await extractor.extract_claims(segments)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except LLMConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (LLMProviderError, MalformedLLMOutputError) as exc:
        logger.warning("Claim extraction failed (%s): %s", type(exc).__name__, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return ClaimExtractionResponse(
        filename=filename,
        file_type=file_type,
        total_segments_processed=len(segments),
        total_claims=len(claims),
        provider=extractor.provider_name,
        model=extractor.model_name,
        claims=claims,
    )


@router.post(
    "/extract",
    response_model=ClaimExtractionResponse,
    status_code=status.HTTP_200_OK,
    summary="Extract atomic technical implementation claims from parsed report segments",
)
async def extract_claims_from_segments(
    payload: ClaimExtractionRequest,
    extractor: ClaimExtractorService = Depends(get_claim_extractor_service),
) -> ClaimExtractionResponse:
    """Extract verifiable technical claims from Phase 1 parsed report segments."""
    return await _run_claim_extraction(
        extractor=extractor,
        filename=payload.filename,
        file_type=payload.file_type,
        segments=payload.segments,
    )


@router.post(
    "/extract-from-report",
    response_model=ClaimExtractionResponse,
    status_code=status.HTTP_200_OK,
    summary="Upload a PDF/DOCX report and extract atomic technical implementation claims",
)
async def extract_claims_from_report_upload(
    file: UploadFile = File(...),
    extractor: ClaimExtractorService = Depends(get_claim_extractor_service),
) -> ClaimExtractionResponse:
    """Parse an uploaded PDF/DOCX report and extract verifiable technical claims."""
    parsed = await parse_uploaded_report(file)
    ingested = parsed_report_to_response(parsed)
    return await _run_claim_extraction(
        extractor=extractor,
        filename=ingested.filename,
        file_type=ingested.file_type,
        segments=ingested.segments,
    )
