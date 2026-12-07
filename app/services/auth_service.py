"""Database-backed user authentication and persistent session management."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import uuid

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.exceptions import AuthenticationError, ConflictError
from app.core.security import (
    generate_session_token,
    hash_password,
    hash_session_token,
    verify_password,
)
from app.db.models import User, UserSession
from app.schemas.auth import LoginRequest, RegisterRequest, UserPublicSchema

logger = logging.getLogger(__name__)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class AuthService:
    """Handles user registration, credential verification, and SQLite sessions."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        db_write_lock: asyncio.Lock | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._db_write_lock = db_write_lock or asyncio.Lock()

    async def register(
        self, payload: RegisterRequest
    ) -> tuple[UserPublicSchema, str, datetime]:
        """Create a new user in SQLite with salted PBKDF2 password hash and open a session."""
        password_hash = await asyncio.to_thread(hash_password, payload.password)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(hours=self._settings.session_ttl_hours)
        raw_token = generate_session_token()
        token_digest = hash_session_token(raw_token)

        async with self._db_write_lock:
            async with self._session_factory() as session:
                existing = (
                    await session.execute(
                        select(User).where(
                            or_(
                                func.lower(User.email) == payload.email.lower(),
                                func.lower(User.username) == payload.username.lower(),
                            )
                        )
                    )
                ).scalar_one_or_none()

                if existing is not None:
                    if existing.email.lower() == payload.email.lower():
                        raise ConflictError("An account with this email already exists.")
                    raise ConflictError("This username is already taken.")

                user = User(
                    id=str(uuid.uuid4()),
                    email=payload.email.lower(),
                    username=payload.username,
                    full_name=payload.full_name,
                    password_hash=password_hash,
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                    last_login_at=now,
                )
                user_session = UserSession(
                    id=str(uuid.uuid4()),
                    user_id=user.id,
                    token_hash=token_digest,
                    created_at=now,
                    expires_at=expires_at,
                )
                session.add(user)
                session.add(user_session)
                try:
                    await session.commit()
                except IntegrityError as exc:
                    await session.rollback()
                    raise ConflictError(
                        "Email or username is already registered."
                    ) from exc

                await session.refresh(user)
                logger.info(
                    "User registered",
                    extra={"user_id": user.id, "username": user.username},
                )
                return UserPublicSchema.model_validate(user), raw_token, expires_at

    async def login(
        self, payload: LoginRequest
    ) -> tuple[UserPublicSchema, str, datetime]:
        """Verify credentials against SQLite user record and issue a new session."""
        lookup = payload.identifier.strip().lower()
        async with self._session_factory() as session:
            user = (
                await session.execute(
                    select(User).where(
                        or_(
                            func.lower(User.email) == lookup,
                            func.lower(User.username) == lookup,
                        )
                    )
                )
            ).scalar_one_or_none()

        if user is None or not user.is_active:
            raise AuthenticationError("Invalid email/username or password.")

        valid = await asyncio.to_thread(
            verify_password, payload.password, user.password_hash
        )
        if not valid:
            raise AuthenticationError("Invalid email/username or password.")

        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(hours=self._settings.session_ttl_hours)
        raw_token = generate_session_token()
        token_digest = hash_session_token(raw_token)

        async with self._db_write_lock:
            async with self._session_factory() as session:
                await session.execute(
                    update(User)
                    .where(User.id == user.id)
                    .values(last_login_at=now, updated_at=now)
                )
                session.add(
                    UserSession(
                        id=str(uuid.uuid4()),
                        user_id=user.id,
                        token_hash=token_digest,
                        created_at=now,
                        expires_at=expires_at,
                    )
                )
                await session.commit()

                refreshed = (
                    await session.execute(select(User).where(User.id == user.id))
                ).scalar_one()

        logger.info(
            "User logged in",
            extra={"user_id": refreshed.id, "username": refreshed.username},
        )
        return UserPublicSchema.model_validate(refreshed), raw_token, expires_at

    async def authenticate_token(self, raw_token: str) -> UserPublicSchema:
        """Resolve an active, unrevoked, non-expired DB session token to its user."""
        if not raw_token or not raw_token.strip():
            raise AuthenticationError("Authentication required.")

        digest = hash_session_token(raw_token.strip())
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    select(UserSession)
                    .options(selectinload(UserSession.user))
                    .where(UserSession.token_hash == digest)
                )
            ).scalar_one_or_none()

        if row is None or row.revoked_at is not None:
            raise AuthenticationError("Session is invalid or has been signed out.")

        if _ensure_utc(row.expires_at) <= datetime.now(timezone.utc):
            raise AuthenticationError("Session has expired. Please sign in again.")

        if row.user is None or not row.user.is_active:
            raise AuthenticationError("User account is disabled or missing.")

        return UserPublicSchema.model_validate(row.user)

    async def logout(self, raw_token: str | None) -> None:
        """Revoke the active session token in SQLite if present."""
        if not raw_token or not raw_token.strip():
            return
        digest = hash_session_token(raw_token.strip())
        now = datetime.now(timezone.utc)
        async with self._db_write_lock:
            async with self._session_factory() as session:
                await session.execute(
                    update(UserSession)
                    .where(
                        UserSession.token_hash == digest,
                        UserSession.revoked_at.is_(None),
                    )
                    .values(revoked_at=now)
                )
                await session.commit()
