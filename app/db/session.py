"""Async SQLAlchemy engine and session management for SQLite."""

from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.db.base import Base


def create_engine_and_sessionmaker(
    database_url: str,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create configured AsyncEngine and async_sessionmaker for SQLite."""
    engine_kwargs: dict[str, Any] = {
        "echo": False,
        "future": True,
    }

    if database_url.startswith("sqlite"):
        engine_kwargs["connect_args"] = {"timeout": 30.0}
        if ":memory:" in database_url:
            engine_kwargs["poolclass"] = StaticPool
        elif ":///" in database_url:
            db_path = Path(database_url.split(":///", 1)[1])
            if db_path.parent and str(db_path.parent) not in ("", "."):
                db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = create_async_engine(database_url, **engine_kwargs)

    if database_url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA busy_timeout=30000;")
            if ":memory:" not in database_url:
                cursor.execute("PRAGMA journal_mode=WAL;")
                cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.close()

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    return engine, session_factory


async def init_db(engine: AsyncEngine) -> None:
    """Create database tables and apply lightweight additive SQLite migrations."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if engine.dialect.name == "sqlite":
            cols = (
                await conn.execute(text("PRAGMA table_info(investigations)"))
            ).fetchall()
            col_names = {row[1] for row in cols}
            if "user_id" not in col_names:
                await conn.execute(
                    text(
                        "ALTER TABLE investigations ADD COLUMN user_id VARCHAR(64) REFERENCES users(id) ON DELETE SET NULL"
                    )
                )
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_investigations_user_id ON investigations (user_id)"
                    )
                )


async def check_db_health(session_factory: async_sessionmaker[AsyncSession]) -> bool:
    """Run a lightweight query to verify SQLite connectivity."""
    async with session_factory() as session:
        result = await session.execute(text("SELECT 1"))
        return result.scalar() == 1


async def get_db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession, None]:
    """Yield an AsyncSession scoped to a single request."""
    async with session_factory() as session:
        yield session
