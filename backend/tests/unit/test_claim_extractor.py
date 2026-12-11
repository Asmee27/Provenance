import json

import pytest
from pydantic import ValidationError

from app.schemas.claim import ClaimCategory, ClaimSourceSchema
from app.schemas.report import ReportSegmentSchema
from app.services.claim_extractor import ClaimExtractorService, MalformedLLMOutputError
from app.services.llm_provider import BaseLLMProvider


class FakeLLMProvider(BaseLLMProvider):
    def __init__(self, responses: list[str]) -> None:
        self.provider_name = "mock"
        self.model_name = "mock-model"
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    async def generate_json(self, *, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return self._responses.pop(0)


def _pdf_segment(segment_index: int, page_number: int, text: str) -> ReportSegmentSchema:
    return ReportSegmentSchema(
        segment_index=segment_index,
        source_type="pdf_page",
        page_number=page_number,
        paragraph_index=None,
        location_label=f"page {page_number}",
        text=text,
        char_count=len(text),
    )


def _docx_segment(
    segment_index: int, paragraph_index: int, text: str
) -> ReportSegmentSchema:
    return ReportSegmentSchema(
        segment_index=segment_index,
        source_type="docx_paragraph",
        page_number=None,
        paragraph_index=paragraph_index,
        location_label=f"paragraph {paragraph_index}",
        text=text,
        char_count=len(text),
    )


@pytest.mark.anyio
async def test_extract_atomic_claims_and_preserve_pdf_docx_traceability() -> None:
    segments = [
        _pdf_segment(
            0,
            2,
            "The backend uses FastAPI for REST endpoints and implements JWT authentication.",
        ),
        _docx_segment(
            1,
            4,
            "We persist user and submission records in PostgreSQL using SQLAlchemy 2.0.",
        ),
    ]
    llm_payload = {
        "claims": [
            {
                "segment_index": 0,
                "claim_text": "The backend uses FastAPI for REST endpoints.",
                "category": "framework",
                "technologies": ["FastAPI", "fastapi", "REST"],
                "supporting_text": "The backend uses FastAPI for REST endpoints",
            },
            {
                "segment_index": 0,
                "claim_text": "The backend implements JWT authentication.",
                "category": "authentication",
                "technologies": ["JWT"],
                "supporting_text": "implements JWT authentication.",
            },
            {
                "segment_index": 1,
                "claim_text": "The application stores user and submission records in PostgreSQL using SQLAlchemy 2.0.",
                "category": "database",
                "technologies": ["PostgreSQL", "SQLAlchemy"],
                "supporting_text": "We persist user and submission records in PostgreSQL using SQLAlchemy 2.0.",
            },
        ]
    }
    provider = FakeLLMProvider([f"```json\n{json.dumps(llm_payload)}\n```"])
    service = ClaimExtractorService(llm_provider=provider)

    claims = await service.extract_claims(segments)

    assert len(claims) == 3
    assert claims[0].claim_index == 0
    assert claims[0].category == ClaimCategory.FRAMEWORK
    assert claims[0].technologies == ["FastAPI", "REST"]
    assert claims[0].source.source_type == "pdf_page"
    assert claims[0].source.page_number == 2
    assert claims[0].source.paragraph_index is None
    assert claims[0].source.location_label == "page 2"
    assert claims[0].source.source_text == "The backend uses FastAPI for REST endpoints"

    assert claims[1].category == ClaimCategory.AUTHENTICATION
    assert claims[1].source.segment_index == 0

    assert claims[2].category == ClaimCategory.DATABASE
    assert claims[2].source.source_type == "docx_paragraph"
    assert claims[2].source.paragraph_index == 4
    assert claims[2].source.page_number is None
    assert claims[2].source.location_label == "paragraph 4"


@pytest.mark.anyio
async def test_extract_claims_batches_segments_and_deduplicates() -> None:
    segments = [
        _pdf_segment(0, 1, "Uses pytest for unit testing."),
        _pdf_segment(1, 2, "Uses pytest for API testing."),
        _pdf_segment(2, 3, "Future work includes adding GraphQL support."),
    ]
    batch_1 = json.dumps(
        {
            "claims": [
                {
                    "segment_index": 0,
                    "claim_text": "The project uses pytest for unit testing.",
                    "category": "testing",
                    "technologies": ["pytest"],
                    "supporting_text": "Uses pytest for unit testing.",
                },
                {
                    "segment_index": 0,
                    "claim_text": "The project uses pytest for unit testing.",
                    "category": "testing",
                    "technologies": ["pytest"],
                    "supporting_text": "Uses pytest for unit testing.",
                },
            ]
        }
    )
    batch_2 = json.dumps({"claims": []})

    provider = FakeLLMProvider([batch_1, batch_2])
    service = ClaimExtractorService(llm_provider=provider, max_segments_per_batch=2)

    claims = await service.extract_claims(segments)

    assert len(provider.calls) == 2
    assert len(claims) == 1
    assert claims[0].category == ClaimCategory.TESTING


@pytest.mark.anyio
async def test_extract_claims_falls_back_to_segment_text_when_supporting_text_differs() -> None:
    segments = [_pdf_segment(0, 1, "Implemented Python AST analyzer for endpoint discovery.")]
    payload = json.dumps(
        {
            "claims": [
                {
                    "segment_index": 0,
                    "claim_text": "The system implements a Python AST analyzer for endpoint discovery.",
                    "category": "algorithm",
                    "technologies": ["Python", "AST"],
                    "supporting_text": "Paraphrased quote not verbatim in segment",
                }
            ]
        }
    )
    service = ClaimExtractorService(llm_provider=FakeLLMProvider([payload]))

    claims = await service.extract_claims(segments)

    assert len(claims) == 1
    assert claims[0].source.source_text == "Implemented Python AST analyzer for endpoint discovery."


@pytest.mark.anyio
async def test_extract_claims_normalizes_category_case_and_null_technologies() -> None:
    segments = [_pdf_segment(0, 1, "Uses PostgreSQL database.")]
    payload = json.dumps(
        {
            "claims": [
                {
                    "segment_index": 0,
                    "claim_text": "Uses PostgreSQL database.",
                    "category": " Database ",
                    "technologies": None,
                    "supporting_text": "Uses PostgreSQL database.",
                }
            ]
        }
    )
    service = ClaimExtractorService(llm_provider=FakeLLMProvider([payload]))

    claims = await service.extract_claims(segments)

    assert len(claims) == 1
    assert claims[0].category == ClaimCategory.DATABASE
    assert claims[0].technologies == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "bad_output",
    [
        "",
        "not json at all",
        '{"items": []}',
        json.dumps(
            {
                "claims": [
                    {
                        "segment_index": 0,
                        "claim_text": "Uses Redis.",
                        "category": "invalid_category",
                        "technologies": ["Redis"],
                        "supporting_text": "Uses Redis.",
                    }
                ]
            }
        ),
        json.dumps(
            {
                "claims": [
                    {
                        "segment_index": 99,
                        "claim_text": "Uses Redis.",
                        "category": "technology",
                        "technologies": ["Redis"],
                        "supporting_text": "Uses Redis.",
                    }
                ]
            }
        ),
        json.dumps(
            {
                "claims": [
                    {
                        "segment_index": 0,
                        "claim_text": "Uses Redis.",
                        "category": "technology",
                        "technologies": ["Redis"],
                        "supporting_text": "",
                    }
                ]
            }
        ),
    ],
)
async def test_extract_claims_rejects_malformed_llm_outputs(bad_output: str) -> None:
    segments = [_pdf_segment(0, 1, "Uses Redis for background tasks.")]
    service = ClaimExtractorService(llm_provider=FakeLLMProvider([bad_output]))

    with pytest.raises(MalformedLLMOutputError):
        await service.extract_claims(segments)


def test_claim_source_schema_enforces_location_consistency() -> None:
    with pytest.raises(ValidationError):
        ClaimSourceSchema(
            source_type="pdf_page",
            segment_index=0,
            page_number=None,
            paragraph_index=0,
            location_label="page 1",
            source_text="text",
        )

    with pytest.raises(ValidationError):
        ClaimSourceSchema(
            source_type="docx_paragraph",
            segment_index=0,
            page_number=1,
            paragraph_index=None,
            location_label="paragraph 0",
            source_text="text",
        )


@pytest.mark.anyio
async def test_extract_claims_bisects_batch_on_truncated_output() -> None:
    segments = [
        _pdf_segment(0, 1, "Uses FastAPI."),
        _pdf_segment(1, 2, "Uses PostgreSQL."),
    ]
    truncated_batch = '{"claims": [{"segment_index": 0, "claim_text": "unterminated'
    left_ok = json.dumps(
        {
            "claims": [
                {
                    "segment_index": 0,
                    "claim_text": "Uses FastAPI.",
                    "category": "framework",
                    "technologies": ["FastAPI"],
                    "supporting_text": "Uses FastAPI.",
                }
            ]
        }
    )
    right_ok = json.dumps(
        {
            "claims": [
                {
                    "segment_index": 1,
                    "claim_text": "Uses PostgreSQL.",
                    "category": "database",
                    "technologies": ["PostgreSQL"],
                    "supporting_text": "Uses PostgreSQL.",
                }
            ]
        }
    )

    provider = FakeLLMProvider([truncated_batch, left_ok, right_ok])
    service = ClaimExtractorService(llm_provider=provider)

    claims = await service.extract_claims(segments)

    assert len(provider.calls) == 3
    assert [c.claim_text for c in claims] == ["Uses FastAPI.", "Uses PostgreSQL."]
