import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile, is_zipfile

from docx import Document
from docx.opc.exceptions import OpcError
from lxml import etree
from pypdf import PdfReader
from pypdf.errors import EmptyFileError, PyPdfError

from app.utils.text_normalization import normalize_text

ReportFileType = Literal["pdf", "docx"]
SegmentSourceType = Literal["pdf_page", "docx_paragraph"]

DEFAULT_MAX_REPORT_SIZE_BYTES = 10 * 1024 * 1024

_EXTENSION_TO_TYPE: dict[str, ReportFileType] = {
    ".pdf": "pdf",
    ".docx": "docx",
}

_ALLOWED_MIME_TYPES: dict[ReportFileType, set[str]] = {
    "pdf": {"application/pdf", "application/x-pdf"},
    "docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    },
}

_GENERIC_MIME_TYPES = {"application/octet-stream", ""}


class ReportIngestionError(Exception):
    """Base error raised when validating or parsing an uploaded report."""


class UnsupportedReportTypeError(ReportIngestionError):
    """Raised when the uploaded file extension or MIME type is unsupported."""


class ReportTooLargeError(ReportIngestionError):
    """Raised when the uploaded file exceeds the configured size limit."""


class EmptyReportError(ReportIngestionError):
    """Raised when the uploaded file is empty or contains no extractable text."""


class CorruptReportError(ReportIngestionError):
    """Raised when the uploaded file is malformed, encrypted, or unreadable."""


@dataclass(frozen=True)
class ExtractedSegment:
    """Single normalized text unit mapped back to its document source location."""

    segment_index: int
    source_type: SegmentSourceType
    page_number: int | None
    paragraph_index: int | None
    text: str
    char_count: int

    @property
    def location_label(self) -> str:
        """Human-readable source location label."""
        if self.page_number is not None:
            return f"page {self.page_number}"
        return f"paragraph {self.paragraph_index}"


@dataclass(frozen=True)
class ParsedReport:
    """Validated and parsed report payload produced by the ingestion service."""

    filename: str
    file_type: ReportFileType
    size_bytes: int
    sha256: str
    page_count: int | None
    paragraph_count: int | None
    normalized_text: str
    segments: list[ExtractedSegment]


def _validate_file_metadata(
    filename: str | None,
    content_type: str | None,
) -> tuple[str, ReportFileType]:
    if not filename or not filename.strip():
        raise UnsupportedReportTypeError("Uploaded file must have a valid filename.")

    safe_name = Path(filename.strip()).name
    extension = Path(safe_name).suffix.lower()
    file_type = _EXTENSION_TO_TYPE.get(extension)
    if file_type is None:
        raise UnsupportedReportTypeError(
            f"Unsupported file extension '{extension or 'none'}'. Only PDF and DOCX files are supported."
        )

    if content_type is not None:
        normalized_mime = content_type.split(";")[0].strip().lower()
        if (
            normalized_mime not in _GENERIC_MIME_TYPES
            and normalized_mime not in _ALLOWED_MIME_TYPES[file_type]
        ):
            raise UnsupportedReportTypeError(
                f"Content type '{normalized_mime}' is not valid for a {file_type.upper()} file."
            )

    return safe_name, file_type


def _validate_size_and_signature(
    content: bytes,
    file_type: ReportFileType,
    max_size_bytes: int,
) -> None:
    size_bytes = len(content)
    if size_bytes == 0:
        raise EmptyReportError("Uploaded file is empty (0 bytes).")
    if size_bytes > max_size_bytes:
        raise ReportTooLargeError(
            f"Uploaded file exceeds the maximum allowed size of {max_size_bytes} bytes."
        )

    if file_type == "pdf" and b"%PDF-" not in content[:1024]:
        raise CorruptReportError("File content does not match a valid PDF signature.")
    if file_type == "docx" and not is_zipfile(io.BytesIO(content)):
        raise CorruptReportError("File content does not match a valid DOCX archive.")


def _parse_pdf_bytes(content: bytes) -> tuple[int, list[ExtractedSegment]]:
    try:
        reader = PdfReader(io.BytesIO(content), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise CorruptReportError("Encrypted or password-protected PDF files are not supported.")

        page_count = len(reader.pages)
        if page_count == 0:
            raise EmptyReportError("PDF document contains no pages.")

        segments: list[ExtractedSegment] = []
        for page_number, page in enumerate(reader.pages, start=1):
            raw_text = page.extract_text() or ""
            normalized = normalize_text(raw_text)
            if not normalized:
                continue

            segments.append(
                ExtractedSegment(
                    segment_index=len(segments),
                    source_type="pdf_page",
                    page_number=page_number,
                    paragraph_index=None,
                    text=normalized,
                    char_count=len(normalized),
                )
            )
    except EmptyFileError as exc:
        raise EmptyReportError("PDF file is empty.") from exc
    except (PyPdfError, ValueError, KeyError, IndexError, OSError) as exc:
        raise CorruptReportError(f"Unable to parse PDF document: {exc}") from exc

    if not segments:
        raise EmptyReportError(
            "No extractable text found in PDF. Blank or image-only scanned PDFs are not supported."
        )

    return page_count, segments


def _parse_docx_bytes(content: bytes) -> tuple[int, list[ExtractedSegment]]:
    try:
        document = Document(io.BytesIO(content))
        paragraph_count = len(document.paragraphs)

        segments: list[ExtractedSegment] = []
        for paragraph_index, paragraph in enumerate(document.paragraphs):
            normalized = normalize_text(paragraph.text)
            if not normalized:
                continue

            segments.append(
                ExtractedSegment(
                    segment_index=len(segments),
                    source_type="docx_paragraph",
                    page_number=None,
                    paragraph_index=paragraph_index,
                    text=normalized,
                    char_count=len(normalized),
                )
            )
    except (OpcError, BadZipFile, etree.XMLSyntaxError, KeyError, ValueError, OSError) as exc:
        raise CorruptReportError(f"Unable to parse DOCX document: {exc}") from exc

    if not segments:
        raise EmptyReportError("No extractable text found in DOCX document.")

    return paragraph_count, segments


def parse_report(
    *,
    filename: str | None,
    content: bytes,
    content_type: str | None = None,
    max_size_bytes: int = DEFAULT_MAX_REPORT_SIZE_BYTES,
) -> ParsedReport:
    """Validate and extract normalized text segments with source locations from a report."""
    safe_name, file_type = _validate_file_metadata(filename, content_type)
    _validate_size_and_signature(content, file_type, max_size_bytes)

    if file_type == "pdf":
        page_count, segments = _parse_pdf_bytes(content)
        paragraph_count = None
    else:
        paragraph_count, segments = _parse_docx_bytes(content)
        page_count = None

    normalized_text = "\n\n".join(segment.text for segment in segments)
    sha256 = hashlib.sha256(content).hexdigest()

    return ParsedReport(
        filename=safe_name,
        file_type=file_type,
        size_bytes=len(content),
        sha256=sha256,
        page_count=page_count,
        paragraph_count=paragraph_count,
        normalized_text=normalized_text,
        segments=segments,
    )
