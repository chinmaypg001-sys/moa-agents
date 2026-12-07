"""Tests for secret redaction in structured logs and OpenAPI documentation generation."""

import json
import logging
from pathlib import Path

import httpx

from app.core.logging import SecretRedactor, StructuredJsonFormatter, investigation_id_ctx
from app.main import create_app
from tests.conftest import FakeProviderRegistry, make_test_settings


def test_secret_redactor_and_structured_json_formatter() -> None:
    secret = "sk-live-very-secret-token-998877"
    redactor = SecretRedactor([secret])
    formatter = StructuredJsonFormatter(redactor)

    token = investigation_id_ctx.set("inv-12345")
    try:
        record = logging.LogRecord(
            name="app.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg="Calling upstream with %s and Bearer abcdefghij123456",
            args=(secret,),
            exc_info=None,
        )
        record.provider = "openai"
        record.debug_url = "https://example.com/v1?key=secretQueryKey999"

        formatted = formatter.format(record)
    finally:
        investigation_id_ctx.reset(token)

    assert secret not in formatted
    assert "abcdefghij123456" not in formatted
    assert "secretQueryKey999" not in formatted

    parsed = json.loads(formatted)
    assert parsed["investigation_id"] == "inv-12345"
    assert parsed["provider"] == "openai"
    assert "[REDACTED]" in parsed["message"]
    assert "[REDACTED]" in parsed["debug_url"]


async def test_openapi_schema_exposes_all_required_endpoints(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)
    registry = FakeProviderRegistry(lambda _s, _r: None)
    app = create_app(settings=settings, provider_registry=registry)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            resp = await client.get("/openapi.json")
            assert resp.status_code == 200
            spec = resp.json()

    paths = spec["paths"]
    assert "/api/investigate" in paths
    assert "post" in paths["/api/investigate"]
    assert "/api/investigate/{investigation_id}" in paths
    assert "get" in paths["/api/investigate/{investigation_id}"]
    assert "/api/investigate/{investigation_id}/stream" in paths
    assert "get" in paths["/api/investigate/{investigation_id}/stream"]
    assert "/api/investigations" in paths
    assert "get" in paths["/api/investigations"]
    assert "/health" in paths
    assert "get" in paths["/health"]


async def test_security_headers_and_auth_no_store(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)
    registry = FakeProviderRegistry(lambda _s, _r: None)
    app = create_app(settings=settings, provider_registry=registry)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            health_resp = await client.get("/health")
            assert health_resp.headers.get("x-content-type-options") == "nosniff"
            assert health_resp.headers.get("x-frame-options") == "DENY"
            assert (
                health_resp.headers.get("referrer-policy")
                == "strict-origin-when-cross-origin"
            )

            auth_resp = await client.get("/api/auth/me")
            assert auth_resp.headers.get("cache-control") == "no-store"

    await registry._http_client.aclose()
