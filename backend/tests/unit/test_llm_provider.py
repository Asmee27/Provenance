import json

import httpx
import pytest

from app.config import Settings
from app.services.llm_provider import (
    GeminiLLMProvider,
    LLMConfigurationError,
    LLMProviderError,
    OpenAICompatibleLLMProvider,
    get_llm_provider,
)


def test_get_llm_provider_selects_configured_backend() -> None:
    openai_cfg = Settings(
        _env_file=None,
        llm_provider="openai",
        llm_model="gpt-4o-mini",
        llm_api_key="test-openai-key",
    )
    provider = get_llm_provider(openai_cfg)
    assert isinstance(provider, OpenAICompatibleLLMProvider)
    assert provider.provider_name == "openai"
    assert provider.model_name == "gpt-4o-mini"

    gemini_cfg = Settings(
        _env_file=None,
        llm_provider="gemini",
        llm_model="gemini-2.0-flash",
        llm_api_key="test-gemini-key",
    )
    gemini_provider = get_llm_provider(gemini_cfg)
    assert isinstance(gemini_provider, GeminiLLMProvider)
    assert gemini_provider.provider_name == "gemini"


def test_get_llm_provider_validates_configuration() -> None:
    missing_key_cfg = Settings(_env_file=None, llm_provider="openai", llm_api_key=None)
    with pytest.raises(LLMConfigurationError, match="LLM_API_KEY"):
        get_llm_provider(missing_key_cfg)

    unsupported_cfg = Settings(
        _env_file=None,
        llm_provider="unknown_provider",
        llm_api_key="key",
    )
    with pytest.raises(LLMConfigurationError, match="Unsupported LLM_PROVIDER"):
        get_llm_provider(unsupported_cfg)

    custom_local_cfg = Settings(
        _env_file=None,
        llm_provider="openai_compatible",
        llm_base_url="http://localhost:11434/v1",
        llm_api_key=None,
    )
    local_provider = get_llm_provider(custom_local_cfg)
    assert isinstance(local_provider, OpenAICompatibleLLMProvider)


@pytest.mark.anyio
async def test_openai_provider_generate_json_and_error_handling() -> None:
    captured: dict[str, object] = {}

    def _success_handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"claims": []}'}}]},
        )

    provider = OpenAICompatibleLLMProvider(
        model="gpt-4o-mini",
        api_key="secret-test-key",
        transport=httpx.MockTransport(_success_handler),
    )
    raw = await provider.generate_json(system_prompt="sys", user_prompt="usr")

    assert raw == '{"claims": []}'
    assert captured["url"] == "https://api.openai.com/v1/chat/completions"
    assert captured["auth"] == "Bearer secret-test-key"
    assert captured["body"]["response_format"] == {"type": "json_object"}

    error_provider = OpenAICompatibleLLMProvider(
        model="gpt-4o-mini",
        api_key="secret-test-key",
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, json={"error": "boom"})),
    )
    with pytest.raises(LLMProviderError, match="HTTP 500"):
        await error_provider.generate_json(system_prompt="sys", user_prompt="usr")

    bad_envelope_provider = OpenAICompatibleLLMProvider(
        model="gpt-4o-mini",
        api_key="secret-test-key",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={"unexpected": {}})),
    )
    with pytest.raises(LLMProviderError, match="choices"):
        await bad_envelope_provider.generate_json(system_prompt="sys", user_prompt="usr")


@pytest.mark.anyio
async def test_gemini_provider_generate_json_and_error_handling() -> None:
    captured: dict[str, object] = {}

    def _success_handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["api_key_header"] = request.headers.get("x-goog-api-key")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": '{"claims": []}'}]}}]},
        )

    provider = GeminiLLMProvider(
        model="gemini-2.0-flash",
        api_key="gemini-test-key",
        transport=httpx.MockTransport(_success_handler),
    )
    raw = await provider.generate_json(system_prompt="sys", user_prompt="usr")

    assert raw == '{"claims": []}'
    assert "gemini-test-key" not in str(captured["url"])
    assert captured["api_key_header"] == "gemini-test-key"
    assert captured["body"]["generationConfig"]["responseMimeType"] == "application/json"

    timeout_provider = GeminiLLMProvider(
        model="gemini-3.5-flash-lite",
        api_key="gemini-test-key",
        max_retries=0,
        transport=httpx.MockTransport(
            lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("timeout", request=req))
        ),
    )
    with pytest.raises(LLMProviderError, match="timed out"):
        await timeout_provider.generate_json(system_prompt="sys", user_prompt="usr")


@pytest.mark.anyio
async def test_gemini_provider_retries_transient_503_and_skips_thought_parts() -> None:
    attempts = 0

    def _retry_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                503,
                json={"error": {"code": 503, "message": "Temporary high demand"}},
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "internal thought", "thought": True},
                                {"text": '{"claims": []}'},
                            ]
                        }
                    }
                ]
            },
        )

    retrying_provider = GeminiLLMProvider(
        model="gemini-3.5-flash-lite",
        api_key="gemini-test-key",
        max_retries=1,
        retry_base_delay=0.0,
        transport=httpx.MockTransport(_retry_handler),
    )
    raw = await retrying_provider.generate_json(system_prompt="sys", user_prompt="usr")
    assert raw == '{"claims": []}'
    assert attempts == 2

    failing_provider = GeminiLLMProvider(
        model="gemini-3.8-flash",
        api_key="gemini-test-key",
        max_retries=0,
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                503,
                json={"error": {"code": 503, "message": "Model under high demand"}},
            )
        ),
    )
    with pytest.raises(LLMProviderError, match="Model under high demand"):
        await failing_provider.generate_json(system_prompt="sys", user_prompt="usr")


@pytest.mark.anyio
async def test_gemini_provider_uses_fallback_model_on_transient_503() -> None:
    requested_paths: list[str] = []

    def _fallback_handler(request: httpx.Request) -> httpx.Response:
        requested_paths.append(request.url.path)
        if "gemini-3.5-flash-lite" in request.url.path:
            return httpx.Response(
                503,
                json={"error": {"code": 503, "message": "Overloaded"}},
            )
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": '{"claims": []}'}]}}]},
        )

    provider = GeminiLLMProvider(
        model="gemini-3.5-flash-lite",
        fallback_models=["gemini-3.1-flash-lite"],
        api_key="gemini-test-key",
        max_retries=0,
        transport=httpx.MockTransport(_fallback_handler),
    )
    raw = await provider.generate_json(system_prompt="sys", user_prompt="usr")

    assert raw == '{"claims": []}'
    assert len(requested_paths) == 2
    assert "gemini-3.5-flash-lite" in requested_paths[0]
    assert "gemini-3.1-flash-lite" in requested_paths[1]
