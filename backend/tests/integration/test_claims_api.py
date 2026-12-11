import io
import json

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.api.v1.claims import get_claim_extractor_service
from app.config import settings
from app.main import app
from app.services.claim_extractor import ClaimExtractorService
from app.services.llm_provider import BaseLLMProvider, LLMProviderError

client = TestClient(app)


class StubLLMProvider(BaseLLMProvider):
    def __init__(self, response_text: str | Exception) -> None:
        self.provider_name = "mock"
        self.model_name = "mock-extractor"
        self._response_text = response_text

    async def generate_json(self, *, system_prompt: str, user_prompt: str) -> str:
        if isinstance(self._response_text, Exception):
            raise self._response_text
        return self._response_text


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _make_docx(paragraphs: list[str]) -> bytes:
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_extract_claims_from_segments_success() -> None:
    llm_json = json.dumps(
        {
            "claims": [
                {
                    "segment_index": 0,
                    "claim_text": "The backend implements JWT authentication.",
                    "category": "authentication",
                    "technologies": ["JWT"],
                    "supporting_text": "implements JWT authentication",
                },
                {
                    "segment_index": 0,
                    "claim_text": "The backend exposes REST APIs using FastAPI.",
                    "category": "framework",
                    "technologies": ["FastAPI"],
                    "supporting_text": "exposes REST APIs using FastAPI",
                },
            ]
        }
    )
    app.dependency_overrides[get_claim_extractor_service] = lambda: ClaimExtractorService(
        llm_provider=StubLLMProvider(llm_json)
    )

    response = client.post(
        "/api/v1/claims/extract",
        json={
            "filename": "report.pdf",
            "file_type": "pdf",
            "segments": [
                {
                    "segment_index": 0,
                    "source_type": "pdf_page",
                    "page_number": 3,
                    "paragraph_index": None,
                    "location_label": "page 3",
                    "text": "Our system implements JWT authentication and exposes REST APIs using FastAPI.",
                    "char_count": 77,
                }
            ],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "report.pdf"
    assert body["file_type"] == "pdf"
    assert body["total_segments_processed"] == 1
    assert body["total_claims"] == 2
    assert body["provider"] == "mock"
    assert body["model"] == "mock-extractor"
    assert body["claims"][0]["category"] == "authentication"
    assert body["claims"][0]["source"]["page_number"] == 3
    assert body["claims"][0]["source"]["source_text"] == "implements JWT authentication"
    assert body["claims"][1]["category"] == "framework"


def test_extract_claims_from_report_upload_success() -> None:
    docx_bytes = _make_docx(["", "Uses PostgreSQL with pgvector for semantic retrieval."])
    llm_json = json.dumps(
        {
            "claims": [
                {
                    "segment_index": 0,
                    "claim_text": "The application uses PostgreSQL with pgvector for semantic retrieval.",
                    "category": "database",
                    "technologies": ["PostgreSQL", "pgvector"],
                    "supporting_text": "Uses PostgreSQL with pgvector for semantic retrieval.",
                }
            ]
        }
    )
    app.dependency_overrides[get_claim_extractor_service] = lambda: ClaimExtractorService(
        llm_provider=StubLLMProvider(llm_json)
    )

    response = client.post(
        "/api/v1/claims/extract-from-report",
        files={
            "file": (
                "report.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "report.docx"
    assert body["file_type"] == "docx"
    assert body["total_claims"] == 1
    assert body["claims"][0]["source"]["source_type"] == "docx_paragraph"
    assert body["claims"][0]["source"]["paragraph_index"] == 1
    assert body["claims"][0]["source"]["location_label"] == "paragraph 1"


def test_extract_claims_returns_503_when_api_key_missing(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "llm_api_key", None)
    monkeypatch.setattr(settings, "llm_base_url", None)

    response = client.post(
        "/api/v1/claims/extract",
        json={
            "segments": [
                {
                    "segment_index": 0,
                    "source_type": "pdf_page",
                    "page_number": 1,
                    "paragraph_index": None,
                    "location_label": "page 1",
                    "text": "Uses FastAPI.",
                    "char_count": 13,
                }
            ]
        },
    )

    assert response.status_code == 503
    assert "LLM_API_KEY" in response.json()["detail"]


def test_extract_claims_handles_upstream_errors_and_malformed_json() -> None:
    app.dependency_overrides[get_claim_extractor_service] = lambda: ClaimExtractorService(
        llm_provider=StubLLMProvider(LLMProviderError("openai returned HTTP 502."))
    )
    upstream_resp = client.post(
        "/api/v1/claims/extract",
        json={
            "segments": [
                {
                    "segment_index": 0,
                    "source_type": "pdf_page",
                    "page_number": 1,
                    "paragraph_index": None,
                    "location_label": "page 1",
                    "text": "Uses FastAPI.",
                    "char_count": 13,
                }
            ]
        },
    )
    assert upstream_resp.status_code == 502

    app.dependency_overrides[get_claim_extractor_service] = lambda: ClaimExtractorService(
        llm_provider=StubLLMProvider("{malformed json")
    )
    malformed_resp = client.post(
        "/api/v1/claims/extract",
        json={
            "segments": [
                {
                    "segment_index": 0,
                    "source_type": "pdf_page",
                    "page_number": 1,
                    "paragraph_index": None,
                    "location_label": "page 1",
                    "text": "Uses FastAPI.",
                    "char_count": 13,
                }
            ]
        },
    )
    assert malformed_resp.status_code == 502


def test_extract_claims_from_report_rejects_invalid_upload() -> None:
    app.dependency_overrides[get_claim_extractor_service] = lambda: ClaimExtractorService(
        llm_provider=StubLLMProvider('{"claims": []}')
    )
    response = client.post(
        "/api/v1/claims/extract-from-report",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )

    assert response.status_code == 415


def test_extract_claims_rejects_empty_segments_list() -> None:
    app.dependency_overrides[get_claim_extractor_service] = lambda: ClaimExtractorService(
        llm_provider=StubLLMProvider('{"claims": []}')
    )
    response = client.post(
        "/api/v1/claims/extract",
        json={"segments": []},
    )

    assert response.status_code == 422
