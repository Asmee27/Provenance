import asyncio
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any

import httpx

from app.config import Settings, settings

_TRANSIENT_STATUS_CODES = {429, 502, 503, 504}


class LLMError(Exception):
    """Base exception for LLM provider configuration, transport, or output errors."""


class LLMConfigurationError(LLMError):
    """Raised when the configured LLM provider or credentials are invalid or missing."""


class LLMProviderError(LLMError):
    """Raised when an upstream LLM API request fails or returns an invalid envelope."""

    def __init__(self, message: str, *, is_transient: bool = False) -> None:
        super().__init__(message)
        self.is_transient = is_transient


class OutputTruncatedError(LLMProviderError):
    """Raised when the LLM stopped early because output exceeded max_tokens."""


class BaseLLMProvider(ABC):
    """Abstract interface for LLM providers returning raw JSON strings."""

    provider_name: str
    model_name: str

    @abstractmethod
    async def generate_json(self, *, system_prompt: str, user_prompt: str) -> str:
        """Send prompts to the LLM and return the raw text response."""


def _parse_fallback_models(raw: str | Sequence[str] | None, primary: str) -> list[str]:
    if not raw:
        return []
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    seen = {primary.strip()}
    result: list[str] = []
    for item in items:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _extract_upstream_error_message(response: httpx.Response) -> str | None:
    try:
        payload = response.json()
    except ValueError:
        return None

    if not isinstance(payload, dict):
        return None

    err = payload.get("error")
    if isinstance(err, dict):
        msg = err.get("message")
        if isinstance(msg, str) and msg.strip():
            return msg.strip()[:300]
    elif isinstance(err, str) and err.strip():
        return err.strip()[:300]

    detail = payload.get("detail") or payload.get("message")
    if isinstance(detail, str) and detail.strip():
        return detail.strip()[:300]
    return None


async def _post_json(
    *,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout_seconds: float,
    provider_label: str,
    transport: httpx.AsyncBaseTransport | None = None,
    max_retries: int = 3,
    retry_base_delay: float = 1.0,
) -> dict[str, Any]:
    async with httpx.AsyncClient(
        timeout=timeout_seconds,
        transport=transport,
    ) as client:
        for attempt in range(max_retries + 1):
            try:
                response = await client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException as exc:
                if attempt < max_retries:
                    await asyncio.sleep(retry_base_delay * (2**attempt))
                    continue
                raise LLMProviderError(
                    f"{provider_label} request timed out.",
                    is_transient=True,
                ) from exc
            except httpx.RequestError as exc:
                raise LLMProviderError(
                    f"{provider_label} connection error: {exc}",
                    is_transient=True,
                ) from exc

            is_transient_status = response.status_code in _TRANSIENT_STATUS_CODES
            if is_transient_status and attempt < max_retries:
                delay = retry_base_delay * (2**attempt)
                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After")
                    if retry_after and retry_after.isdigit():
                        delay = min(max(float(retry_after), delay), 15.0)
                await asyncio.sleep(delay)
                continue

            if response.status_code >= 400:
                detail = _extract_upstream_error_message(response)
                suffix = f": {detail}" if detail else "."
                raise LLMProviderError(
                    f"{provider_label} returned HTTP {response.status_code}{suffix}",
                    is_transient=is_transient_status,
                )
            break

    try:
        data = response.json()
    except ValueError as exc:
        raise LLMProviderError(f"{provider_label} returned non-JSON HTTP body.") from exc

    if not isinstance(data, dict):
        raise LLMProviderError(f"{provider_label} returned an unexpected response shape.")
    return data


class OpenAICompatibleLLMProvider(BaseLLMProvider):
    """LLM provider targeting OpenAI or any OpenAI-compatible chat completions API."""

    DEFAULT_BASE_URL = "https://api.openai.com/v1"

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None,
        base_url: str | None = None,
        timeout_seconds: float = 60.0,
        temperature: float = 0.0,
        max_tokens: int = 8192,
        provider_name: str = "openai",
        fallback_models: Sequence[str] | str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_retries: int = 3,
        retry_base_delay: float = 1.0,
    ) -> None:
        self.provider_name = provider_name
        self.model_name = model
        self._fallback_models = _parse_fallback_models(fallback_models, model)
        self._api_key = api_key.strip() if api_key else None
        self._custom_base_url = base_url.strip() if base_url and base_url.strip() else None
        self._base_url = (self._custom_base_url or self.DEFAULT_BASE_URL).rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._transport = transport
        self._max_retries = max_retries
        self._retry_base_delay = retry_base_delay

        if not self._api_key and not self._custom_base_url:
            raise LLMConfigurationError(
                "LLM_API_KEY must be configured when using the default OpenAI provider."
            )

    async def _request_model(
        self, *, model_name: str, system_prompt: str, user_prompt: str
    ) -> str:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        payload: dict[str, Any] = {
            "model": model_name,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        data = await _post_json(
            url=f"{self._base_url}/chat/completions",
            headers=headers,
            payload=payload,
            timeout_seconds=self._timeout_seconds,
            provider_label=self.provider_name,
            transport=self._transport,
            max_retries=self._max_retries,
            retry_base_delay=self._retry_base_delay,
        )

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(
                f"{self.provider_name} response missing choices[0].message.content."
            ) from exc

        if not isinstance(content, str) or not content.strip():
            raise LLMProviderError(f"{self.provider_name} returned empty message content.")
        return content

    async def generate_json(self, *, system_prompt: str, user_prompt: str) -> str:
        candidate_models = [self.model_name, *self._fallback_models]
        last_error: LLMProviderError | None = None

        for candidate_model in candidate_models:
            try:
                return await self._request_model(
                    model_name=candidate_model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                )
            except LLMProviderError as exc:
                last_error = exc
                if not exc.is_transient:
                    raise

        assert last_error is not None
        raise last_error


class GeminiLLMProvider(BaseLLMProvider):
    """LLM provider targeting the Google Gemini generateContent REST API."""

    DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None,
        base_url: str | None = None,
        timeout_seconds: float = 60.0,
        temperature: float = 0.0,
        max_tokens: int = 8192,
        fallback_models: Sequence[str] | str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_retries: int = 3,
        retry_base_delay: float = 1.0,
    ) -> None:
        self.provider_name = "gemini"
        self.model_name = model
        self._fallback_models = _parse_fallback_models(fallback_models, model)
        self._api_key = api_key.strip() if api_key else None
        self._base_url = (
            base_url.strip().rstrip("/")
            if base_url and base_url.strip()
            else self.DEFAULT_BASE_URL
        )
        self._timeout_seconds = timeout_seconds
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._transport = transport
        self._max_retries = max_retries
        self._retry_base_delay = retry_base_delay

        if not self._api_key:
            raise LLMConfigurationError(
                "LLM_API_KEY must be configured when using the Gemini provider."
            )

    async def _request_model(
        self, *, model_name: str, system_prompt: str, user_prompt: str
    ) -> str:
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key or "",
        }
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": self._temperature,
                "maxOutputTokens": self._max_tokens,
                "responseMimeType": "application/json",
            },
        }

        url = f"{self._base_url}/models/{model_name}:generateContent"
        data = await _post_json(
            url=url,
            headers=headers,
            payload=payload,
            timeout_seconds=self._timeout_seconds,
            provider_label=self.provider_name,
            transport=self._transport,
            max_retries=self._max_retries,
            retry_base_delay=self._retry_base_delay,
        )

        try:
            candidate = data["candidates"][0]
            finish_reason = candidate.get("finishReason")
            parts = candidate["content"]["parts"]
            text = "".join(
                part.get("text", "")
                for part in parts
                if isinstance(part, dict) and not part.get("thought")
            )
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(
                "gemini response missing candidates[0].content.parts."
            ) from exc

        if not text.strip() or finish_reason == "MAX_TOKENS":
            if finish_reason == "MAX_TOKENS":
                raise OutputTruncatedError(
                    "gemini output truncated after reaching LLM_MAX_TOKENS."
                )
            raise LLMProviderError("gemini returned empty candidate text.")
        return text

    async def generate_json(self, *, system_prompt: str, user_prompt: str) -> str:
        candidate_models = [self.model_name, *self._fallback_models]
        last_error: LLMProviderError | None = None

        for candidate_model in candidate_models:
            try:
                return await self._request_model(
                    model_name=candidate_model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                )
            except LLMProviderError as exc:
                last_error = exc
                if not exc.is_transient:
                    raise

        assert last_error is not None
        raise last_error


def get_llm_provider(app_settings: Settings | None = None) -> BaseLLMProvider:
    """Instantiate the configured LLM provider from application settings."""
    cfg = app_settings or settings
    provider_key = cfg.llm_provider.strip().lower()

    if provider_key in {"openai", "openai_compatible"}:
        return OpenAICompatibleLLMProvider(
            model=cfg.llm_model,
            api_key=cfg.llm_api_key,
            base_url=cfg.llm_base_url,
            timeout_seconds=cfg.llm_timeout_seconds,
            temperature=cfg.llm_temperature,
            max_tokens=cfg.llm_max_tokens,
            provider_name=provider_key,
            fallback_models=cfg.llm_fallback_models,
        )

    if provider_key in {"gemini", "google"}:
        return GeminiLLMProvider(
            model=cfg.llm_model,
            api_key=cfg.llm_api_key,
            base_url=cfg.llm_base_url,
            timeout_seconds=cfg.llm_timeout_seconds,
            temperature=cfg.llm_temperature,
            max_tokens=cfg.llm_max_tokens,
            fallback_models=cfg.llm_fallback_models,
        )

    raise LLMConfigurationError(
        f"Unsupported LLM_PROVIDER '{cfg.llm_provider}'. "
        "Supported providers: openai, openai_compatible, gemini."
    )
