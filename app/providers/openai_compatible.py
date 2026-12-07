"""OpenAI and OpenAI-compatible chat completions async provider."""

import asyncio
import json
import time
from typing import Any

import httpx

from app.core.exceptions import (
    ProviderCallError,
    ProviderConfigurationError,
    ProviderEmptyResponseError,
    ProviderTimeoutError,
)
from app.providers.base import (
    BaseLLMProvider,
    LLMGenerationRequest,
    LLMGenerationResult,
    StreamChunkCallback,
)


class OpenAICompatibleProvider(BaseLLMProvider):
    """Supports OpenAI, OpenRouter, Groq, Together, DeepSeek, Perplexity, and OpenAI-compatible endpoints."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        provider_name: str,
        base_url: str | None,
        api_key: str | None,
    ) -> None:
        self._client = client
        self.provider_name = provider_name
        self._base_url = base_url.rstrip("/") if base_url else None
        self._api_key = api_key.strip() if api_key else None

    def _build_request_params(
        self, request: LLMGenerationRequest
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        if not self._base_url:
            raise ProviderConfigurationError(
                f"Base URL is required for provider '{self.provider_name}'."
            )
        if self.provider_name != "openai_compatible" and not self._api_key:
            raise ProviderConfigurationError(
                f"API key is not configured for provider '{self.provider_name}'."
            )

        url = f"{self._base_url}/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        model_lower = request.model.lower()
        supports_image_blocks = self.provider_name in {"openai", "openrouter"} or (
            self.provider_name == "openai_compatible"
            and any(tag in model_lower for tag in ("vision", "llava", "gemma3", "qwen2.5vl", "qwen2-vl"))
        )
        serialized_messages: list[dict[str, Any]] = []
        for msg in request.messages:
            if not msg.attachments:
                serialized_messages.append({"role": msg.role, "content": msg.content})
                continue

            text_sections = [msg.content]
            image_parts: list[dict[str, Any]] = []
            for att in msg.attachments:
                if att.kind == "text" and att.text_content is not None:
                    text_sections.append(
                        f"\n[Attached File: {att.name} ({att.mime_type})]\n{att.text_content}"
                    )
                elif att.kind == "image" and att.content_base64 and supports_image_blocks:
                    image_parts.append(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{att.mime_type};base64,{att.content_base64}"
                            },
                        }
                    )
                else:
                    text_sections.append(
                        f"\n[System Note: The user attached {att.kind} file '{att.name}' ({att.mime_type}), "
                        f"which this text-only model cannot inspect directly. Inform the user clearly if visual or PDF reading is needed instead of guessing its contents.]"
                    )

            combined_text = "\n".join(text_sections)
            if image_parts:
                serialized_messages.append(
                    {
                        "role": msg.role,
                        "content": [{"type": "text", "text": combined_text}, *image_parts],
                    }
                )
            else:
                serialized_messages.append({"role": msg.role, "content": combined_text})

        payload: dict[str, Any] = {
            "model": request.model,
            "messages": serialized_messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        if request.response_format_json and self.provider_name in {"openai", "openai_compatible"}:
            payload["response_format"] = {"type": "json_object"}
        return url, headers, payload

    async def generate(
        self,
        request: LLMGenerationRequest,
        timeout_seconds: float,
    ) -> LLMGenerationResult:
        url, headers, payload = self._build_request_params(request)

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
                f"HTTP transport error calling {self.provider_name}: {type(exc).__name__}",
                error_code="http_transport_error",
            ) from exc

        latency_ms = int((time.perf_counter() - started) * 1000)

        if response.status_code >= 400:
            detail = _extract_error_message(response)
            raise ProviderCallError(
                f"{self.provider_name} returned HTTP {response.status_code}: {detail}",
                error_code="provider_http_error",
                status_code=response.status_code,
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderCallError(
                f"{self.provider_name} returned invalid JSON payload.",
                error_code="invalid_provider_json",
            ) from exc

        content = _extract_choice_content(data)
        if not content or not content.strip():
            raise ProviderEmptyResponseError()

        usage = _extract_usage(data.get("usage"))
        return LLMGenerationResult(
            content=content,
            provider=self.provider_name,
            model=request.model,
            latency_ms=latency_ms,
            token_usage=usage,
        )

    async def generate_stream(
        self,
        request: LLMGenerationRequest,
        timeout_seconds: float,
        on_chunk: StreamChunkCallback | None = None,
    ) -> LLMGenerationResult:
        if on_chunk is None:
            return await self.generate(request, timeout_seconds)

        url, headers, payload = self._build_request_params(request)
        stream_payload = {**payload, "stream": True}
        started = time.perf_counter()
        full_parts: list[str] = []
        pending_buf: list[str] = []
        last_flush = started
        usage: dict[str, int] | None = None

        async def _collect_stream() -> None:
            nonlocal last_flush, usage
            async with self._client.stream(
                "POST",
                url,
                headers=headers,
                json=stream_payload,
                timeout=httpx.Timeout(timeout_seconds),
            ) as response:
                if response.status_code >= 400:
                    await response.aread()
                    detail = _extract_error_message(response)
                    raise ProviderCallError(
                        f"{self.provider_name} returned HTTP {response.status_code}: {detail}",
                        error_code="provider_http_error",
                        status_code=response.status_code,
                    )
                async for line in response.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw_json = line[5:].strip()
                    if raw_json == "[DONE]":
                        break
                    try:
                        chunk_data = json.loads(raw_json)
                    except ValueError:
                        continue
                    if isinstance(chunk_data.get("usage"), dict):
                        usage = _extract_usage(chunk_data["usage"])
                    choices = chunk_data.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    delta = (choices[0].get("delta") or {}).get("content")
                    if isinstance(delta, str) and delta:
                        full_parts.append(delta)
                        pending_buf.append(delta)
                        now = time.perf_counter()
                        if sum(len(s) for s in pending_buf) >= 16 or (now - last_flush) >= 0.08:
                            await on_chunk("".join(pending_buf))
                            pending_buf.clear()
                            last_flush = now

        try:
            await asyncio.wait_for(_collect_stream(), timeout=timeout_seconds)
        except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
            raise ProviderTimeoutError(timeout_seconds) from exc
        except ProviderCallError:
            raise
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                f"HTTP transport error calling {self.provider_name}: {type(exc).__name__}",
                error_code="http_transport_error",
            ) from exc

        if pending_buf:
            await on_chunk("".join(pending_buf))

        content = "".join(full_parts)
        if not content or not content.strip():
            raise ProviderEmptyResponseError()

        latency_ms = int((time.perf_counter() - started) * 1000)
        return LLMGenerationResult(
            content=content,
            provider=self.provider_name,
            model=request.model,
            latency_ms=latency_ms,
            token_usage=usage,
        )


def _extract_choice_content(data: dict[str, Any]) -> str:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return ""
    raw = message.get("content")
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        parts = [
            part.get("text", "")
            for part in raw
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ]
        return "".join(parts)
    return ""


def _extract_usage(raw_usage: Any) -> dict[str, int] | None:
    if not isinstance(raw_usage, dict):
        return None
    usage: dict[str, int] = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        val = raw_usage.get(key)
        if isinstance(val, int):
            usage[key] = val
    return usage or None


def _extract_error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict) and isinstance(err.get("message"), str):
                return err["message"][:300]
            if isinstance(body.get("message"), str):
                return body["message"][:300]
    except ValueError:
        pass
    return (response.text or "Unknown error")[:300]
