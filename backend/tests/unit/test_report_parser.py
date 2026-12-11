import io
import zipfile

import pytest
from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.services.report_parser import (
    CorruptReportError,
    EmptyReportError,
    ReportTooLargeError,
    UnsupportedReportTypeError,
    parse_report,
)


def _build_pdf_bytes(page_texts: list[str | None], *, encrypt_password: str | None = None) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    resources = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )

    for text in page_texts:
        page = writer.add_blank_page(width=612, height=792)
        if text is not None:
            escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
            page[NameObject("/Resources")] = resources
            page[NameObject("/Contents")] = writer._add_object(stream)

    if encrypt_password is not None:
        writer.encrypt(encrypt_password)

    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _build_docx_bytes(paragraphs: list[str]) -> bytes:
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def test_parse_pdf_preserves_page_numbers_and_skips_blank_pages() -> None:
    pdf_bytes = _build_pdf_bytes(
        [
            "Chapter 1:   JWT\u00a0Authentication",
            None,
            "Chapter 2: PostgreSQL   pgvector",
        ]
    )

    parsed = parse_report(
        filename="../reports/Final_Report.PDF",
        content=pdf_bytes,
        content_type="application/pdf",
    )

    assert parsed.filename == "Final_Report.PDF"
    assert parsed.file_type == "pdf"
    assert parsed.page_count == 3
    assert parsed.paragraph_count is None
    assert len(parsed.segments) == 2

    assert parsed.segments[0].segment_index == 0
    assert parsed.segments[0].source_type == "pdf_page"
    assert parsed.segments[0].page_number == 1
    assert parsed.segments[0].paragraph_index is None
    assert parsed.segments[0].location_label == "page 1"
    assert parsed.segments[0].text == "Chapter 1: JWT Authentication"

    assert parsed.segments[1].segment_index == 1
    assert parsed.segments[1].page_number == 3
    assert parsed.segments[1].location_label == "page 3"
    assert parsed.segments[1].text == "Chapter 2: PostgreSQL pgvector"
    assert parsed.normalized_text == (
        "Chapter 1: JWT Authentication\n\nChapter 2: PostgreSQL pgvector"
    )


def test_parse_docx_preserves_paragraph_indices_and_skips_empty_paragraphs() -> None:
    docx_bytes = _build_docx_bytes(
        [
            "ProjectPulse   Architecture",
            "   ",
            "Uses\u00a0FastAPI and SQLAlchemy 2.0",
        ]
    )

    parsed = parse_report(
        filename="report.Docx",
        content=docx_bytes,
        content_type="application/octet-stream",
    )

    assert parsed.filename == "report.Docx"
    assert parsed.file_type == "docx"
    assert parsed.page_count is None
    assert parsed.paragraph_count == 3
    assert len(parsed.segments) == 2

    assert parsed.segments[0].source_type == "docx_paragraph"
    assert parsed.segments[0].paragraph_index == 0
    assert parsed.segments[0].page_number is None
    assert parsed.segments[0].location_label == "paragraph 0"
    assert parsed.segments[0].text == "ProjectPulse Architecture"

    assert parsed.segments[1].paragraph_index == 2
    assert parsed.segments[1].location_label == "paragraph 2"
    assert parsed.segments[1].text == "Uses FastAPI and SQLAlchemy 2.0"


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [
        (None, "application/pdf"),
        ("notes.txt", "text/plain"),
        ("legacy.doc", "application/msword"),
        ("no_extension", None),
        ("report.pdf", "text/plain"),
        ("report.docx", "application/json"),
    ],
)
def test_parse_report_rejects_unsupported_types(filename, content_type) -> None:
    with pytest.raises(UnsupportedReportTypeError):
        parse_report(
            filename=filename,
            content=b"%PDF-1.4 dummy",
            content_type=content_type,
        )


def test_parse_report_rejects_empty_and_oversized_files() -> None:
    with pytest.raises(EmptyReportError):
        parse_report(filename="empty.pdf", content=b"", content_type="application/pdf")

    pdf_bytes = _build_pdf_bytes(["Some text"])
    with pytest.raises(ReportTooLargeError):
        parse_report(
            filename="big.pdf",
            content=pdf_bytes,
            content_type="application/pdf",
            max_size_bytes=len(pdf_bytes) - 1,
        )


def test_parse_report_rejects_blank_pdf_and_blank_docx() -> None:
    blank_pdf = _build_pdf_bytes([None, ""])
    with pytest.raises(EmptyReportError):
        parse_report(filename="blank.pdf", content=blank_pdf)

    blank_docx = _build_docx_bytes(["", "   \t  "])
    with pytest.raises(EmptyReportError):
        parse_report(filename="blank.docx", content=blank_docx)


def test_parse_report_rejects_corrupt_disguised_and_encrypted_files() -> None:
    with pytest.raises(CorruptReportError):
        parse_report(filename="fake.pdf", content=b"plain text disguised as pdf")

    with pytest.raises(CorruptReportError):
        parse_report(filename="broken.pdf", content=b"%PDF-1.7\nbroken stream bytes")

    encrypted_pdf = _build_pdf_bytes(["Secret report"], encrypt_password="password123")
    with pytest.raises(CorruptReportError):
        parse_report(filename="locked.pdf", content=encrypted_pdf)

    with pytest.raises(CorruptReportError):
        parse_report(filename="fake.docx", content=b"not a zip file")

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("hello.txt", "not a docx archive")
    with pytest.raises(CorruptReportError):
        parse_report(filename="wrong_zip.docx", content=zip_buf.getvalue())
