"""Unit tests for configurable async LLM providers."""

import asyncio
import json

import httpx
import pytest

from pydantic import SecretStr

from app.core.config import ModelSlotConfig, Settings
from app.core.exceptions import (
    ProviderCallError,
    ProviderConfigurationError,
    ProviderEmptyResponseError,
    ProviderTimeoutError,
)
from app.providers.anthropic import AnthropicProvider
from app.providers.base import LLMAttachment, LLMGenerationRequest, LLMMessage
from app.providers.gemini import GeminiProvider
from app.providers.openai_compatible import OpenAICompatibleProvider
from app.providers.registry import ProviderRegistry


def _make_request(model: str = "test-model", json_mode: bool = False) -> LLMGenerationRequest:
    return LLMGenerationRequest(
        model=model,
        messages=(
            LLMMessage(role="system", content="Be concise."),
            LLMMessage(role="user", content="Explain ACID."),
        ),
        temperature=0.3,
        max_tokens=512,
        response_format_json=json_mode,
    )


async def test_openai_compatible_provider_success() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "  ACID stands for Atomicity...  "}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            client=client,
            provider_name="openai",
            base_url="https://api.openai.com/v1",
            api_key="sk-test-1234567890",
        )
        result = await provider.generate(_make_request("gpt-4o-mini", json_mode=True), 5.0)

    assert captured["url"] == "https://api.openai.com/v1/chat/completions"
    assert captured["auth"] == "Bearer sk-test-1234567890"
    assert captured["body"]["response_format"] == {"type": "json_object"}
    # Original response preserved verbatim
    assert result.content == "  ACID stands for Atomicity...  "
    assert result.token_usage == {
        "prompt_tokens": 10,
        "completion_tokens": 20,
        "total_tokens": 30,
    }


async def test_openai_provider_empty_response_raises() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "   "}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            client=client,
            provider_name="openai",
            base_url="https://api.openai.com/v1",
            api_key="sk-test-1234567890",
        )
        with pytest.raises(ProviderEmptyResponseError):
            await provider.generate(_make_request(), 5.0)


async def test_openai_provider_missing_key_raises_config_error() -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200))
    ) as client:
        provider = OpenAICompatibleProvider(
            client=client,
            provider_name="openai",
            base_url="https://api.openai.com/v1",
            api_key=None,
        )
        with pytest.raises(ProviderConfigurationError):
            await provider.generate(_make_request(), 5.0)


async def test_openai_provider_timeout_raises_timeout_error() -> None:
    async def slow_handler(_request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.3)
        return httpx.Response(200, json={"choices": [{"message": {"content": "late"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(slow_handler)) as client:
        provider = OpenAICompatibleProvider(
            client=client,
            provider_name="openai",
            base_url="https://api.openai.com/v1",
            api_key="sk-test-1234567890",
        )
        with pytest.raises(ProviderTimeoutError):
            await provider.generate(_make_request(), timeout_seconds=0.05)


async def test_anthropic_provider_success_and_error() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers.get("x-api-key")
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "Claude answer"}],
                "usage": {"input_tokens": 12, "output_tokens": 8},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = AnthropicProvider(
            client=client,
            base_url="https://api.anthropic.com/v1",
            api_key="sk-ant-test-key",
        )
        result = await provider.generate(_make_request("claude-3-5-sonnet-latest"), 5.0)

    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["key"] == "sk-ant-test-key"
    assert captured["body"]["system"] == "Be concise."
    assert captured["body"]["messages"] == [{"role": "user", "content": "Explain ACID."}]
    assert result.content == "Claude answer"
    assert result.token_usage == {
        "prompt_tokens": 12,
        "completion_tokens": 8,
        "total_tokens": 20,
    }


async def test_gemini_provider_uses_header_auth_and_parses_response() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["api_key_header"] = request.headers.get("x-goog-api-key")
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Gemini answer"}]}}
                ],
                "usageMetadata": {
                    "promptTokenCount": 7,
                    "candidatesTokenCount": 5,
                    "totalTokenCount": 12,
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = GeminiProvider(
            client=client,
            base_url="https://generativelanguage.googleapis.com/v1beta",
            api_key="AIzaTestKey123456",
        )
        result = await provider.generate(
            _make_request("gemini-2.0-flash", json_mode=True), 5.0
        )

    # API key must NOT appear in URL query string
    assert "AIza" not in str(captured["url"])
    assert captured["api_key_header"] == "AIzaTestKey123456"
    assert captured["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert result.content == "Gemini answer"
    assert result.token_usage == {
        "prompt_tokens": 7,
        "completion_tokens": 5,
        "total_tokens": 12,
    }


async def test_provider_http_error_surfaces_cleanly() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Rate limit exceeded"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            client=client,
            provider_name="groq",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_test",
        )
        with pytest.raises(ProviderCallError) as exc_info:
            await provider.generate(_make_request(), 5.0)
        assert "429" in exc_info.value.message
        assert "Rate limit exceeded" in exc_info.value.message


async def test_registry_builds_all_supported_providers() -> None:
    async with httpx.AsyncClient() as client:
        registry = ProviderRegistry(client)
        for provider_name in (
            "openai",
            "openai_compatible",
            "openrouter",
            "groq",
            "together",
            "deepseek",
            "perplexity",
            "anthropic",
            "gemini",
        ):
            slot = ModelSlotConfig(
                role="panelist",
                slot_index=1,
                label="Test",
                provider=provider_name,  # type: ignore[arg-type]
                model="test-model",
                base_url="http://localhost:11434/v1" if provider_name == "openai_compatible" else None,
            )
            instance = registry.build_provider(slot)
            assert instance.provider_name == provider_name


async def test_deepseek_and_perplexity_endpoints_and_key_resolution() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        deepseek_api_key=SecretStr("sk-deepseek-secret-123456"),
        perplexity_api_key=SecretStr("pplx-secret-123456"),
        panelist_1_provider="deepseek",
        panelist_1_model="deepseek-chat",
        panelist_2_provider="perplexity",
        panelist_2_model="sonar-pro",
    )
    slots = settings.get_panelist_configs()
    assert slots[0].resolved_base_url() == "https://api.deepseek.com/v1"
    assert slots[0].has_api_key() is True
    assert slots[1].resolved_base_url() == "https://api.perplexity.ai"
    assert slots[1].has_api_key() is True
    assert "sk-deepseek-secret-123456" in settings.collect_secret_values()
    assert "pplx-secret-123456" in settings.collect_secret_values()

    seen_requests: list[tuple[str, str | None, dict[str, object]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (
                str(request.url),
                request.headers.get("authorization"),
                json.loads(request.content.decode()),
            )
        )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Provider ok"}}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        registry = ProviderRegistry(client)
        ds_provider = registry.build_provider(slots[0])
        pplx_provider = registry.build_provider(slots[1])

        ds_res = await ds_provider.generate(_make_request("deepseek-chat", json_mode=True), 5.0)
        pplx_res = await pplx_provider.generate(_make_request("sonar-pro", json_mode=True), 5.0)

    assert ds_res.content == "Provider ok"
    assert pplx_res.content == "Provider ok"
    assert seen_requests[0][0] == "https://api.deepseek.com/v1/chat/completions"
    assert seen_requests[0][1] == "Bearer sk-deepseek-secret-123456"
    assert seen_requests[1][0] == "https://api.perplexity.ai/chat/completions"
    assert seen_requests[1][1] == "Bearer pplx-secret-123456"
    # Perplexity rejects OpenAI's json_object response_format
    assert "response_format" not in seen_requests[1][2]


async def test_multimodal_attachments_across_providers() -> None:
    """Verify image, PDF, and text attachments serialize safely for Gemini, OpenAI, DeepSeek, and Anthropic."""
    image_att = LLMAttachment(
        name="diagram.png",
        mime_type="image/png",
        kind="image",
        content_base64="aGVsbG8=",
    )
    text_att = LLMAttachment(
        name="notes.txt",
        mime_type="text/plain",
        kind="text",
        text_content="Important circuit specs",
    )
    pdf_att = LLMAttachment(
        name="spec.pdf",
        mime_type="application/pdf",
        kind="document",
        content_base64="JVBERi0xLjQ=",
    )
    request = LLMGenerationRequest(
        model="test-model",
        messages=(
            LLMMessage(
                role="user",
                content="Analyze attached files.",
                attachments=(image_att, text_att, pdf_att),
            ),
        ),
        temperature=0.2,
        max_tokens=256,
    )

    recorded: list[tuple[str, dict[str, object]]] = []

    def handler(request_http: httpx.Request) -> httpx.Response:
        url = str(request_http.url)
        body = json.loads(request_http.content.decode())
        recorded.append((url, body))
        if "generativelanguage.googleapis.com" in url:
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": "Gemini ok"}]}}]},
            )
        if "anthropic.com" in url:
            return httpx.Response(
                200,
                json={"content": [{"type": "text", "text": "Claude ok"}]},
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "OpenAI-compat ok"}}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gemini = GeminiProvider(
            client=client,
            base_url="https://generativelanguage.googleapis.com/v1beta",
            api_key="gem_key",
        )
        openai = OpenAICompatibleProvider(
            client=client,
            provider_name="openai",
            base_url="https://api.openai.com/v1",
            api_key="sk-test",
        )
        deepseek = OpenAICompatibleProvider(
            client=client,
            provider_name="deepseek",
            base_url="https://api.deepseek.com/v1",
            api_key="sk-ds",
        )
        anthropic = AnthropicProvider(
            client=client,
            base_url="https://api.anthropic.com/v1",
            api_key="sk-ant",
        )

        await gemini.generate(request, 5.0)
        await openai.generate(request, 5.0)
        await deepseek.generate(request, 5.0)
        await anthropic.generate(request, 5.0)

    gemini_parts = recorded[0][1]["contents"][0]["parts"]  # type: ignore[index]
    assert any(p.get("inlineData", {}).get("mimeType") == "image/png" for p in gemini_parts)
    assert any(p.get("inlineData", {}).get("mimeType") == "application/pdf" for p in gemini_parts)
    assert any("notes.txt" in p.get("text", "") for p in gemini_parts)

    openai_content = recorded[1][1]["messages"][0]["content"]  # type: ignore[index]
    assert isinstance(openai_content, list)
    assert any(part.get("type") == "image_url" for part in openai_content)
    assert any("notes.txt" in part.get("text", "") for part in openai_content)

    # DeepSeek is text-only: content stays string with fallback notes for image/PDF
    deepseek_content = recorded[2][1]["messages"][0]["content"]  # type: ignore[index]
    assert isinstance(deepseek_content, str)
    assert "Important circuit specs" in deepseek_content
    assert "diagram.png" in deepseek_content

    anthropic_content = recorded[3][1]["messages"][0]["content"]  # type: ignore[index]
    assert any(block.get("type") == "image" for block in anthropic_content)
    assert any("notes.txt" in block.get("text", "") for block in anthropic_content)


async def test_gemini_rate_limit_retry_and_clean_error() -> None:
    """Verify GeminiProvider retries short 429 delays once and formats persistent 429s cleanly."""
    calls = 0

    def retry_then_ok(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                429,
                json={"error": {"message": "Quota exceeded. Please retry in 0.05s."}},
            )
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "Recovered cleanly"}]}}]},
        )

    def always_429(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={
                "error": {
                    "message": "You exceeded your current quota. Metric: generativelanguage.googleapis.com/generate_content_free_tier_requests"
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(retry_then_ok)) as client:
        gemini = GeminiProvider(
            client=client,
            base_url="https://generativelanguage.googleapis.com/v1beta",
            api_key="gem_key",
        )
        res = await gemini.generate(_make_request("gemini-3.5-flash-lite"), 10.0)
        assert calls == 2
        assert res.content == "Recovered cleanly"

    async with httpx.AsyncClient(transport=httpx.MockTransport(always_429)) as client:
        gemini = GeminiProvider(
            client=client,
            base_url="https://generativelanguage.googleapis.com/v1beta",
            api_key="gem_key",
        )
        with pytest.raises(ProviderCallError) as exc_info:
            await gemini.generate(_make_request("gemini-3-flash-preview"), 10.0)
        assert exc_info.value.error_code == "rate_limited"
        assert exc_info.value.status_code == 429
        assert "gemini-3-flash-preview" in exc_info.value.message


async def test_ollama_default_base_url_and_json_mode() -> None:
    """Verify openai_compatible defaults to local Ollama URL and supports json_object mode."""
    slot = ModelSlotConfig(
        role="aggregator",
        slot_index=0,
        label="Ollama Agg",
        provider="openai_compatible",
        model="llama3.1:8b",
    )
    assert slot.resolved_base_url() == "http://127.0.0.1:11434/v1"

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"final_answer":"ok"}'}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        registry = ProviderRegistry(client)
        provider = registry.build_provider(slot)
        res = await provider.generate(_make_request("llama3.1:8b", json_mode=True), 5.0)

    assert res.content == '{"final_answer":"ok"}'
    assert captured["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert captured["body"]["response_format"] == {"type": "json_object"}


async def test_openai_compatible_provider_streaming() -> None:
    """Verify generate_stream parses SSE delta chunks incrementally and emits complete result."""
    sse_bytes = (
        b'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
        b'data: {"choices":[{"delta":{"content":"world!"}}],"usage":{"prompt_tokens":4,"completion_tokens":2,"total_tokens":6}}\n\n'
        b"data: [DONE]\n\n"
    )
    received: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        assert body["stream"] is True
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_bytes,
        )

    async def on_chunk(delta: str) -> None:
        received.append(delta)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            client=client,
            provider_name="openai_compatible",
            base_url="http://127.0.0.1:11434/v1",
            api_key=None,
        )
        res = await provider.generate_stream(
            _make_request("llama3.1:8b"),
            5.0,
            on_chunk=on_chunk,
        )

    assert "".join(received) == "Hello world!"
    assert res.content == "Hello world!"
    assert res.token_usage == {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6}
