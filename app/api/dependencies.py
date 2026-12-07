"""FastAPI dependency providers pulling initialized services from app state."""

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import AuthenticationError
from app.schemas.auth import UserPublicSchema
from app.services.auth_service import AuthService
from app.services.event_bus import InvestigationEventBus
from app.services.investigation_service import InvestigationService


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.session_factory


def get_investigation_service(request: Request) -> InvestigationService:
    return request.app.state.investigation_service


def get_event_bus(request: Request) -> InvestigationEventBus:
    return request.app.state.event_bus


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def extract_session_token(request: Request, settings: Settings) -> str | None:
    """Extract session token from HttpOnly cookie or Authorization: Bearer header."""
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
        if candidate:
            return candidate
    cookie_token = request.cookies.get(settings.session_cookie_name)
    if cookie_token and cookie_token.strip():
        return cookie_token.strip()
    return None


async def require_authenticated_user(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> UserPublicSchema | None:
    """Enforce session authentication when auth_required is enabled."""
    raw_token = extract_session_token(request, settings)
    if raw_token:
        return await auth_service.authenticate_token(raw_token)
    if settings.auth_required:
        raise AuthenticationError("Authentication required. Please sign in.")
    return None
