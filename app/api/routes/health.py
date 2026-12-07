"""Health check endpoint."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.dependencies import (
    get_app_settings,
    get_investigation_service,
    get_session_factory,
)
from app.core.config import ProviderName, Settings
from app.db.session import check_db_health
from app.schemas.health import (
    HealthResponse,
    ProviderCatalogEntry,
    SlotHealthStatus,
)
from app.services.investigation_service import InvestigationService

router = APIRouter(tags=["Health"])

PROVIDER_CATALOG: tuple[tuple[ProviderName, str, list[str]], ...] = (
    ("openai", "OpenAI", ["gpt-4o-mini", "gpt-4o", "o3-mini"]),
    (
        "gemini",
        "Gemini",
        [
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite-preview",
            "gemini-3.1-flash-lite",
            "gemini-flash-lite-latest",
        ],
    ),
    ("deepseek", "DeepSeek", ["deepseek-chat", "deepseek-reasoner"]),
    (
        "perplexity",
        "Perplexity",
        ["sonar-pro", "sonar", "sonar-reasoning-pro"],
    ),
    (
        "openrouter",
        "OpenRouter",
        ["openai/gpt-4o-mini", "deepseek/deepseek-chat"],
    ),
    ("groq", "Groq", ["llama-3.3-70b-versatile", "mixtral-8x7b-32768"]),
    (
        "together",
        "Together",
        ["meta-llama/Llama-3.3-70B-Instruct-Turbo"],
    ),
    ("openai_compatible", "Ollama (Local Unlimited)", ["llama3.1:8b", "llama3.2:3b", "qwen2.5:1.5b"]),
)


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Service health and sanitized model readiness",
    description=(
        "Verifies SQLite database connectivity, reports active background investigations, "
        "and exposes whether each configured panelist/aggregator slot has credentials configured "
        "without ever revealing API keys."
    ),
)
async def health_check(
    response: Response,
    settings: Settings = Depends(get_app_settings),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    service: InvestigationService = Depends(get_investigation_service),
) -> HealthResponse:
    db_ok = False
    try:
        db_ok = await check_db_health(session_factory)
    except Exception:
        db_ok = False

    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    slots = [*settings.get_panelist_configs(), settings.get_aggregator_config()]
    models = sorted(
        [
            SlotHealthStatus(
                role=slot.role,
                slot_index=slot.slot_index,
                label=slot.label,
                provider=slot.provider,
                model=slot.model,
                configured=slot.has_api_key() or slot.provider == "openai_compatible",
            )
            for slot in slots
        ],
        key=lambda item: (not item.configured, item.role == "aggregator", item.slot_index),
    )

    active_configured_providers = {
        m.provider for m in models if m.configured
    }
    providers = sorted(
        [
            ProviderCatalogEntry(
                provider=provider_id,
                display_name=display_name,
                configured=(
                    settings.resolve_api_key(provider_id) is not None
                    or provider_id == "openai_compatible"
                ),
                models=model_list,
            )
            for provider_id, display_name, model_list in PROVIDER_CATALOG
        ],
        key=lambda entry: (
            entry.provider not in active_configured_providers,
            not entry.configured,
        ),
    )

    return HealthResponse(
        status="healthy" if db_ok else "degraded",
        app_name=settings.app_name,
        version=settings.app_version,
        database="connected" if db_ok else "error",
        timestamp=datetime.now(timezone.utc),
        active_investigations=service.active_count,
        models=models,
        providers=providers,
    )
