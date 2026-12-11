import json
import re
from collections.abc import Sequence

from pydantic import ValidationError

from app.schemas.claim import (
    ClaimSourceSchema,
    ExtractedClaimSchema,
    LLMClaimExtractionBatch,
)
from app.schemas.report import ReportSegmentSchema
from app.services.llm_provider import BaseLLMProvider, LLMError, OutputTruncatedError
from app.utils.text_normalization import normalize_text

_CODE_FENCE_RE = re.compile(
    r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$",
    re.DOTALL | re.IGNORECASE,
)

CLAIM_EXTRACTION_SYSTEM_PROMPT = """You are an expert technical auditor extracting verifiable software implementation claims from academic project reports.

Rules:
1. Extract ONLY concrete, verifiable technical implementation claims describing what the software actually implements.
2. Focus strictly on:
   - technology (languages, runtimes, tools, queues, protocols)
   - framework (web frameworks, ORMs, UI libraries)
   - api (REST/GraphQL endpoints, request/response handling, integrations)
   - database (databases, schemas, pgvector, indexing, migrations)
   - authentication (JWT, OAuth, RBAC, password hashing, session auth)
   - algorithm (AST analysis, parsing, retrieval, ranking, ML pipelines)
   - feature (implemented functional capabilities)
   - testing (unit/integration tests, test frameworks, mocking)
3. Split compound statements into individual atomic claims without changing original meaning.
   Example: "The backend uses FastAPI and stores embeddings in PostgreSQL with pgvector."
   -> Claim 1: "The backend uses FastAPI." (category: "framework")
   -> Claim 2: "The backend stores embeddings in PostgreSQL with pgvector." (category: "database")
4. EXCLUDE generic statements, project goals/objectives, motivations, problem statements, literature reviews, future work/planned enhancements, and non-technical descriptions.
5. Every claim MUST reference the exact `segment_index` from the input and include `supporting_text` copied verbatim from that segment.
6. Return ONLY valid JSON matching:
{
  "claims": [
    {
      "segment_index": 0,
      "claim_text": "Single atomic verifiable technical claim.",
      "category": "technology|framework|api|database|authentication|algorithm|feature|testing",
      "technologies": ["Tech1"],
      "supporting_text": "Exact supporting excerpt from the segment."
    }
  ]
}
If a batch contains no verifiable technical implementation claims, return {"claims": []}."""


class MalformedLLMOutputError(LLMError):
    """Raised when an LLM returns invalid JSON, unknown references, or schema mismatches."""


def _strip_code_fences(raw_text: str) -> str:
    stripped = raw_text.strip()
    match = _CODE_FENCE_RE.match(stripped)
    if match:
        return match.group(1).strip()
    return stripped


def _deduplicate_technologies(technologies: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in technologies:
        cleaned = normalize_text(item)
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def _chunk_segments(
    segments: Sequence[ReportSegmentSchema],
    *,
    max_segments_per_batch: int = 10,
    max_chars_per_batch: int = 12000,
) -> list[list[ReportSegmentSchema]]:
    batches: list[list[ReportSegmentSchema]] = []
    current_batch: list[ReportSegmentSchema] = []
    current_chars = 0

    for segment in segments:
        seg_len = len(segment.text)
        if current_batch and (
            len(current_batch) >= max_segments_per_batch
            or current_chars + seg_len > max_chars_per_batch
        ):
            batches.append(current_batch)
            current_batch = []
            current_chars = 0

        current_batch.append(segment)
        current_chars += seg_len

    if current_batch:
        batches.append(current_batch)

    return batches


def _build_user_prompt(batch: Sequence[ReportSegmentSchema]) -> str:
    payload = [
        {
            "segment_index": seg.segment_index,
            "location": seg.location_label,
            "text": seg.text,
        }
        for seg in batch
    ]
    return (
        "Extract all atomic, verifiable technical implementation claims from the following "
        "report segments:\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )


def _parse_llm_batch_response(
    raw_response: str,
    segment_map: dict[int, ReportSegmentSchema],
) -> list[tuple[ReportSegmentSchema, str, str, list[str], str]]:
    if not raw_response or not raw_response.strip():
        raise MalformedLLMOutputError("LLM returned an empty response.")

    cleaned_json = _strip_code_fences(raw_response)
    try:
        parsed_json = json.loads(cleaned_json)
    except json.JSONDecodeError as exc:
        raise MalformedLLMOutputError(f"LLM returned invalid JSON: {exc.msg}") from exc

    if not isinstance(parsed_json, dict) or "claims" not in parsed_json:
        raise MalformedLLMOutputError(
            "LLM JSON output must be an object containing a 'claims' list."
        )

    try:
        validated = LLMClaimExtractionBatch.model_validate(parsed_json)
    except ValidationError as exc:
        raise MalformedLLMOutputError(
            f"LLM JSON output failed schema validation: {exc}"
        ) from exc

    results: list[tuple[ReportSegmentSchema, str, str, list[str], str]] = []
    for item in validated.claims:
        segment = segment_map.get(item.segment_index)
        if segment is None:
            raise MalformedLLMOutputError(
                f"LLM referenced unknown segment_index {item.segment_index}."
            )

        claim_text = normalize_text(item.claim_text)
        if not claim_text:
            raise MalformedLLMOutputError("LLM returned an empty claim_text.")

        supporting_norm = normalize_text(item.supporting_text)
        if supporting_norm and supporting_norm.lower() in segment.text.lower():
            source_text = supporting_norm
        else:
            source_text = segment.text

        technologies = _deduplicate_technologies(item.technologies)
        results.append(
            (segment, claim_text, item.category.value, technologies, source_text)
        )

    return results


class ClaimExtractorService:
    """Extracts structured, source-traceable technical claims from report segments."""

    def __init__(
        self,
        llm_provider: BaseLLMProvider,
        *,
        max_segments_per_batch: int = 30,
        max_chars_per_batch: int = 8000,
    ) -> None:
        self._llm_provider = llm_provider
        self._max_segments_per_batch = max_segments_per_batch
        self._max_chars_per_batch = max_chars_per_batch

    @property
    def provider_name(self) -> str:
        return self._llm_provider.provider_name

    @property
    def model_name(self) -> str:
        return self._llm_provider.model_name

    async def _extract_batch_with_fallback(
        self,
        batch: Sequence[ReportSegmentSchema],
    ) -> list[tuple[ReportSegmentSchema, str, str, list[str], str]]:
        segment_map = {seg.segment_index: seg for seg in batch}
        try:
            raw_response = await self._llm_provider.generate_json(
                system_prompt=CLAIM_EXTRACTION_SYSTEM_PROMPT,
                user_prompt=_build_user_prompt(batch),
            )
            return _parse_llm_batch_response(raw_response, segment_map)
        except (MalformedLLMOutputError, OutputTruncatedError):
            if len(batch) <= 1:
                raise
            mid = len(batch) // 2
            left = await self._extract_batch_with_fallback(batch[:mid])
            right = await self._extract_batch_with_fallback(batch[mid:])
            return [*left, *right]

    async def extract_claims(
        self,
        segments: Sequence[ReportSegmentSchema],
    ) -> list[ExtractedClaimSchema]:
        """Extract and validate atomic technical claims while preserving source traceability."""
        non_empty_segments = [
            seg for seg in segments if normalize_text(seg.text)
        ]
        if not non_empty_segments:
            raise ValueError("At least one non-empty report segment is required.")

        batches = _chunk_segments(
            non_empty_segments,
            max_segments_per_batch=self._max_segments_per_batch,
            max_chars_per_batch=self._max_chars_per_batch,
        )

        extracted: list[ExtractedClaimSchema] = []
        seen_keys: set[tuple[int, str]] = set()

        for batch in batches:
            batch_items = await self._extract_batch_with_fallback(batch)

            for segment, claim_text, category, technologies, source_text in batch_items:
                dedup_key = (segment.segment_index, claim_text.lower())
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)

                extracted.append(
                    ExtractedClaimSchema(
                        claim_index=len(extracted),
                        claim_text=claim_text,
                        category=category,
                        technologies=technologies,
                        is_atomic=True,
                        source=ClaimSourceSchema(
                            source_type=segment.source_type,
                            segment_index=segment.segment_index,
                            page_number=segment.page_number,
                            paragraph_index=segment.paragraph_index,
                            location_label=segment.location_label,
                            source_text=source_text,
                        ),
                    )
                )

        return extracted
