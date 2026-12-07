"""Anthropic Messages API async provider."""

import asyncio
import time
from typing import Any

import httpx

from app.core.exceptions import (
    ProviderCallError,
    ProviderConfigurationError,
    ProviderEmptyResponseError,
    ProviderTimeoutError,
)
from app.providers.base import BaseLLMProvider, LLMGenerationRequest, LLMGenerationResult


class AnthropicProvider(BaseLLMProvider):
    """Async client for Anthropic's /v1/messages endpoint."""

    provider_name = "anthropic"

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        base_url: str | None,
        api_key: str | None,
    ) -> None:
        self._client = client
        self._base_url = (base_url or "https://api.anthropic.com/v1").rstrip("/")
        self._api_key = api_key.strip() if api_key else None

    async def generate(
        self,
        request: LLMGenerationRequest,
        timeout_seconds: float,
    ) -> LLMGenerationResult:
        if not self._api_key:
            raise ProviderConfigurationError(
                "API key is not configured for provider 'anthropic'."
            )

        url = f"{self._base_url}/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
        }

        system_parts: list[str] = []
        messages: list[dict[str, str]] = []
        for msg in request.messages:
            if msg.role == "system":
                system_parts.append(msg.content)
            elif not msg.attachments:
                messages.append({"role": msg.role, "content": msg.content})
            else:
                blocks: list[dict[str, Any]] = [{"type": "text", "text": msg.content}]
                for att in msg.attachments:
                    if att.kind == "text" and att.text_content is not None:
                        blocks.append(
                            {
                                "type": "text",
                                "text": f"\n[Attached File: {att.name}]\n{att.text_content}",
                            }
                        )
                    elif att.kind == "image" and att.content_base64:
                        blocks.append(
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": att.mime_type,
                                    "data": att.content_base64,
                                },
                            }
                        )
                messages.append({"role": msg.role, "content": blocks})

        payload: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "messages": messages,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        started = time.perf_counter()
        try:
            response = await asyncio.wait_for(
                self._client.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=httpx.Timeout(timeout_seconds),
                ),
                timeout=timeout_seconds,
            )
        except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
            raise ProviderTimeoutError(timeout_seconds) from exc
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                f"HTTP transport error calling anthropic: {type(exc).__name__}",
                error_code="http_transport_error",
            ) from exc

        latency_ms = int((time.perf_counter() - started) * 1000)

        if response.status_code >= 400:
            detail = _extract_anthropic_error(response)
            raise ProviderCallError(
                f"anthropic returned HTTP {response.status_code}: {detail}",
                error_code="provider_http_error",
                status_code=response.status_code,
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderCallError(
                "anthropic returned invalid JSON payload.",
                error_code="invalid_provider_json",
            ) from exc

        blocks = data.get("content")
        text_parts = []
        if isinstance(blocks, list):
            for block in blocks:
                if (
                    isinstance(block, dict)
                    and block.get("type") == "text"
                    and isinstance(block.get("text"), str)
                ):
                    text_parts.append(block["text"])
        content = "".join(text_parts)

        if not content or not content.strip():
            raise ProviderEmptyResponseError()

        raw_usage = data.get("usage")
        usage: dict[str, int] | None = None
        if isinstance(raw_usage, dict):
            input_tokens = raw_usage.get("input_tokens")
            output_tokens = raw_usage.get("output_tokens")
            parsed: dict[str, int] = {}
            if isinstance(input_tokens, int):
                parsed["prompt_tokens"] = input_tokens
            if isinstance(output_tokens, int):
                parsed["completion_tokens"] = output_tokens
            if isinstance(input_tokens, int) and isinstance(output_tokens, int):
                parsed["total_tokens"] = input_tokens + output_tokens
            usage = parsed or None

        return LLMGenerationResult(
            content=content,
            provider=self.provider_name,
            model=request.model,
            latency_ms=latency_ms,
            token_usage=usage,
        )


def _extract_anthropic_error(response: httpx.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict) and isinstance(err.get("message"), str):
                return err["message"][:300]
    except ValueError:
        pass
    return (response.text or "Unknown error")[:300]
