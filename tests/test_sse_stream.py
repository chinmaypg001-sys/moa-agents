"""Tests for real-time SSE streaming and historical event replay."""

import asyncio
import json
from pathlib import Path

import httpx

from app.core.config import ModelSlotConfig
from app.main import create_app
from app.providers.base import LLMGenerationRequest, LLMGenerationResult
from tests.conftest import FakeProviderRegistry, make_test_settings


def _parse_sse_events(raw_stream_text: str) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for block in raw_stream_text.strip().split("\n\n"):
        if not block.strip() or block.strip().startswith(":"):
            continue
        event_name = None
        data_line = None
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line = line.split(":", 1)[1].strip()
        if event_name and data_line:
            events.append({"event": event_name, "payload": json.loads(data_line)})
    return events


async def test_live_sse_stream_and_replay(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)

    async def handler(slot: ModelSlotConfig, _request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            await asyncio.sleep(0.03 * slot.slot_index)
            return LLMGenerationResult(
                content=f"Panelist {slot.slot_index} output",
                provider=slot.provider,
                model=slot.model,
                latency_ms=30,
            )
        await asyncio.sleep(0.02)
        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": ["Agreed"],
                    "contradictions": [],
                    "unique_insights": [],
                    "missing_information": [],
                    "final_answer": "Done",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=20,
        )

    registry = FakeProviderRegistry(handler)
    app = create_app(settings=settings, provider_registry=registry)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            post_resp = await client.post(
                "/api/investigate",
                json={"prompt": "Explain consensus algorithms."},
            )
            assert post_resp.status_code == 202
            inv_id = post_resp.json()["investigation_id"]

            # Live stream until investigation_completed closes the response
            async with client.stream(
                "GET", f"/api/investigate/{inv_id}/stream"
            ) as stream_resp:
                assert stream_resp.status_code == 200
                assert stream_resp.headers["content-type"].startswith("text/event-stream")
                chunks = [chunk async for chunk in stream_resp.aiter_text()]

            live_events = _parse_sse_events("".join(chunks))
            event_names = [e["event"] for e in live_events]
            assert event_names[0] == "investigation_started"
            assert event_names.count("panelist_started") == 3
            assert event_names.count("panelist_completed") == 3
            assert "all_panelists_finished" in event_names
            assert "aggregation_started" in event_names
            assert "aggregation_completed" in event_names
            assert event_names[-1] == "investigation_completed"

            # Order invariant: all_panelists_finished must precede aggregation_started
            assert event_names.index("all_panelists_finished") < event_names.index(
                "aggregation_started"
            )

            # Replay stream after completion should immediately replay all persisted events and close
            replay_resp = await client.get(f"/api/investigate/{inv_id}/stream")
            assert replay_resp.status_code == 200
            replay_events = _parse_sse_events(replay_resp.text)
            assert [e["event"] for e in replay_events] == event_names

            # Verify panelist_completed carries raw_response verbatim for zero-roundtrip UI updates
            p_completed = [e for e in replay_events if e["event"] == "panelist_completed"]
            assert all(
                isinstance(e["payload"]["data"].get("raw_response"), str)
                and "output" in e["payload"]["data"]["raw_response"]
                for e in p_completed
            )

            # Reconnection with Last-Event-ID header only replays newer events
            pivot_id = replay_events[4]["payload"]["id"]
            resumed_resp = await client.get(
                f"/api/investigate/{inv_id}/stream",
                headers={"Last-Event-ID": str(pivot_id)},
            )
            assert resumed_resp.status_code == 200
            resumed_events = _parse_sse_events(resumed_resp.text)
            assert len(resumed_events) == len(replay_events) - 5
            assert all(e["payload"]["id"] > pivot_id for e in resumed_events)

            # Reconnection with ?after_id= query param also resumes cleanly
            resumed_query = await client.get(
                f"/api/investigate/{inv_id}/stream?after_id={pivot_id}"
            )
            assert resumed_query.status_code == 200
            assert len(_parse_sse_events(resumed_query.text)) == len(replay_events) - 5

            # Unknown ID -> 404
            missing_stream = await client.get("/api/investigate/non-existent/stream")
            assert missing_stream.status_code == 404


async def test_transient_live_panelist_chunks_do_not_corrupt_replay(tmp_path: Path) -> None:
    """Verify publish_live sends panelist_chunk frames with id=None while keeping SQLite replay intact."""
    from app.db.session import create_engine_and_sessionmaker, init_db
    from app.services.event_bus import InvestigationEventBus
    from app.db.models import Investigation

    settings = make_test_settings(tmp_path)
    engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
    await init_db(engine)

    inv_id = "inv-stream-chunk"
    async with session_factory() as session:
        session.add(
            Investigation(
                id=inv_id,
                prompt="Stream test",
                status="running_panelists",
                config_snapshot={"panelists": [], "aggregator": {}},
            )
        )
        await session.commit()

    bus = InvestigationEventBus(session_factory=session_factory)
    queue = bus.subscribe(inv_id)
    try:
        ev1 = await bus.publish(inv_id, "panelist_started", {"slot_index": 1})
        bus.publish_live(inv_id, "panelist_chunk", {"slot_index": 1, "delta": "Hel"})
        bus.publish_live(inv_id, "panelist_chunk", {"slot_index": 1, "delta": "lo"})
        ev2 = await bus.publish(inv_id, "investigation_completed", {"status": "completed"})

        q_events = [queue.get_nowait() for _ in range(4)]
        assert [e.event_type for e in q_events] == [
            "panelist_started",
            "panelist_chunk",
            "panelist_chunk",
            "investigation_completed",
        ]
        assert q_events[0].id == ev1.id
        assert q_events[1].id is None
        assert "id:" not in q_events[1].to_sse_frame()
        assert q_events[3].id == ev2.id
    finally:
        bus.unsubscribe(inv_id, queue)
        await engine.dispose()
