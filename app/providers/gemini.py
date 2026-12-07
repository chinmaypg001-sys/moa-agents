"""Google Gemini REST API async provider."""

import asyncio
import re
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


class GeminiProvider(BaseLLMProvider):
    """Async client for Gemini's generateContent REST API using header-based auth."""

    provider_name = "gemini"

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        base_url: str | None,
        api_key: str | None,
    ) -> None:
        self._client = client
        self._base_url = (
            base_url or "https://generativelanguage.googleapis.com/v1beta"
        ).rstrip("/")
        self._api_key = api_key.strip() if api_key else None

    async def generate(
        self,
        request: LLMGenerationRequest,
        timeout_seconds: float,
    ) -> LLMGenerationResult:
        if not self._api_key:
            raise ProviderConfigurationError(
                "API key is not configured for provider 'gemini'."
            )

        url = f"{self._base_url}/models/{request.model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }

        system_parts: list[str] = []
        contents: list[dict[str, Any]] = []
        for msg in request.messages:
            if msg.role == "system":
                system_parts.append(msg.content)
            else:
                role = "model" if msg.role == "assistant" else "user"
                parts: list[dict[str, Any]] = [{"text": msg.content}]
                for att in msg.attachments:
                    if att.kind == "text" and att.text_content is not None:
                        parts.append(
                            {
                                "text": f"\n[Attached File: {att.name} ({att.mime_type})]\n{att.text_content}"
                            }
                        )
                    elif att.content_base64:
                        parts.append(
                            {
                                "inlineData": {
                                    "mimeType": att.mime_type,
                                    "data": att.content_base64,
                                }
                            }
                        )
                contents.append({"role": role, "parts": parts})

        generation_config: dict[str, Any] = {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_tokens,
        }
        if request.response_format_json:
            generation_config["responseMimeType"] = "application/json"

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": generation_config,
        }
        if system_parts:
            payload["systemInstruction"] = {
                "parts": [{"text": "\n\n".join(system_parts)}]
            }

        started = time.perf_counter()
        response: httpx.Response | None = None
        for attempt in range(2):
            elapsed = time.perf_counter() - started
            remaining = timeout_seconds - elapsed
            if remaining <= 0:
                raise ProviderTimeoutError(timeout_seconds)
            try:
                response = await asyncio.wait_for(
                    self._client.post(
                        url,
                        headers=headers,
                        json=payload,
                        timeout=httpx.Timeout(remaining),
                    ),
                    timeout=remaining,
                )
            except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
                raise ProviderTimeoutError(timeout_seconds) from exc
            except httpx.HTTPError as exc:
                raise ProviderCallError(
                    f"HTTP transport error calling gemini: {type(exc).__name__}",
                    error_code="http_transport_error",
                ) from exc

            if response.status_code not in (429, 503) or attempt == 1:
                break

            retry_delay = _parse_retry_delay_seconds(response)
            if retry_delay is None or retry_delay > 5.0 or (remaining - retry_delay) < 2.0:
                break
            await asyncio.sleep(retry_delay)

        assert response is not None
        latency_ms = int((time.perf_counter() - started) * 1000)

        if response.status_code >= 400:
            detail = _extract_gemini_error(response, request.model)
            error_code = "rate_limited" if response.status_code == 429 else "provider_http_error"
            raise ProviderCallError(
                f"gemini returned HTTP {response.status_code}: {detail}",
                error_code=error_code,
                status_code=response.status_code,
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderCallError(
                "gemini returned invalid JSON payload.",
                error_code="invalid_provider_json",
            ) from exc

        content = _extract_gemini_text(data)
        if not content or not content.strip():
            raise ProviderEmptyResponseError()

        usage = _extract_gemini_usage(data.get("usageMetadata"))
        return LLMGenerationResult(
            content=content,
            provider=self.provider_name,
            model=request.model,
            latency_ms=latency_ms,
            token_usage=usage,
        )


def _extract_gemini_text(data: dict[str, Any]) -> str:
    candidates = data.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return ""
    content_obj = candidates[0].get("content")
    if not isinstance(content_obj, dict):
        return ""
    parts = content_obj.get("parts")
    if not isinstance(parts, list):
        return ""
    return "".join(
        p.get("text", "")
        for p in parts
        if isinstance(p, dict) and isinstance(p.get("text"), str)
    )


def _extract_gemini_usage(raw_usage: Any) -> dict[str, int] | None:
    if not isinstance(raw_usage, dict):
        return None
    mapping = {
        "promptTokenCount": "prompt_tokens",
        "candidatesTokenCount": "completion_tokens",
        "totalTokenCount": "total_tokens",
    }
    usage: dict[str, int] = {}
    for src, dst in mapping.items():
        val = raw_usage.get(src)
        if isinstance(val, int):
            usage[dst] = val
    return usage or None


def _parse_retry_delay_seconds(response: httpx.Response) -> float | None:
    retry_after = response.headers.get("retry-after")
    if retry_after:
        try:
            val = float(retry_after)
            if val > 0:
                return val
        except ValueError:
            pass
    try:
        body = response.json()
        msg = (body.get("error") or {}).get("message", "") if isinstance(body, dict) else ""
    except ValueError:
        msg = response.text or ""
    match = re.search(r"retry in\s+(\d+(?:\.\d+)?)s", msg, flags=re.IGNORECASE)
    if match:
        return min(float(match.group(1)) + 0.25, 10.0)
    return None


def _extract_gemini_error(response: httpx.Response, model: str = "") -> str:
    if response.status_code == 429:
        retry_s = _parse_retry_delay_seconds(response)
        retry_hint = f" Retry in ~{int(round(retry_s))}s" if retry_s else ""
        model_hint = f" for '{model}'" if model else ""
        return (
            f"Rate/quota limit exceeded{model_hint}.{retry_hint} "
            "Try waiting briefly or selecting another Gemini Flash Lite model."
        ).strip()
    try:
        body = response.json()
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict) and isinstance(err.get("message"), str):
                return err["message"][:300]
    except ValueError:
        pass
    return (response.text or "Unknown error")[:300]
