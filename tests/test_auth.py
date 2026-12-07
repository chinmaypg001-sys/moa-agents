"""Integration tests for SQLite-backed user registration, login, sessions, and user isolation."""

import asyncio
import json
from pathlib import Path

import httpx
from sqlalchemy import select

from app.core.config import ModelSlotConfig, Settings
from app.db.models import User, UserSession
from app.main import create_app
from app.providers.base import LLMGenerationRequest, LLMGenerationResult
from tests.conftest import FakeProviderRegistry


def _make_auth_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "auth_moa.db"
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="test",
        log_level="WARNING",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        auth_required=True,
        session_ttl_hours=24,
    )


async def test_auth_lifecycle_sqlite_storage_and_user_isolation(tmp_path: Path) -> None:
    settings = _make_auth_settings(tmp_path)

    async def handler(slot: ModelSlotConfig, request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            return LLMGenerationResult(
                content=f"Panelist {slot.slot_index}: {request.messages[0].content}",
                provider=slot.provider,
                model=slot.model,
                latency_ms=10,
            )
        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": ["OK"],
                    "contradictions": [],
                    "unique_insights": [],
                    "missing_information": [],
                    "final_answer": "Merged",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=10,
        )

    registry = FakeProviderRegistry(handler)
    app = create_app(settings=settings, provider_registry=registry)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 1. Unauthenticated requests are rejected when auth_required=True
            assert (await client.get("/api/auth/me")).status_code == 401
            assert (
                await client.post("/api/investigate", json={"prompt": "Blocked"})
            ).status_code == 401
            assert (await client.get("/api/investigations")).status_code == 401

            # 2. Register User A -> stored in SQLite with salted PBKDF2 hash
            reg_a = await client.post(
                "/api/auth/register",
                json={
                    "email": "Alice@Example.com",
                    "username": "alice",
                    "password": "StrongPassword123!",
                    "full_name": "Alice Researcher",
                },
            )
            assert reg_a.status_code == 201
            reg_body = reg_a.json()
            assert reg_body["user"]["email"] == "alice@example.com"
            assert reg_body["user"]["username"] == "alice"
            assert "password_hash" not in reg_a.text
            assert "StrongPassword123!" not in reg_a.text
            assert "moa_session" in reg_a.cookies
            token_a = reg_body["access_token"]

            # Verify user and hashed password + hashed token actually exist in SQLite
            async with app.state.session_factory() as session:
                db_user = (
                    await session.execute(select(User).where(User.username == "alice"))
                ).scalar_one()
                assert db_user.password_hash.startswith("pbkdf2_sha256$")
                assert db_user.password_hash != "StrongPassword123!"
                db_sessions = (
                    await session.execute(
                        select(UserSession).where(UserSession.user_id == db_user.id)
                    )
                ).scalars().all()
                assert len(db_sessions) == 1
                assert db_sessions[0].token_hash != token_a

            # 3. Duplicate registration rejected with 409 Conflict
            dup_email = await client.post(
                "/api/auth/register",
                json={
                    "email": "alice@example.com",
                    "username": "alice_two",
                    "password": "StrongPassword123!",
                },
            )
            assert dup_email.status_code == 409

            # 4. Authenticated User A creates an investigation
            me_resp = await client.get("/api/auth/me")
            assert me_resp.status_code == 200
            assert me_resp.json()["username"] == "alice"

            inv_resp = await client.post(
                "/api/investigate",
                json={"prompt": "Alice private prompt"},
            )
            assert inv_resp.status_code == 202
            inv_id_a = inv_resp.json()["investigation_id"]

            await asyncio.sleep(0.08)
            assert (await client.get(f"/api/investigate/{inv_id_a}")).status_code == 200

            # 5. Logout revokes session in SQLite and clears access
            logout_resp = await client.post("/api/auth/logout")
            assert logout_resp.status_code == 200
            assert (await client.get("/api/auth/me")).status_code == 401
            # Reusing old bearer token after logout must fail with 401
            assert (
                await client.get(
                    "/api/auth/me",
                    headers={"Authorization": f"Bearer {token_a}"},
                )
            ).status_code == 401

            # 6. Wrong password login rejected with 401; login by username works
            bad_login = await client.post(
                "/api/auth/login",
                json={"identifier": "alice", "password": "WrongPassword"},
            )
            assert bad_login.status_code == 401

            good_login = await client.post(
                "/api/auth/login",
                json={"identifier": "alice", "password": "StrongPassword123!"},
            )
            assert good_login.status_code == 200
            assert good_login.json()["user"]["email"] == "alice@example.com"

        # 7. Separate User B client cannot view or stream Alice's investigation
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client_b:
            reg_b = await client_b.post(
                "/api/auth/register",
                json={
                    "email": "bob@example.com",
                    "username": "bob",
                    "password": "AnotherPassword123!",
                },
            )
            assert reg_b.status_code == 201
            assert (await client_b.get("/api/investigations")).json()["total"] == 0
            assert (await client_b.get(f"/api/investigate/{inv_id_a}")).status_code == 404
            assert (
                await client_b.get(f"/api/investigate/{inv_id_a}/stream")
            ).status_code == 404

    await registry._http_client.aclose()
