"""Shared pytest fixtures for MoA backend tests."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import ModelSlotConfig, Settings
from app.main import create_app
from app.providers.base import BaseLLMProvider, LLMGenerationRequest, LLMGenerationResult
from app.providers.registry import ProviderRegistry


@dataclass
class RecordedCall:
    slot_index: int
    role: str
    provider: str
    model: str
    request: LLMGenerationRequest
    started_at: float
    completed_at: float


class FakeLLMProvider(BaseLLMProvider):
    """Configurable programmable fake provider for deterministic async testing."""

    def __init__(
        self,
        *,
        slot: ModelSlotConfig,
        handler: Callable[[ModelSlotConfig, LLMGenerationRequest], Any],
        call_log: list[RecordedCall],
    ) -> None:
        self.provider_name = slot.provider
        self._slot = slot
        self._handler = handler
        self._call_log = call_log

    async def generate(
        self,
        request: LLMGenerationRequest,
        timeout_seconds: float,
    ) -> LLMGenerationResult:
        loop = asyncio.get_running_loop()
        started = loop.time()
        outcome = self._handler(self._slot, request)
        if asyncio.iscoroutine(outcome):
            outcome = await asyncio.wait_for(outcome, timeout=timeout_seconds)
        completed = loop.time()
        self._call_log.append(
            RecordedCall(
                slot_index=self._slot.slot_index,
                role=self._slot.role,
                provider=self._slot.provider,
                model=request.model,
                request=request,
                started_at=started,
                completed_at=completed,
            )
        )
        return outcome


class FakeProviderRegistry(ProviderRegistry):
    """Test ProviderRegistry routing slots to a programmable handler."""

    def __init__(
        self,
        handler: Callable[[ModelSlotConfig, LLMGenerationRequest], Any],
    ) -> None:
        super().__init__(http_client=httpx.AsyncClient())
        self._handler = handler
        self.calls: list[RecordedCall] = []

    def build_provider(self, slot: ModelSlotConfig) -> BaseLLMProvider:
        return FakeLLMProvider(
            slot=slot,
            handler=self._handler,
            call_log=self.calls,
        )


def make_test_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "test_moa.db"
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="test",
        auth_required=False,
        log_level="WARNING",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        panelist_timeout_seconds=1.5,
        aggregator_timeout_seconds=2.0,
        sse_heartbeat_seconds=1.0,
        openai_api_key=SecretStr("sk-super-secret-openai-key-123456"),
        anthropic_api_key=SecretStr("sk-ant-super-secret-key-123456"),
        gemini_api_key=SecretStr("AIzaSuperSecretGeminiKey1234567890"),
        panelist_1_label="GPT Panelist",
        panelist_1_provider="openai",
        panelist_1_model="gpt-4o-mini",
        panelist_2_label="Claude Panelist",
        panelist_2_provider="anthropic",
        panelist_2_model="claude-3-5-sonnet-latest",
        panelist_3_label="Gemini Panelist",
        panelist_3_provider="gemini",
        panelist_3_model="gemini-2.0-flash",
        aggregator_label="Synthesis Aggregator",
        aggregator_provider="openai",
        aggregator_model="gpt-4o",
    )


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return make_test_settings(tmp_path)
