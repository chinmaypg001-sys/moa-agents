"""FastAPI application factory, lifecycle management, and ASGI entrypoint."""

import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import httpx

from app.api.routes.auth import router as auth_router
from app.api.routes.health import router as health_router
from app.api.routes.investigations import router as investigations_router
from app.api.routes.tts import router as tts_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.db.session import create_engine_and_sessionmaker, init_db
from app.providers.registry import ProviderRegistry
from app.services.auth_service import AuthService
from app.services.event_bus import InvestigationEventBus
from app.services.investigation_service import InvestigationService
from app.services.orchestrator import MoAOrchestrator

logger = logging.getLogger(__name__)

OPENAPI_TAGS = [
    {
        "name": "Authentication",
        "description": "User registration, login, session persistence in SQLite, and logout.",
    },
    {
        "name": "Investigations",
        "description": (
            "Create, inspect, list, and stream Multi-Model Mixture-of-Agents (MoA) "
            "investigations with isolated concurrent panelists and critical synthesis."
        ),
    },
    {
        "name": "Health",
        "description": "Database connectivity and sanitized model readiness checks.",
    },
    {
        "name": "TTS",
        "description": "Regional neural speech synthesis for English, Hindi, Marathi, and Kannada Voice Tutor.",
    },
]


def create_app(
    *,
    settings: Settings | None = None,
    provider_registry: ProviderRegistry | None = None,
) -> FastAPI:
    """Create and configure a modular FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(
        log_level=resolved_settings.log_level,
        secrets=resolved_settings.collect_secret_values(),
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        engine, session_factory = create_engine_and_sessionmaker(
            resolved_settings.database_url
        )
        await init_db(engine)

        http_client = httpx.AsyncClient(
            limits=httpx.Limits(
                max_connections=resolved_settings.http_max_connections,
                max_keepalive_connections=min(
                    20, resolved_settings.http_max_connections
                ),
            ),
            timeout=httpx.Timeout(
                timeout=max(
                    resolved_settings.panelist_timeout_seconds,
                    resolved_settings.aggregator_timeout_seconds,
                ),
                connect=resolved_settings.http_connect_timeout_seconds,
            ),
        )
        registry = provider_registry or ProviderRegistry(http_client=http_client)
        db_write_lock = asyncio.Lock()
        event_bus = InvestigationEventBus(
            session_factory=session_factory,
            db_write_lock=db_write_lock,
        )
        orchestrator = MoAOrchestrator(
            settings=resolved_settings,
            session_factory=session_factory,
            provider_registry=registry,
            event_bus=event_bus,
            db_write_lock=db_write_lock,
        )
        investigation_service = InvestigationService(
            settings=resolved_settings,
            session_factory=session_factory,
            orchestrator=orchestrator,
            db_write_lock=db_write_lock,
        )

        auth_service = AuthService(
            settings=resolved_settings,
            session_factory=session_factory,
            db_write_lock=db_write_lock,
        )

        app_instance.state.settings = resolved_settings
        app_instance.state.engine = engine
        app_instance.state.session_factory = session_factory
        app_instance.state.http_client = http_client
        app_instance.state.provider_registry = registry
        app_instance.state.event_bus = event_bus
        app_instance.state.investigation_service = investigation_service
        app_instance.state.auth_service = auth_service

        logger.info(
            "Application started",
            extra={
                "app_name": resolved_settings.app_name,
                "env": resolved_settings.app_env,
            },
        )
        try:
            yield
        finally:
            await investigation_service.shutdown()
            await http_client.aclose()
            await engine.dispose()
            logger.info("Application shut down cleanly")

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description=(
            "Backend API for a Multi-Model Mixture-of-Agents (MoA) system. "
            "Executes three isolated panelist models simultaneously via asyncio, "
            "waits for all panelists to settle, and synthesizes consensus, "
            "contradictions, unique insights, missing information, and a final answer."
        ),
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "Last-Event-ID"],
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        response.headers.setdefault(
            "Permissions-Policy", "camera=(self), microphone=(self), geolocation=()"
        )
        if request.url.path.startswith("/api/auth"):
            response.headers["Cache-Control"] = "no-store"
        return response

    register_exception_handlers(application)
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(investigations_router)
    application.include_router(tts_router)

    dist_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    index_file = dist_dir / "index.html"
    if index_file.is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            application.mount(
                "/assets",
                StaticFiles(directory=str(assets_dir)),
                name="frontend-assets",
            )

        @application.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith(("api/", "health", "docs", "redoc", "openapi.json")):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist_dir / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and dist_dir.resolve() in candidate.parents
            ):
                return FileResponse(candidate)
            return FileResponse(index_file)

    return application


app = create_app()
