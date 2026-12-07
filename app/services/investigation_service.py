"""Application service for creating, querying, and managing investigations."""

import asyncio
from datetime import datetime, timezone
import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.config import ModelSlotConfig, Settings
from app.core.exceptions import InvalidModelConfigError, InvestigationNotFoundError
from app.db.models import AggregationResult, Investigation, PanelistResponse
from app.providers.base import LLMAttachment
from app.schemas.investigation import (
    InvestigateAcceptedResponse,
    InvestigateRequest,
    InvestigationDetailResponse,
    InvestigationListResponse,
    InvestigationSummaryItem,
    ModelOverride,
)
from app.services.orchestrator import MoAOrchestrator

logger = logging.getLogger(__name__)


class InvestigationService:
    """Manages investigation persistence, model resolution, and background task lifecycle."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        orchestrator: MoAOrchestrator,
        db_write_lock: asyncio.Lock | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._orchestrator = orchestrator
        self._db_write_lock = db_write_lock or asyncio.Lock()
        self._active_tasks: dict[str, asyncio.Task[None]] = {}

    @property
    def active_count(self) -> int:
        return len(self._active_tasks)

    async def create_and_start(
        self,
        payload: InvestigateRequest,
        *,
        user_id: str | None = None,
    ) -> InvestigateAcceptedResponse:
        """Persist a new isolated investigation and launch concurrent execution."""
        panelist_slots = self._resolve_panelist_slots(payload.panelists)
        aggregator_slot = self._resolve_aggregator_slot(payload.aggregator)

        investigation_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc)
        sanitized_snapshot = {
            "panelists": [slot.to_public_dict() for slot in panelist_slots],
            "aggregator": aggregator_slot.to_public_dict(),
            "response_language": payload.response_language,
            "attachments": [
                {"name": att.name, "mime_type": att.mime_type, "kind": att.kind}
                for att in payload.attachments
            ],
        }
        llm_attachments = tuple(
            LLMAttachment(
                name=att.name,
                mime_type=att.mime_type,
                kind=att.kind,
                content_base64=att.content_base64,
                text_content=att.text_content,
            )
            for att in payload.attachments
        )

        async with self._db_write_lock:
            async with self._session_factory() as session:
                investigation = Investigation(
                    id=investigation_id,
                    user_id=user_id,
                    prompt=payload.prompt,
                    status="pending",
                    config_snapshot=sanitized_snapshot,
                    created_at=created_at,
                    updated_at=created_at,
                )
                session.add(investigation)

                for slot in panelist_slots:
                    session.add(
                        PanelistResponse(
                            investigation_id=investigation_id,
                            slot_index=slot.slot_index,
                            label=slot.label,
                            provider=slot.provider,
                            model=slot.model,
                            status="pending",
                        )
                    )

                session.add(
                    AggregationResult(
                        investigation_id=investigation_id,
                        provider=aggregator_slot.provider,
                        model=aggregator_slot.model,
                        status="pending",
                    )
                )
                await session.commit()

        history_turns = tuple(
            (turn.role, turn.content) for turn in payload.conversation_history
        )
        task = asyncio.create_task(
            self._orchestrator.run_investigation(
                investigation_id=investigation_id,
                prompt=payload.prompt,
                panelist_slots=panelist_slots,
                aggregator_slot=aggregator_slot,
                response_language=payload.response_language,
                attachments=llm_attachments,
                conversation_history=history_turns,
            ),
            name=f"moa-investigation-{investigation_id}",
        )
        self._active_tasks[investigation_id] = task
        task.add_done_callback(lambda _t: self._active_tasks.pop(investigation_id, None))

        return InvestigateAcceptedResponse(
            investigation_id=investigation_id,
            status="pending",
            prompt=payload.prompt,
            stream_url=f"/api/investigate/{investigation_id}/stream",
            detail_url=f"/api/investigate/{investigation_id}",
            created_at=created_at,
            panelists=sanitized_snapshot["panelists"],
            aggregator=sanitized_snapshot["aggregator"],
        )

    async def get_investigation(
        self,
        investigation_id: str,
        *,
        user_id: str | None = None,
    ) -> InvestigationDetailResponse:
        """Fetch full investigation state including preserved panelist outputs."""
        async with self._session_factory() as session:
            stmt = (
                select(Investigation)
                .options(
                    selectinload(Investigation.panelists),
                    selectinload(Investigation.aggregation),
                )
                .where(Investigation.id == investigation_id)
            )
            if user_id is not None:
                stmt = stmt.where(Investigation.user_id == user_id)
            result = await session.execute(stmt)
            investigation = result.scalar_one_or_none()
            if investigation is None:
                raise InvestigationNotFoundError(investigation_id)
            return InvestigationDetailResponse.model_validate(investigation)

    async def ensure_exists(
        self,
        investigation_id: str,
        *,
        user_id: str | None = None,
    ) -> None:
        """Verify an investigation exists (and belongs to user if scoped) before streaming."""
        async with self._session_factory() as session:
            stmt = select(Investigation.id).where(Investigation.id == investigation_id)
            if user_id is not None:
                stmt = stmt.where(Investigation.user_id == user_id)
            result = await session.execute(stmt)
            if result.scalar_one_or_none() is None:
                raise InvestigationNotFoundError(investigation_id)

    async def list_investigations(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        status: str | None = None,
        user_id: str | None = None,
    ) -> InvestigationListResponse:
        """Return paginated investigations ordered newest first."""
        async with self._session_factory() as session:
            count_stmt = select(func.count(Investigation.id))
            query_stmt = (
                select(Investigation)
                .options(
                    selectinload(Investigation.panelists),
                    selectinload(Investigation.aggregation),
                )
                .order_by(Investigation.created_at.desc(), Investigation.id.desc())
                .limit(limit)
                .offset(offset)
            )

            if user_id is not None:
                count_stmt = count_stmt.where(Investigation.user_id == user_id)
                query_stmt = query_stmt.where(Investigation.user_id == user_id)

            if status is not None:
                count_stmt = count_stmt.where(Investigation.status == status)
                query_stmt = query_stmt.where(Investigation.status == status)

            total = (await session.execute(count_stmt)).scalar_one()
            rows = (await session.execute(query_stmt)).scalars().all()

        items = [
            InvestigationSummaryItem(
                id=row.id,
                prompt=row.prompt,
                status=row.status,  # type: ignore[arg-type]
                successful_panelists=sum(
                    1 for p in row.panelists if p.status == "completed"
                ),
                total_panelists=len(row.panelists),
                has_aggregation=(
                    row.aggregation is not None
                    and row.aggregation.status == "completed"
                ),
                created_at=row.created_at,
                completed_at=row.completed_at,
            )
            for row in rows
        ]
        return InvestigationListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    async def _cancel_active_task(self, investigation_id: str) -> None:
        task = self._active_tasks.pop(investigation_id, None)
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def delete_investigation(
        self,
        investigation_id: str,
        *,
        user_id: str | None = None,
    ) -> None:
        """Delete one investigation (and cascaded panelists/aggregation/events)."""
        async with self._session_factory() as session:
            stmt = select(Investigation.id).where(Investigation.id == investigation_id)
            if user_id is not None:
                stmt = stmt.where(Investigation.user_id == user_id)
            found_id = (await session.execute(stmt)).scalar_one_or_none()
            if found_id is None:
                raise InvestigationNotFoundError(investigation_id)

        await self._cancel_active_task(investigation_id)

        async with self._db_write_lock:
            async with self._session_factory() as session:
                stmt = select(Investigation).where(Investigation.id == investigation_id)
                if user_id is not None:
                    stmt = stmt.where(Investigation.user_id == user_id)
                row = (await session.execute(stmt)).scalar_one_or_none()
                if row is not None:
                    await session.delete(row)
                    await session.commit()

    async def clear_investigations(self, *, user_id: str | None = None) -> int:
        """Delete all investigations belonging to the caller (or all when unauthenticated)."""
        async with self._session_factory() as session:
            stmt = select(Investigation.id)
            if user_id is not None:
                stmt = stmt.where(Investigation.user_id == user_id)
            ids = list((await session.execute(stmt)).scalars().all())

        for inv_id in ids:
            await self._cancel_active_task(inv_id)

        if not ids:
            return 0

        async with self._db_write_lock:
            async with self._session_factory() as session:
                stmt = select(Investigation)
                if user_id is not None:
                    stmt = stmt.where(Investigation.user_id == user_id)
                rows = (await session.execute(stmt)).scalars().all()
                count = len(rows)
                for row in rows:
                    await session.delete(row)
                await session.commit()
                return count

    async def shutdown(self) -> None:
        """Cancel and await any active background investigations during shutdown."""
        if not self._active_tasks:
            return
        tasks = list(self._active_tasks.values())
        logger.info("Shutting down active investigations", extra={"count": len(tasks)})
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._active_tasks.clear()

    def _resolve_panelist_slots(
        self, overrides: list[ModelOverride] | None
    ) -> list[ModelSlotConfig]:
        defaults = self._settings.get_panelist_configs()
        if overrides is None:
            return defaults
        if not (1 <= len(overrides) <= 5):
            raise InvalidModelConfigError(
                "Between 1 and 5 panelist configurations are supported."
            )
        resolved: list[ModelSlotConfig] = []
        for idx, override in enumerate(overrides, start=1):
            if idx <= len(defaults):
                resolved.append(self._apply_override(defaults[idx - 1], override))
            else:
                provider = override.provider or "openai"
                resolved.append(
                    ModelSlotConfig(
                        role="panelist",
                        slot_index=idx,
                        label=override.label or f"Panelist {idx}",
                        provider=provider,
                        model=override.model or "gpt-4o-mini",
                        base_url=None,
                        api_key=self._settings.resolve_api_key(provider),
                        temperature=(
                            override.temperature
                            if override.temperature is not None
                            else 0.7
                        ),
                        max_tokens=(
                            override.max_tokens
                            if override.max_tokens is not None
                            else 2048
                        ),
                    )
                )
        return resolved

    def _resolve_aggregator_slot(
        self, override: ModelOverride | None
    ) -> ModelSlotConfig:
        default_slot = self._settings.get_aggregator_config()
        if override is None:
            return default_slot
        return self._apply_override(default_slot, override)

    def _apply_override(
        self, base: ModelSlotConfig, override: ModelOverride
    ) -> ModelSlotConfig:
        provider = override.provider or base.provider
        # Always resolve API keys and base URLs strictly from server-side config
        if override.provider and override.provider != base.provider:
            api_key = self._settings.resolve_api_key(provider)
            base_url = None
        else:
            api_key = base.api_key
            base_url = base.base_url

        return ModelSlotConfig(
            role=base.role,
            slot_index=base.slot_index,
            label=override.label or base.label,
            provider=provider,
            model=override.model or base.model,
            base_url=base_url,
            api_key=api_key,
            temperature=(
                override.temperature
                if override.temperature is not None
                else base.temperature
            ),
            max_tokens=(
                override.max_tokens
                if override.max_tokens is not None
                else base.max_tokens
            ),
        )
