"""Authentication endpoints backed by SQLite user credentials and sessions."""

from datetime import datetime

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.dependencies import (
    extract_session_token,
    get_app_settings,
    get_auth_service,
    require_authenticated_user,
)
from app.core.config import Settings
from app.schemas.auth import (
    AuthSessionResponse,
    LoginRequest,
    LogoutResponse,
    RegisterRequest,
    UserPublicSchema,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _set_session_cookie(
    response: Response,
    *,
    settings: Settings,
    raw_token: str,
    expires_at: datetime,
) -> None:
    max_age = settings.session_ttl_hours * 3600
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
        max_age=max_age,
        expires=expires_at,
        path="/",
    )


@router.post(
    "/register",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
    description=(
        "Creates a new user in SQLite with a salted PBKDF2-HMAC-SHA256 password hash, "
        "creates a persistent session, and sets an HttpOnly session cookie."
    ),
)
async def register_user(
    payload: RegisterRequest,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> AuthSessionResponse:
    user, raw_token, expires_at = await auth_service.register(payload)
    _set_session_cookie(
        response,
        settings=settings,
        raw_token=raw_token,
        expires_at=expires_at,
    )
    return AuthSessionResponse(
        user=user,
        access_token=raw_token,
        expires_at=expires_at,
    )


@router.post(
    "/login",
    response_model=AuthSessionResponse,
    summary="Sign in with email or username and password",
    description=(
        "Verifies credentials against the SQLite users table, issues a persistent session, "
        "and sets an HttpOnly session cookie."
    ),
)
async def login_user(
    payload: LoginRequest,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> AuthSessionResponse:
    user, raw_token, expires_at = await auth_service.login(payload)
    _set_session_cookie(
        response,
        settings=settings,
        raw_token=raw_token,
        expires_at=expires_at,
    )
    return AuthSessionResponse(
        user=user,
        access_token=raw_token,
        expires_at=expires_at,
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Sign out and revoke the active database session",
)
async def logout_user(
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_app_settings),
) -> LogoutResponse:
    raw_token = extract_session_token(request, settings)
    await auth_service.logout(raw_token)
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    return LogoutResponse(logged_out=True)


@router.get(
    "/me",
    response_model=UserPublicSchema,
    summary="Get the currently authenticated user",
)
async def get_current_user_profile(
    current_user: UserPublicSchema | None = Depends(require_authenticated_user),
    request: Request = None,  # type: ignore[assignment]
) -> UserPublicSchema:
    if current_user is None:
        # Even when auth_required=False for tests, /me strictly requires a valid session
        settings = get_app_settings(request)
        auth_service = get_auth_service(request)
        raw_token = extract_session_token(request, settings)
        return await auth_service.authenticate_token(raw_token or "")
    return current_user
