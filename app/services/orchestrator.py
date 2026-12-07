"""Core Mixture-of-Agents (MoA) async orchestration engine."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import ModelSlotConfig, Settings
from app.core.exceptions import (
    ProviderCallError,
    ProviderEmptyResponseError,
    ProviderTimeoutError,
)
from app.core.logging import SecretRedactor, investigation_id_ctx
from app.db.models import AggregationResult, Investigation, PanelistResponse
from app.providers.base import LLMAttachment, LLMGenerationRequest, LLMMessage
from app.providers.registry import ProviderRegistry
from app.services.aggregator_prompt import (
    FailedPanelistSummary,
    LANGUAGE_LABELS,
    SuccessfulPanelistInput,
    build_aggregator_messages,
    parse_aggregation_response,
)
from app.services.event_bus import InvestigationEventBus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _PanelistOutcome:
    """Internal immutable result returned by an isolated panelist coroutine."""

    slot_index: int
    label: str
    provider: str
    model: str
    status: str
    raw_response: str | None
    error_code: str | None
    error_message: str | None


class MoAOrchestrator:
    """Coordinates isolated concurrent panelists, a hard barrier, and synthesis."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        provider_registry: ProviderRegistry,
        event_bus: InvestigationEventBus,
        db_write_lock: asyncio.Lock | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._provider_registry = provider_registry
        self._event_bus = event_bus
        self._db_write_lock = db_write_lock or asyncio.Lock()
        self._redactor = SecretRedactor(settings.collect_secret_values())

    async def run_investigation(
        self,
        *,
        investigation_id: str,
        prompt: str,
        panelist_slots: list[ModelSlotConfig],
        aggregator_slot: ModelSlotConfig,
        response_language: str = "en",
        attachments: tuple[LLMAttachment, ...] = (),
        conversation_history: tuple[tuple[str, str], ...] = (),
    ) -> None:
        """Execute the full MoA workflow for one isolated investigation ID."""
        token = investigation_id_ctx.set(investigation_id)
        try:
            await self._update_investigation(
                investigation_id,
                status="running_panelists",
            )
            await self._event_bus.publish(
                investigation_id,
                "investigation_started",
                {
                    "panelist_count": len(panelist_slots),
                    "panelists": [slot.to_public_dict() for slot in panelist_slots],
                    "aggregator": aggregator_slot.to_public_dict(),
                },
            )
            logger.info(
                "Investigation started",
                extra={"event": "investigation_started", "panelist_count": len(panelist_slots)},
            )

            # Launch all panelists simultaneously; each task receives only the original prompt
            # and its own slot config so no panelist can access another panelist's output.
            panelist_coros = [
                self._execute_panelist(
                    investigation_id=investigation_id,
                    slot=slot,
                    original_prompt=prompt,
                    response_language=response_language,
                    attachments=attachments,
                    conversation_history=conversation_history,
                )
                for slot in panelist_slots
            ]
            outcomes: list[_PanelistOutcome] = list(
                await asyncio.gather(*panelist_coros)
            )

            # Hard barrier: aggregation cannot start until ALL panelist tasks finish or fail.
            successful = [
                SuccessfulPanelistInput(
                    slot_index=o.slot_index,
                    label=o.label,
                    provider=o.provider,
                    model=o.model,
                    raw_response=o.raw_response,
                )
                for o in outcomes
                if o.status == "completed" and o.raw_response is not None
            ]
            failed = [
                FailedPanelistSummary(
                    slot_index=o.slot_index,
                    label=o.label,
                    provider=o.provider,
                    model=o.model,
                    status=o.status,
                    error_message=o.error_message,
                )
                for o in outcomes
                if o.status != "completed"
            ]

            await self._event_bus.publish(
                investigation_id,
                "all_panelists_finished",
                {
                    "total": len(outcomes),
                    "succeeded": len(successful),
                    "failed": len(failed),
                    "statuses": [
                        {
                            "slot_index": o.slot_index,
                            "label": o.label,
                            "status": o.status,
                        }
                        for o in outcomes
                    ],
                },
            )
            logger.info(
                "All panelists finished",
                extra={
                    "event": "all_panelists_finished",
                    "succeeded": len(successful),
                    "failed": len(failed),
                },
            )

            if not successful:
                error_msg = (
                    "All panelist models failed, timed out, or returned empty responses; "
                    "aggregation could not proceed."
                )
                await self._update_aggregation(
                    investigation_id,
                    status="skipped",
                    error_code="no_successful_panelists",
                    error_message=error_msg,
                    completed_at=datetime.now(timezone.utc),
                )
                await self._update_investigation(
                    investigation_id,
                    status="failed",
                    error_message=error_msg,
                    completed_at=datetime.now(timezone.utc),
                )
                await self._event_bus.publish(
                    investigation_id,
                    "aggregation_skipped",
                    {"reason": error_msg},
                )
                await self._event_bus.publish(
                    investigation_id,
                    "investigation_failed",
                    {"error_code": "no_successful_panelists", "message": error_msg},
                )
                return

            if len(panelist_slots) == 1 and len(successful) == 1:
                await self._event_bus.publish(
                    investigation_id,
                    "aggregation_started",
                    {
                        "provider": successful[0].provider,
                        "model": successful[0].model,
                        "successful_panelists": 1,
                        "failed_panelists": 0,
                    },
                )
                await self._persist_and_publish_aggregation_success(
                    investigation_id=investigation_id,
                    provider=successful[0].provider,
                    model=successful[0].model,
                    latency_ms=0,
                    token_usage=None,
                    raw_response=successful[0].raw_response,
                    consensus=[],
                    contradictions=[],
                    unique_insights=[],
                    missing_information=[],
                    final_answer=successful[0].raw_response,
                    successful=successful,
                    failed=failed,
                )
                return

            await self._execute_aggregation(
                investigation_id=investigation_id,
                original_prompt=prompt,
                aggregator_slot=aggregator_slot,
                successful=successful,
                failed=failed,
                response_language=response_language,
                attachments=attachments,
                conversation_history=conversation_history,
            )
        except asyncio.CancelledError:
            logger.warning("Investigation task cancelled")
            try:
                await asyncio.shield(self._mark_cancelled(investigation_id))
            except Exception:
                logger.exception("Failed to persist cancellation state")
            raise
        except Exception as exc:
            logger.exception("Unexpected error during investigation orchestration", exc_info=exc)
            error_msg = f"Unexpected orchestration failure: {type(exc).__name__}"
            await self._update_investigation(
                investigation_id,
                status="failed",
                error_message=error_msg,
                completed_at=datetime.now(timezone.utc),
            )
            await self._event_bus.publish(
                investigation_id,
                "investigation_failed",
                {"error_code": "orchestration_error", "message": error_msg},
            )
        finally:
            investigation_id_ctx.reset(token)

    async def _execute_panelist(
        self,
        *,
        investigation_id: str,
        slot: ModelSlotConfig,
        original_prompt: str,
        response_language: str = "en",
        attachments: tuple[LLMAttachment, ...] = (),
        conversation_history: tuple[tuple[str, str], ...] = (),
    ) -> _PanelistOutcome:
        """Execute a single isolated panelist model call once."""
        started_at = datetime.now(timezone.utc)
        await self._update_panelist(
            investigation_id,
            slot.slot_index,
            status="running",
            started_at=started_at,
        )
        await self._event_bus.publish(
            investigation_id,
            "panelist_started",
            {
                "slot_index": slot.slot_index,
                "label": slot.label,
                "provider": slot.provider,
                "model": slot.model,
            },
        )

        history_messages = tuple(
            LLMMessage(role=role, content=content)  # type: ignore[arg-type]
            for role, content in conversation_history
        )
        user_message = LLMMessage(
            role="user",
            content=original_prompt,
            attachments=attachments,
        )
        core_rules = (
            "Answer ONLY the latest user message directly, accurately, and factually. "
            "Treat earlier conversation turns strictly as optional background context—never repeat or drift back to an earlier topic if the latest message asks something new. "
            "If the latest input is unclear, a typo, or lacks context, ask a brief clarifying question instead of inventing an unrelated answer. "
            "If you are not sure about a fact, state clearly what you know and do not fabricate names, facts, or details."
        )
        if response_language != "en":
            lang_label = LANGUAGE_LABELS.get(response_language, "English")
            system_content = (
                f"{core_rules}\n"
                f"CRITICAL LANGUAGE REQUIREMENT: Write your ENTIRE response exclusively in {lang_label} "
                f"using its native script. Do not answer in English prose even if the prompt uses English words."
            )
            messages: tuple[LLMMessage, ...] = (
                LLMMessage(role="system", content=system_content),
                *history_messages,
                user_message,
            )
        elif history_messages or attachments:
            messages = (
                LLMMessage(role="system", content=core_rules),
                *history_messages,
                user_message,
            )
        else:
            messages = (user_message,)

        request = LLMGenerationRequest(
            model=slot.model,
            messages=messages,
            temperature=slot.temperature,
            max_tokens=slot.max_tokens,
            response_format_json=False,
        )

        async def _emit_chunk(delta: str) -> None:
            self._event_bus.publish_live(
                investigation_id,
                "panelist_chunk",
                {"slot_index": slot.slot_index, "delta": delta},
            )

        try:
            provider = self._provider_registry.build_provider(slot)
            result = await provider.generate_stream(
                request,
                timeout_seconds=self._settings.panelist_timeout_seconds,
                on_chunk=_emit_chunk,
            )
        except ProviderTimeoutError as exc:
            return await self._record_panelist_failure(
                investigation_id=investigation_id,
                slot=slot,
                status="timed_out",
                error_code=exc.error_code,
                error_message=exc.message,
            )
        except ProviderEmptyResponseError as exc:
            return await self._record_panelist_failure(
                investigation_id=investigation_id,
                slot=slot,
                status="empty",
                error_code=exc.error_code,
                error_message=exc.message,
            )
        except ProviderCallError as exc:
            return await self._record_panelist_failure(
                investigation_id=investigation_id,
                slot=slot,
                status="failed",
                error_code=exc.error_code,
                error_message=exc.message,
            )
        except Exception as exc:
            logger.exception(
                "Unhandled exception in panelist execution",
                extra={"slot_index": slot.slot_index, "provider": slot.provider},
                exc_info=exc,
            )
            return await self._record_panelist_failure(
                investigation_id=investigation_id,
                slot=slot,
                status="failed",
                error_code="unexpected_panelist_error",
                error_message=f"Unexpected error: {type(exc).__name__}",
            )

        completed_at = datetime.now(timezone.utc)
        await self._update_panelist(
            investigation_id,
            slot.slot_index,
            status="completed",
            raw_response=result.content,
            latency_ms=result.latency_ms,
            token_usage=result.token_usage,
            completed_at=completed_at,
        )
        await self._event_bus.publish(
            investigation_id,
            "panelist_completed",
            {
                "slot_index": slot.slot_index,
                "label": slot.label,
                "provider": slot.provider,
                "model": slot.model,
                "raw_response": result.content,
                "latency_ms": result.latency_ms,
                "token_usage": result.token_usage,
                "response_length": len(result.content),
            },
        )
        logger.info(
            "Panelist completed",
            extra={
                "event": "panelist_completed",
                "slot_index": slot.slot_index,
                "provider": slot.provider,
                "model": slot.model,
                "latency_ms": result.latency_ms,
            },
        )
        return _PanelistOutcome(
            slot_index=slot.slot_index,
            label=slot.label,
            provider=slot.provider,
            model=slot.model,
            status="completed",
            raw_response=result.content,
            error_code=None,
            error_message=None,
        )

    async def _record_panelist_failure(
        self,
        *,
        investigation_id: str,
        slot: ModelSlotConfig,
        status: str,
        error_code: str,
        error_message: str,
    ) -> _PanelistOutcome:
        completed_at = datetime.now(timezone.utc)
        safe_message = str(self._redactor.redact(error_message))
        await self._update_panelist(
            investigation_id,
            slot.slot_index,
            status=status,
            error_code=error_code,
            error_message=safe_message,
            completed_at=completed_at,
        )
        await self._event_bus.publish(
            investigation_id,
            "panelist_failed",
            {
                "slot_index": slot.slot_index,
                "label": slot.label,
                "provider": slot.provider,
                "model": slot.model,
                "status": status,
                "error_code": error_code,
                "error_message": safe_message,
            },
        )
        logger.warning(
            "Panelist failed",
            extra={
                "event": "panelist_failed",
                "slot_index": slot.slot_index,
                "provider": slot.provider,
                "model": slot.model,
                "status": status,
                "error_code": error_code,
            },
        )
        return _PanelistOutcome(
            slot_index=slot.slot_index,
            label=slot.label,
            provider=slot.provider,
            model=slot.model,
            status=status,
            raw_response=None,
            error_code=error_code,
            error_message=safe_message,
        )

    async def _execute_aggregation(
        self,
        *,
        investigation_id: str,
        original_prompt: str,
        aggregator_slot: ModelSlotConfig,
        successful: list[SuccessfulPanelistInput],
        failed: list[FailedPanelistSummary],
        response_language: str = "en",
        attachments: tuple[LLMAttachment, ...] = (),
        conversation_history: tuple[tuple[str, str], ...] = (),
    ) -> None:
        started_at = datetime.now(timezone.utc)
        await self._update_investigation(investigation_id, status="aggregating")
        await self._update_aggregation(
            investigation_id,
            status="running",
            started_at=started_at,
        )
        await self._event_bus.publish(
            investigation_id,
            "aggregation_started",
            {
                "provider": aggregator_slot.provider,
                "model": aggregator_slot.model,
                "successful_panelists": len(successful),
                "failed_panelists": len(failed),
            },
        )

        messages = build_aggregator_messages(
            original_prompt=original_prompt,
            successful_panelists=successful,
            failed_panelists=failed,
            response_language=response_language,
            attachments=attachments,
            conversation_history=conversation_history,
        )
        request = LLMGenerationRequest(
            model=aggregator_slot.model,
            messages=messages,
            temperature=aggregator_slot.temperature,
            max_tokens=aggregator_slot.max_tokens,
            response_format_json=True,
        )

        try:
            provider = self._provider_registry.build_provider(aggregator_slot)
            result = await provider.generate(
                request,
                timeout_seconds=self._settings.aggregator_timeout_seconds,
            )
        except ProviderCallError as exc:
            await self._record_aggregation_failure(
                investigation_id=investigation_id,
                error_code=exc.error_code,
                error_message=exc.message,
            )
            return
        except Exception as exc:
            logger.exception("Unhandled error in aggregator execution", exc_info=exc)
            await self._record_aggregation_failure(
                investigation_id=investigation_id,
                error_code="unexpected_aggregator_error",
                error_message=f"Unexpected error: {type(exc).__name__}",
            )
            return

        parsed = parse_aggregation_response(result.content)
        await self._persist_and_publish_aggregation_success(
            investigation_id=investigation_id,
            provider=aggregator_slot.provider,
            model=aggregator_slot.model,
            latency_ms=result.latency_ms,
            token_usage=result.token_usage,
            raw_response=result.content,
            consensus=parsed.consensus,
            contradictions=parsed.contradictions,
            unique_insights=parsed.unique_insights,
            missing_information=parsed.missing_information,
            final_answer=parsed.final_answer,
            successful=successful,
            failed=failed,
        )

    async def _persist_and_publish_aggregation_success(
        self,
        *,
        investigation_id: str,
        provider: str,
        model: str,
        latency_ms: int,
        token_usage: dict[str, int] | None,
        raw_response: str,
        consensus: list[str],
        contradictions: list[str],
        unique_insights: list[str],
        missing_information: list[str],
        final_answer: str,
        successful: list[SuccessfulPanelistInput],
        failed: list[FailedPanelistSummary],
    ) -> None:
        completed_at = datetime.now(timezone.utc)
        await self._update_aggregation(
            investigation_id,
            status="completed",
            consensus=consensus,
            contradictions=contradictions,
            unique_insights=unique_insights,
            missing_information=missing_information,
            final_answer=final_answer,
            raw_response=raw_response,
            latency_ms=latency_ms,
            token_usage=token_usage,
            completed_at=completed_at,
        )
        await self._update_investigation(
            investigation_id,
            status="completed",
            completed_at=completed_at,
        )
        await self._event_bus.publish(
            investigation_id,
            "aggregation_completed",
            {
                "provider": provider,
                "model": model,
                "latency_ms": latency_ms,
                "token_usage": token_usage,
                "consensus": consensus,
                "contradictions": contradictions,
                "unique_insights": unique_insights,
                "missing_information": missing_information,
                "final_answer": final_answer,
            },
        )
        await self._event_bus.publish(
            investigation_id,
            "investigation_completed",
            {
                "status": "completed",
                "successful_panelists": len(successful),
                "failed_panelists": len(failed),
                "completed_at": completed_at.isoformat(),
            },
        )
        logger.info(
            "Investigation completed",
            extra={
                "event": "investigation_completed",
                "latency_ms": latency_ms,
                "successful_panelists": len(successful),
            },
        )

    async def _record_aggregation_failure(
        self,
        *,
        investigation_id: str,
        error_code: str,
        error_message: str,
    ) -> None:
        completed_at = datetime.now(timezone.utc)
        safe_message = str(self._redactor.redact(error_message))
        await self._update_aggregation(
            investigation_id,
            status="failed",
            error_code=error_code,
            error_message=safe_message,
            completed_at=completed_at,
        )
        await self._update_investigation(
            investigation_id,
            status="failed",
            error_message=safe_message,
            completed_at=completed_at,
        )
        await self._event_bus.publish(
            investigation_id,
            "aggregation_failed",
            {"error_code": error_code, "error_message": safe_message},
        )
        await self._event_bus.publish(
            investigation_id,
            "investigation_failed",
            {"error_code": error_code, "message": safe_message},
        )
        logger.warning(
            "Aggregation failed",
            extra={"event": "aggregation_failed", "error_code": error_code},
        )

    async def _mark_cancelled(self, investigation_id: str) -> None:
        now = datetime.now(timezone.utc)
        cancel_msg = "Investigation was cancelled during server shutdown."
        async with self._db_write_lock:
            async with self._session_factory() as session:
                await session.execute(
                    update(Investigation)
                    .where(Investigation.id == investigation_id)
                    .values(status="failed", error_message=cancel_msg, completed_at=now, updated_at=now)
                )
                await session.execute(
                    update(PanelistResponse)
                    .where(
                        PanelistResponse.investigation_id == investigation_id,
                        PanelistResponse.status.in_(("pending", "running")),
                    )
                    .values(
                        status="failed",
                        error_code="cancelled",
                        error_message=cancel_msg,
                        completed_at=now,
                    )
                )
                await session.execute(
                    update(AggregationResult)
                    .where(
                        AggregationResult.investigation_id == investigation_id,
                        AggregationResult.status.in_(("pending", "running")),
                    )
                    .values(
                        status="failed",
                        error_code="cancelled",
                        error_message=cancel_msg,
                        completed_at=now,
                    )
                )
                await session.commit()

    async def _update_investigation(
        self,
        investigation_id: str,
        **fields: object,
    ) -> None:
        fields["updated_at"] = datetime.now(timezone.utc)
        async with self._db_write_lock:
            async with self._session_factory() as session:
                await session.execute(
                    update(Investigation)
                    .where(Investigation.id == investigation_id)
                    .values(**fields)
                )
                await session.commit()

    async def _update_panelist(
        self,
        investigation_id: str,
        slot_index: int,
        **fields: object,
    ) -> None:
        async with self._db_write_lock:
            async with self._session_factory() as session:
                await session.execute(
                    update(PanelistResponse)
                    .where(
                        PanelistResponse.investigation_id == investigation_id,
                        PanelistResponse.slot_index == slot_index,
                    )
                    .values(**fields)
                )
                await session.commit()

    async def _update_aggregation(
        self,
        investigation_id: str,
        **fields: object,
    ) -> None:
        async with self._db_write_lock:
            async with self._session_factory() as session:
                await session.execute(
                    update(AggregationResult)
                    .where(AggregationResult.investigation_id == investigation_id)
                    .values(**fields)
                )
                await session.commit()
