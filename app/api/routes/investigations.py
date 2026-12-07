"""Investigation endpoints for starting, querying, listing, and streaming MoA workflows."""

from fastapi import APIRouter, Depends, Header, Query, Response, status
from fastapi.responses import StreamingResponse

from app.api.dependencies import (
    get_app_settings,
    get_event_bus,
    get_investigation_service,
    require_authenticated_user,
)
from app.core.config import Settings
from app.schemas.auth import UserPublicSchema
from app.schemas.investigation import (
    InvestigateAcceptedResponse,
    InvestigateRequest,
    InvestigationDetailResponse,
    InvestigationListResponse,
    InvestigationStatus,
)
from app.services.event_bus import InvestigationEventBus
from app.services.investigation_service import InvestigationService

router = APIRouter(prefix="/api", tags=["Investigations"])


@router.post(
    "/investigate",
    response_model=InvestigateAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a new Multi-Model Mixture-of-Agents investigation",
    description=(
        "Creates an isolated investigation ID, queues concurrent calls to the three "
        "independently configured panelist models with the exact same prompt, and returns "
        "immediately with stream and detail URLs."
    ),
)
async def start_investigation(
    payload: InvestigateRequest,
    service: InvestigationService = Depends(get_investigation_service),
    current_user: UserPublicSchema | None = Depends(require_authenticated_user),
) -> InvestigateAcceptedResponse:
    return await service.create_and_start(
        payload,
        user_id=current_user.id if current_user else None,
    )


@router.get(
    "/investigate/{investigation_id}",
    response_model=InvestigationDetailResponse,
    summary="Get full investigation details",
    description=(
        "Returns the investigation status, preserved verbatim panelist responses, "
        "individual failures/timeouts, and structured aggregator synthesis once available."
    ),
)
async def get_investigation(
    investigation_id: str,
    service: InvestigationService = Depends(get_investigation_service),
    current_user: UserPublicSchema | None = Depends(require_authenticated_user),
) -> InvestigationDetailResponse:
    return await service.get_investigation(
        investigation_id,
        user_id=current_user.id if current_user else None,
    )


@router.get(
    "/investigate/{investigation_id}/stream",
    summary="Stream real-time investigation updates via Server-Sent Events (SSE)",
    description=(
        "Streams historical and live SSE events for an investigation ID: "
        "investigation_started, panelist_started, panelist_completed, panelist_failed, "
        "all_panelists_finished, aggregation_started, aggregation_completed, "
        "aggregation_failed, investigation_completed, and investigation_failed."
    ),
    responses={
        200: {
            "description": "text/event-stream of real-time investigation progress",
            "content": {"text/event-stream": {}},
        },
        404: {"description": "Investigation not found"},
    },
)
async def stream_investigation(
    investigation_id: str,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    after_id: int = Query(default=0, ge=0),
    service: InvestigationService = Depends(get_investigation_service),
    event_bus: InvestigationEventBus = Depends(get_event_bus),
    settings: Settings = Depends(get_app_settings),
    current_user: UserPublicSchema | None = Depends(require_authenticated_user),
) -> StreamingResponse:
    await service.ensure_exists(
        investigation_id,
        user_id=current_user.id if current_user else None,
    )
    resume_after = after_id
    if last_event_id and last_event_id.isdigit():
        resume_after = max(resume_after, int(last_event_id))
    generator = event_bus.stream_events(
        investigation_id,
        after_id=resume_after,
        heartbeat_seconds=settings.sse_heartbeat_seconds,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/investigations",
    response_model=InvestigationListResponse,
    summary="List past and active investigations",
    description="Returns paginated investigation summaries ordered newest first.",
)
async def list_investigations(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status_filter: InvestigationStatus | None = Query(default=None, alias="status"),
    service: InvestigationService = Depends(get_investigation_service),
    current_user: UserPublicSchema | None = Depends(require_authenticated_user),
) -> InvestigationListResponse:
    return await service.list_investigations(
        limit=limit,
        offset=offset,
        status=status_filter,
        user_id=current_user.id if current_user else None,
    )


@router.delete(
    "/investigate/{investigation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a single investigation from history",
)
async def delete_investigation(
    investigation_id: str,
    service: InvestigationService = Depends(get_investigation_service),
    current_user: UserPublicSchema | None = Depends(require_authenticated_user),
) -> Response:
    await service.delete_investigation(
        investigation_id,
        user_id=current_user.id if current_user else None,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/investigations",
    status_code=status.HTTP_200_OK,
    summary="Delete all investigations from caller's history",
)
async def clear_investigations(
    service: InvestigationService = Depends(get_investigation_service),
    current_user: UserPublicSchema | None = Depends(require_authenticated_user),
) -> dict[str, int]:
    deleted_count = await service.clear_investigations(
        user_id=current_user.id if current_user else None,
    )
    return {"deleted_count": deleted_count}
