import io

from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.config import settings
from app.main import app

client = TestClient(app)


def _make_pdf(text: str | None) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    if text is not None:
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        font_ref = writer._add_object(font)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_docx(paragraphs: list[str]) -> bytes:
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_upload_pdf_report_success() -> None:
    pdf_bytes = _make_pdf("Implements JWT auth with FastAPI")

    response = client.post(
        "/api/v1/reports/upload",
        files={"file": ("project_report.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["filename"] == "project_report.pdf"
    assert payload["file_type"] == "pdf"
    assert payload["size_bytes"] == len(pdf_bytes)
    assert len(payload["sha256"]) == 64
    assert payload["total_segments"] == 1
    assert payload["source_metadata"] == {
        "page_count": 1,
        "paragraph_count": None,
        "non_empty_segments": 1,
    }
    assert payload["normalized_text"] == "Implements JWT auth with FastAPI"
    assert payload["segments"][0]["page_number"] == 1
    assert payload["segments"][0]["paragraph_index"] is None
    assert payload["segments"][0]["location_label"] == "page 1"


def test_upload_docx_report_success() -> None:
    docx_bytes = _make_docx(["", "Uses Redis background queue"])

    response = client.post(
        "/api/v1/reports/upload",
        files={
            "file": (
                "design.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["file_type"] == "docx"
    assert payload["source_metadata"] == {
        "page_count": None,
        "paragraph_count": 2,
        "non_empty_segments": 1,
    }
    assert payload["segments"][0]["paragraph_index"] == 1
    assert payload["segments"][0]["location_label"] == "paragraph 1"
    assert payload["segments"][0]["text"] == "Uses Redis background queue"


def test_upload_rejects_unsupported_file_type() -> None:
    response = client.post(
        "/api/v1/reports/upload",
        files={"file": ("readme.txt", b"hello", "text/plain")},
    )

    assert response.status_code == 415
    assert "Only PDF and DOCX" in response.json()["detail"]


def test_upload_rejects_empty_file_and_blank_pdf() -> None:
    empty_resp = client.post(
        "/api/v1/reports/upload",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty_resp.status_code == 400

    blank_pdf = _make_pdf(None)
    blank_resp = client.post(
        "/api/v1/reports/upload",
        files={"file": ("blank.pdf", blank_pdf, "application/pdf")},
    )
    assert blank_resp.status_code == 400


def test_upload_rejects_corrupt_files() -> None:
    bad_pdf = client.post(
        "/api/v1/reports/upload",
        files={"file": ("corrupt.pdf", b"%PDF-1.4\ninvalid-body", "application/pdf")},
    )
    assert bad_pdf.status_code == 422

    bad_docx = client.post(
        "/api/v1/reports/upload",
        files={
            "file": (
                "corrupt.docx",
                b"not-a-zip",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert bad_docx.status_code == 422


def test_upload_rejects_oversized_file(monkeypatch) -> None:
    monkeypatch.setattr(settings, "max_report_size_bytes", 50)
    pdf_bytes = _make_pdf("Larger than fifty bytes")

    response = client.post(
        "/api/v1/reports/upload",
        files={"file": ("large.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 413
    assert "maximum allowed size" in response.json()["detail"]
