"""Per-investigation SSE event bus backed by SQLite event log for replay and live streaming."""

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Investigation, InvestigationEvent

logger = logging.getLogger(__name__)

TERMINAL_EVENTS = frozenset({"investigation_completed", "investigation_failed"})
TERMINAL_STATUSES = frozenset({"completed", "failed"})


@dataclass(frozen=True)
class StreamEvent:
    """Serialized event delivered to SSE subscribers."""

    id: int | None
    investigation_id: str
    event_type: str
    payload: dict[str, Any]
    created_at: datetime

    def to_sse_frame(self) -> str:
        """Format event according to the Server-Sent Events specification."""
        body = {
            "id": self.id,
            "investigation_id": self.investigation_id,
            "event": self.event_type,
            "timestamp": self.created_at.isoformat(),
            "data": self.payload,
        }
        id_line = f"id: {self.id}\n" if self.id is not None else ""
        return (
            f"{id_line}"
            f"event: {self.event_type}\n"
            f"data: {json.dumps(body, ensure_ascii=False)}\n\n"
        )


class InvestigationEventBus:
    """Thread/task-safe asyncio pub/sub paired with persistent SQLite event storage."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        db_write_lock: asyncio.Lock | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._db_write_lock = db_write_lock or asyncio.Lock()
        self._subscribers: dict[str, set[asyncio.Queue[StreamEvent]]] = defaultdict(set)

    async def publish(
        self,
        investigation_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> StreamEvent:
        """Persist event to SQLite and broadcast immediately to active subscribers."""
        created_at = datetime.now(timezone.utc)
        async with self._db_write_lock:
            async with self._session_factory() as session:
                row = InvestigationEvent(
                    investigation_id=investigation_id,
                    event_type=event_type,
                    payload=payload,
                    created_at=created_at,
                )
                session.add(row)
                await session.commit()
                await session.refresh(row)
                event = StreamEvent(
                    id=row.id,
                    investigation_id=investigation_id,
                    event_type=event_type,
                    payload=payload,
                    created_at=row.created_at,
                )

        self._broadcast(investigation_id, event)
        return event

    def publish_live(
        self,
        investigation_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """Broadcast a transient live SSE chunk without writing to SQLite."""
        event = StreamEvent(
            id=None,
            investigation_id=investigation_id,
            event_type=event_type,
            payload=payload,
            created_at=datetime.now(timezone.utc),
        )
        self._broadcast(investigation_id, event)

    def _broadcast(self, investigation_id: str, event: StreamEvent) -> None:
        subscribers = list(self._subscribers.get(investigation_id, ()))
        for queue in subscribers:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning(
                    "Dropping slow SSE subscriber queue",
                    extra={"investigation_id": investigation_id},
                )
                self.unsubscribe(investigation_id, queue)

    def subscribe(self, investigation_id: str) -> asyncio.Queue[StreamEvent]:
        """Register a bounded live subscriber queue for an investigation."""
        queue: asyncio.Queue[StreamEvent] = asyncio.Queue(maxsize=256)
        self._subscribers[investigation_id].add(queue)
        return queue

    def unsubscribe(
        self, investigation_id: str, queue: asyncio.Queue[StreamEvent]
    ) -> None:
        """Remove subscriber queue cleanly."""
        queues = self._subscribers.get(investigation_id)
        if not queues:
            return
        queues.discard(queue)
        if not queues:
            self._subscribers.pop(investigation_id, None)

    async def stream_events(
        self,
        investigation_id: str,
        *,
        after_id: int = 0,
        heartbeat_seconds: float = 15.0,
    ):
        """Yield historical events (after after_id) followed by live events until completion."""
        queue = self.subscribe(investigation_id)
        last_event_id = max(0, after_id)
        seen_terminal = False

        try:
            async with self._session_factory() as session:
                inv_result = await session.execute(
                    select(Investigation.status).where(
                        Investigation.id == investigation_id
                    )
                )
                inv_status = inv_result.scalar_one_or_none()

                rows_result = await session.execute(
                    select(InvestigationEvent)
                    .where(
                        InvestigationEvent.investigation_id == investigation_id,
                        InvestigationEvent.id > last_event_id,
                    )
                    .order_by(InvestigationEvent.id.asc())
                )
                historical_rows = rows_result.scalars().all()

            for row in historical_rows:
                event = StreamEvent(
                    id=row.id,
                    investigation_id=row.investigation_id,
                    event_type=row.event_type,
                    payload=row.payload,
                    created_at=row.created_at,
                )
                last_event_id = max(last_event_id, event.id)
                yield event.to_sse_frame()
                if event.event_type in TERMINAL_EVENTS:
                    seen_terminal = True

            if seen_terminal or (inv_status in TERMINAL_STATUSES and not queue.qsize()):
                return

            while True:
                try:
                    event = await asyncio.wait_for(
                        queue.get(), timeout=heartbeat_seconds
                    )
                except asyncio.TimeoutError:
                    # Emit SSE comment heartbeat and check if DB reached terminal state
                    yield ": heartbeat\n\n"
                    async with self._session_factory() as session:
                        status_res = await session.execute(
                            select(Investigation.status).where(
                                Investigation.id == investigation_id
                            )
                        )
                        current_status = status_res.scalar_one_or_none()
                    if current_status in TERMINAL_STATUSES and queue.empty():
                        break
                    continue

                if event.id is not None:
                    if event.id <= last_event_id:
                        continue
                    last_event_id = event.id
                yield event.to_sse_frame()
                if event.event_type in TERMINAL_EVENTS:
                    break
        finally:
            self.unsubscribe(investigation_id, queue)
