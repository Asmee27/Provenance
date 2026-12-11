from fastapi import APIRouter, File, HTTPException, UploadFile, status

from app.config import settings
from app.schemas.report import (
    ReportIngestionResponse,
    ReportSegmentSchema,
    ReportSourceMetadataSchema,
)
from app.services.report_parser import (
    CorruptReportError,
    EmptyReportError,
    ParsedReport,
    ReportTooLargeError,
    UnsupportedReportTypeError,
    parse_report,
)

router = APIRouter(prefix="/reports", tags=["reports"])


async def parse_uploaded_report(file: UploadFile) -> ParsedReport:
    """Read, validate, and parse an uploaded PDF or DOCX report."""
    max_bytes = settings.max_report_size_bytes
    try:
        # Read at most max_bytes + 1 bytes so oversized payloads fail fast without exhausting memory.
        content = await file.read(max_bytes + 1)
    finally:
        await file.close()

    try:
        return parse_report(
            filename=file.filename,
            content=content,
            content_type=file.content_type,
            max_size_bytes=max_bytes,
        )
    except UnsupportedReportTypeError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc
    except ReportTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except EmptyReportError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except CorruptReportError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


def parsed_report_to_response(parsed: ParsedReport) -> ReportIngestionResponse:
    """Convert an internal ParsedReport dataclass into the public API response schema."""
    return ReportIngestionResponse(
        filename=parsed.filename,
        file_type=parsed.file_type,
        size_bytes=parsed.size_bytes,
        sha256=parsed.sha256,
        total_segments=len(parsed.segments),
        total_characters=len(parsed.normalized_text),
        source_metadata=ReportSourceMetadataSchema(
            page_count=parsed.page_count,
            paragraph_count=parsed.paragraph_count,
            non_empty_segments=len(parsed.segments),
        ),
        normalized_text=parsed.normalized_text,
        segments=[
            ReportSegmentSchema(
                segment_index=seg.segment_index,
                source_type=seg.source_type,
                page_number=seg.page_number,
                paragraph_index=seg.paragraph_index,
                location_label=seg.location_label,
                text=seg.text,
                char_count=seg.char_count,
            )
            for seg in parsed.segments
        ],
    )


@router.post(
    "/upload",
    response_model=ReportIngestionResponse,
    status_code=status.HTTP_200_OK,
    summary="Upload and extract text from a PDF or DOCX project report",
)
async def upload_report(
    file: UploadFile = File(...),
) -> ReportIngestionResponse:
    """Validate an uploaded PDF/DOCX report and return normalized text with source locations."""
    parsed = await parse_uploaded_report(file)
    return parsed_report_to_response(parsed)
