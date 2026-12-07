"""Tests for MoA orchestration: concurrency, isolation, barrier, fault tolerance, and aggregation."""

import asyncio
import json
from pathlib import Path
import time

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import ModelSlotConfig
from app.core.exceptions import (
    ProviderCallError,
    ProviderEmptyResponseError,
    ProviderTimeoutError,
)
from app.db.models import Investigation
from app.db.session import create_engine_and_sessionmaker, init_db
from app.providers.base import LLMGenerationRequest, LLMGenerationResult
from app.services.aggregator_prompt import parse_aggregation_response
from app.services.event_bus import InvestigationEventBus
from app.services.orchestrator import MoAOrchestrator
from tests.conftest import FakeProviderRegistry, make_test_settings


async def _run_orchestrator_scenario(
    tmp_path: Path,
    handler,
    prompt: str = "What is the fastest way to sort 10 million integers?",
):
    settings = make_test_settings(tmp_path)
    engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
    await init_db(engine)

    registry = FakeProviderRegistry(handler)
    db_lock = asyncio.Lock()
    event_bus = InvestigationEventBus(session_factory=session_factory, db_write_lock=db_lock)
    orchestrator = MoAOrchestrator(
        settings=settings,
        session_factory=session_factory,
        provider_registry=registry,
        event_bus=event_bus,
        db_write_lock=db_lock,
    )

    from app.services.investigation_service import InvestigationService
    from app.schemas.investigation import InvestigateRequest

    service = InvestigationService(
        settings=settings,
        session_factory=session_factory,
        orchestrator=orchestrator,
        db_write_lock=db_lock,
    )

    accepted = await service.create_and_start(InvestigateRequest(prompt=prompt))
    # Wait for background task to complete
    task = service._active_tasks.get(accepted.investigation_id)
    if task is not None:
        await task

    detail = await service.get_investigation(accepted.investigation_id)
    await engine.dispose()
    await registry._http_client.aclose()
    return detail, registry


async def test_concurrent_execution_isolation_and_barrier(tmp_path: Path) -> None:
    """Verify all 3 panelists run simultaneously, stay isolated, are called once, and finish before aggregation."""
    panelist_prompt_snapshots: dict[int, tuple[tuple[str, str], ...]] = {}

    async def handler(slot: ModelSlotConfig, request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            panelist_prompt_snapshots[slot.slot_index] = tuple(
                (m.role, m.content) for m in request.messages
            )
            # Each panelist sleeps >=0.20s; sequential would take >=0.60s
            delay = 0.20 if slot.slot_index in (1, 2) else 0.25
            await asyncio.sleep(delay)
            return LLMGenerationResult(
                content=f"  Raw answer from panelist {slot.slot_index}  ",
                provider=slot.provider,
                model=slot.model,
                latency_ms=int(delay * 1000),
                token_usage={"prompt_tokens": 5, "completion_tokens": 10, "total_tokens": 15},
            )

        # Aggregator
        agg_payload = {
            "consensus": ["All models agree radix/quicksort works."],
            "contradictions": ["Panelist 1 favored radix sort while 2 favored timsort."],
            "unique_insights": ["Panelist 3 noted cache locality."],
            "missing_information": ["Integer bit-width and memory constraints."],
            "final_answer": "Use radix sort for fixed-width integers or stdlib sort otherwise.",
        }
        return LLMGenerationResult(
            content=json.dumps(agg_payload),
            provider=slot.provider,
            model=slot.model,
            latency_ms=25,
        )

    prompt = "What is the fastest way to sort 10 million integers?"
    detail, registry = await _run_orchestrator_scenario(tmp_path, handler, prompt=prompt)

    assert detail.status == "completed"

    # Each panelist called exactly once, aggregator called exactly once
    panelist_calls = [c for c in registry.calls if c.role == "panelist"]
    aggregator_calls = [c for c in registry.calls if c.role == "aggregator"]
    assert len(panelist_calls) == 3
    assert len(aggregator_calls) == 1
    assert {c.slot_index for c in panelist_calls} == {1, 2, 3}

    # True concurrency proof: all 3 panelists overlap in time and finish in < 0.45s (sequential >= 0.65s)
    panelist_wall_span = max(c.completed_at for c in panelist_calls) - min(
        c.started_at for c in panelist_calls
    )
    assert panelist_wall_span < 0.45
    assert max(c.started_at for c in panelist_calls) < min(
        c.completed_at for c in panelist_calls
    )

    # Strict isolation: every panelist received ONLY the exact original prompt
    for slot_idx in (1, 2, 3):
        assert panelist_prompt_snapshots[slot_idx] == (("user", prompt),)

    # Hard barrier: aggregator started strictly AFTER all 3 panelists completed
    max_panelist_end = max(c.completed_at for c in panelist_calls)
    agg_start = aggregator_calls[0].started_at
    assert agg_start >= max_panelist_end

    # Aggregator prompt contains original prompt, verbatim panelist answers, and anti-majority rule
    agg_system = aggregator_calls[0].request.messages[0].content
    agg_user = aggregator_calls[0].request.messages[1].content
    assert "majority agreement" in agg_system.lower()
    assert prompt in agg_user
    for idx in (1, 2, 3):
        assert f"  Raw answer from panelist {idx}  " in agg_user

    # Original panelist answers preserved verbatim in DB
    assert [p.raw_response for p in detail.panelists] == [
        "  Raw answer from panelist 1  ",
        "  Raw answer from panelist 2  ",
        "  Raw answer from panelist 3  ",
    ]
    assert detail.aggregation is not None
    assert detail.aggregation.status == "completed"
    assert detail.aggregation.consensus == ["All models agree radix/quicksort works."]
    assert detail.aggregation.contradictions == ["Panelist 1 favored radix sort while 2 favored timsort."]
    assert detail.aggregation.unique_insights == ["Panelist 3 noted cache locality."]
    assert detail.aggregation.missing_information == ["Integer bit-width and memory constraints."]
    assert detail.aggregation.final_answer == (
        "Use radix sort for fixed-width integers or stdlib sort otherwise."
    )


async def test_partial_panelist_failures_timeout_and_empty(tmp_path: Path) -> None:
    """Timeout + empty response on 2 panelists should not crash; 3rd response is still aggregated."""

    async def handler(slot: ModelSlotConfig, request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            if slot.slot_index == 1:
                raise ProviderTimeoutError(1.5)
            if slot.slot_index == 2:
                raise ProviderEmptyResponseError()
            return LLMGenerationResult(
                content="Panelist 3 surviving response",
                provider=slot.provider,
                model=slot.model,
                latency_ms=15,
            )

        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": [],
                    "contradictions": [],
                    "unique_insights": ["Panelist 3 provided the sole valid answer."],
                    "missing_information": ["Two panelists failed to respond."],
                    "final_answer": "Synthesized from Panelist 3.",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=20,
        )

    detail, registry = await _run_orchestrator_scenario(tmp_path, handler)
    assert detail.status == "completed"
    assert [p.status for p in detail.panelists] == ["timed_out", "empty", "completed"]
    assert detail.panelists[0].raw_response is None
    assert detail.panelists[1].raw_response is None
    assert detail.panelists[2].raw_response == "Panelist 3 surviving response"

    agg_calls = [c for c in registry.calls if c.role == "aggregator"]
    assert len(agg_calls) == 1
    agg_user_msg = agg_calls[0].request.messages[1].content
    assert "Panelist 3 surviving response" in agg_user_msg
    assert "timed_out" in agg_user_msg
    assert detail.aggregation is not None
    assert detail.aggregation.final_answer == "Synthesized from Panelist 3."


async def test_all_panelists_fail_skips_aggregation_gracefully(tmp_path: Path) -> None:
    """If all 3 panelists fail, aggregator is never called and investigation fails cleanly."""

    async def handler(slot: ModelSlotConfig, _request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            raise ProviderCallError("Upstream 503", error_code="provider_http_error", status_code=503)
        raise AssertionError("Aggregator must not be called when zero panelists succeed.")

    detail, _ = await _run_orchestrator_scenario(tmp_path, handler)
    assert detail.status == "failed"
    assert all(p.status == "failed" for p in detail.panelists)
    assert detail.aggregation is not None
    assert detail.aggregation.status == "skipped"


def test_parse_aggregation_response_handles_fences_and_fallback() -> None:
    fenced = """Here is the synthesis:
```json
{
  "consensus": ["Point A"],
  "contradictions": ["Point B"],
  "unique_insights": ["Point C"],
  "missing_information": ["Point D"],
  "final_answer": "Merged result"
}
```"""
    parsed = parse_aggregation_response(fenced)
    assert parsed.consensus == ["Point A"]
    assert parsed.final_answer == "Merged result"

    prose = "Unstructured answer explaining the synthesis."
    fallback = parse_aggregation_response(prose)
    assert fallback.final_answer == prose
    assert len(fallback.missing_information) == 1


async def test_cancellation_marks_investigation_and_pending_rows_failed(tmp_path: Path) -> None:
    """Cancelling an active investigation cleans up SQLite rows without leaving stuck running states."""
    settings = make_test_settings(tmp_path)
    engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
    await init_db(engine)

    started_event = asyncio.Event()

    async def slow_handler(slot: ModelSlotConfig, _request: LLMGenerationRequest) -> LLMGenerationResult:
        started_event.set()
        await asyncio.sleep(5.0)
        return LLMGenerationResult(
            content="never reached",
            provider=slot.provider,
            model=slot.model,
            latency_ms=10,
        )

    registry = FakeProviderRegistry(slow_handler)
    db_lock = asyncio.Lock()
    event_bus = InvestigationEventBus(session_factory=session_factory, db_write_lock=db_lock)
    orchestrator = MoAOrchestrator(
        settings=settings,
        session_factory=session_factory,
        provider_registry=registry,
        event_bus=event_bus,
        db_write_lock=db_lock,
    )

    from app.schemas.investigation import InvestigateRequest
    from app.services.investigation_service import InvestigationService

    service = InvestigationService(
        settings=settings,
        session_factory=session_factory,
        orchestrator=orchestrator,
        db_write_lock=db_lock,
    )
    accepted = await service.create_and_start(InvestigateRequest(prompt="Cancel me"))
    await asyncio.wait_for(started_event.wait(), timeout=2.0)
    await service.shutdown()

    detail = await service.get_investigation(accepted.investigation_id)
    assert detail.status == "failed"
    assert all(p.status == "failed" for p in detail.panelists)
    assert detail.aggregation is not None
    assert detail.aggregation.status == "failed"

    await engine.dispose()
    await registry._http_client.aclose()


async def test_five_panelists_run_concurrently_and_partial_failures_handled(
    tmp_path: Path,
) -> None:
    """5 configured panelists execute concurrently and tolerate failing slots 4-5."""
    settings = make_test_settings(tmp_path)
    settings.panelist_4_provider = "openai"
    settings.panelist_4_model = "gpt-4o-mini"
    settings.panelist_5_provider = "deepseek"
    settings.panelist_5_model = "deepseek-chat"

    engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
    await init_db(engine)

    async def handler(slot: ModelSlotConfig, _request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            if slot.slot_index == 4:
                raise ProviderCallError("openai 429 no credits", error_code="provider_http_error", status_code=429)
            if slot.slot_index == 5:
                raise ProviderCallError("deepseek 402 insufficient balance", error_code="provider_http_error", status_code=402)
            return LLMGenerationResult(
                content=f"Panelist {slot.slot_index} ok",
                provider=slot.provider,
                model=slot.model,
                latency_ms=10,
            )
        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": ["1-3 agreed"],
                    "contradictions": [],
                    "unique_insights": [],
                    "missing_information": ["4 & 5 had billing errors"],
                    "final_answer": "Merged from 3 surviving panelists.",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=15,
        )

    registry = FakeProviderRegistry(handler)
    db_lock = asyncio.Lock()
    event_bus = InvestigationEventBus(session_factory=session_factory, db_write_lock=db_lock)
    orchestrator = MoAOrchestrator(
        settings=settings,
        session_factory=session_factory,
        provider_registry=registry,
        event_bus=event_bus,
        db_write_lock=db_lock,
    )

    from app.schemas.investigation import InvestigateRequest
    from app.services.investigation_service import InvestigationService

    service = InvestigationService(
        settings=settings,
        session_factory=session_factory,
        orchestrator=orchestrator,
        db_write_lock=db_lock,
    )
    accepted = await service.create_and_start(InvestigateRequest(prompt="5-panel test"))
    task = service._active_tasks.get(accepted.investigation_id)
    if task is not None:
        await task

    detail = await service.get_investigation(accepted.investigation_id)
    assert detail.status == "completed"
    assert len(detail.panelists) == 5
    assert [p.status for p in detail.panelists] == [
        "completed",
        "completed",
        "completed",
        "failed",
        "failed",
    ]
    assert detail.aggregation is not None
    assert detail.aggregation.status == "completed"
    assert detail.aggregation.final_answer == "Merged from 3 surviving panelists."

    await engine.dispose()
    await registry._http_client.aclose()


async def test_upstream_error_reflecting_api_key_is_redacted(tmp_path: Path) -> None:
    """Upstream errors echoing an API key must be redacted before DB persistence or SSE emission."""

    async def handler(slot: ModelSlotConfig, _request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist" and slot.slot_index == 1:
            raise ProviderCallError(
                "Invalid API key: sk-super-secret-openai-key-123456 and AQ.Ab8RN6TestToken123456",
                error_code="provider_http_error",
                status_code=401,
            )
        if slot.role == "panelist":
            return LLMGenerationResult(
                content="Surviving answer",
                provider=slot.provider,
                model=slot.model,
                latency_ms=5,
            )
        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": ["OK"],
                    "contradictions": [],
                    "unique_insights": [],
                    "missing_information": [],
                    "final_answer": "Done",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=5,
        )

    detail, _ = await _run_orchestrator_scenario(tmp_path, handler)
    p1_err = detail.panelists[0].error_message or ""
    assert "sk-super-secret-openai-key-123456" not in p1_err
    assert "AQ.Ab8RN6TestToken123456" not in p1_err
    assert "[REDACTED]" in p1_err


async def test_single_panelist_fast_mode_skips_second_llm_call(tmp_path: Path) -> None:
    """When only 1 panelist slot runs (Fast 1x), complete in a single pass without redundant aggregation."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db.session import create_engine_and_sessionmaker, init_db
    from app.services.event_bus import InvestigationEventBus
    from app.services.orchestrator import MoAOrchestrator
    from app.services.investigation_service import InvestigationService
    from app.schemas.investigation import InvestigateRequest, ModelOverride
    from tests.conftest import FakeProviderRegistry, make_test_settings

    calls: list[str] = []

    async def handler(slot: ModelSlotConfig, _request: LLMGenerationRequest) -> LLMGenerationResult:
        calls.append(slot.role)
        return LLMGenerationResult(
            content="Fast single-pass reply",
            provider=slot.provider,
            model=slot.model,
            latency_ms=15,
        )

    settings = make_test_settings(tmp_path)
    engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
    await init_db(engine)
    registry = FakeProviderRegistry(handler)
    event_bus = InvestigationEventBus(session_factory=session_factory)
    orchestrator = MoAOrchestrator(
        settings=settings,
        session_factory=session_factory,
        provider_registry=registry,
        event_bus=event_bus,
    )
    service = InvestigationService(
        settings=settings,
        session_factory=session_factory,
        orchestrator=orchestrator,
    )
    accepted = await service.create_and_start(
        InvestigateRequest(
            prompt="Quick chat",
            panelists=[ModelOverride(provider="openai_compatible", model="llama3.1:8b")],
        )
    )
    for _ in range(50):
        detail = await service.get_investigation(accepted.investigation_id)
        if detail.status == "completed":
            break
        await asyncio.sleep(0.02)

    await engine.dispose()
    await registry._http_client.aclose()

    assert detail.status == "completed"
    assert calls == ["panelist"]
    assert detail.aggregation is not None
    assert detail.aggregation.final_answer == "Fast single-pass reply"
