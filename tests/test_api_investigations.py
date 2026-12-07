"""API endpoint tests for investigations, listing, health, and secret non-exposure."""

import asyncio
import json
from pathlib import Path

import httpx

from app.core.config import ModelSlotConfig
from app.main import create_app
from app.providers.base import LLMGenerationRequest, LLMGenerationResult
from tests.conftest import FakeProviderRegistry, make_test_settings


async def _wait_until_terminal(
    client: httpx.AsyncClient, investigation_id: str, timeout: float = 3.0
) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        resp = await client.get(f"/api/investigate/{investigation_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in ("completed", "failed"):
            return body
        await asyncio.sleep(0.02)
    raise AssertionError("Investigation did not reach terminal state in time")


async def test_health_endpoint_and_no_secret_leak(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)
    registry = FakeProviderRegistry(lambda _s, _r: None)
    app = create_app(settings=settings, provider_registry=registry)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            resp = await client.get("/health")
            assert resp.status_code == 200
            raw_text = resp.text
            assert "sk-super-secret" not in raw_text
            assert "sk-ant-super-secret" not in raw_text
            assert "AIzaSuperSecret" not in raw_text

            data = resp.json()
            assert data["status"] == "healthy"
            assert data["database"] == "connected"
            assert len(data["models"]) == 4
            assert all(m["configured"] is True for m in data["models"])


async def test_investigate_lifecycle_detail_and_list_endpoints(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)

    async def handler(slot: ModelSlotConfig, request: LLMGenerationRequest) -> LLMGenerationResult:
        await asyncio.sleep(0.02)
        if slot.role == "panelist":
            return LLMGenerationResult(
                content=f"Answer from {slot.label} for: {request.messages[0].content}",
                provider=slot.provider,
                model=slot.model,
                latency_ms=20,
            )
        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": ["Models agree on baseline facts."],
                    "contradictions": [],
                    "unique_insights": ["GPT noted edge case X."],
                    "missing_information": ["Benchmark metrics."],
                    "final_answer": "Final synthesized answer.",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=30,
        )

    registry = FakeProviderRegistry(handler)
    app = create_app(settings=settings, provider_registry=registry)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # Create two isolated investigations
            post1 = await client.post(
                "/api/investigate",
                json={"prompt": "Prompt Alpha"},
            )
            assert post1.status_code == 202
            inv1 = post1.json()
            assert "sk-super-secret" not in post1.text
            assert inv1["stream_url"] == f"/api/investigate/{inv1['investigation_id']}/stream"

            post2 = await client.post(
                "/api/investigate",
                json={"prompt": "Prompt Beta"},
            )
            assert post2.status_code == 202
            inv2 = post2.json()
            assert inv1["investigation_id"] != inv2["investigation_id"]

            detail1 = await _wait_until_terminal(client, inv1["investigation_id"])
            detail2 = await _wait_until_terminal(client, inv2["investigation_id"])

            assert detail1["status"] == "completed"
            assert detail2["status"] == "completed"
            assert all("Prompt Alpha" in p["raw_response"] for p in detail1["panelists"])
            assert all("Prompt Beta" in p["raw_response"] for p in detail2["panelists"])
            assert detail1["aggregation"]["final_answer"] == "Final synthesized answer."

            # List endpoint with pagination and status filter
            list_resp = await client.get("/api/investigations?limit=1&offset=0&status=completed")
            assert list_resp.status_code == 200
            list_data = list_resp.json()
            assert list_data["total"] == 2
            assert len(list_data["items"]) == 1
            assert list_data["items"][0]["successful_panelists"] == 3
            assert list_data["items"][0]["has_aggregation"] is True

            # Unknown ID -> 404
            missing = await client.get("/api/investigate/does-not-exist")
            assert missing.status_code == 404

            # Blank prompt -> 422
            invalid = await client.post("/api/investigate", json={"prompt": "   "})
            assert invalid.status_code == 422

            # Security: client must NOT be allowed to inject base_url or api_key in ModelOverride
            ssrf_attempt = await client.post(
                "/api/investigate",
                json={
                    "prompt": "Valid prompt",
                    "aggregator": {
                        "provider": "openai",
                        "model": "gpt-4o",
                        "base_url": "https://evil.example.com/steal-key",
                    },
                },
            )
            assert ssrf_attempt.status_code == 422

            key_attempt = await client.post(
                "/api/investigate",
                json={
                    "prompt": "Valid prompt",
                    "aggregator": {"api_key": "sk-client-injected"},
                },
            )
            assert key_attempt.status_code == 422


async def test_multiple_simultaneous_investigations_remain_isolated(tmp_path: Path) -> None:
    """Running 3 investigations concurrently must never mix prompts, panelists, or DB records."""
    settings = make_test_settings(tmp_path)

    async def handler(slot: ModelSlotConfig, request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            prompt_text = request.messages[0].content
            await asyncio.sleep(0.03 if "B" in prompt_text else 0.01)
            return LLMGenerationResult(
                content=f"[{slot.slot_index}] Response for -> {prompt_text}",
                provider=slot.provider,
                model=slot.model,
                latency_ms=10,
            )
        user_msg = request.messages[1].content
        tag = "A" if "Topic A" in user_msg else "B" if "Topic B" in user_msg else "C"
        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": [f"Consensus {tag}"],
                    "contradictions": [f"Contradiction {tag}"],
                    "unique_insights": [f"Insight {tag}"],
                    "missing_information": [f"Missing {tag}"],
                    "final_answer": f"Merged {tag}",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=15,
        )

    registry = FakeProviderRegistry(handler)
    app = create_app(settings=settings, provider_registry=registry)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            r_a, r_b, r_c = await asyncio.gather(
                client.post("/api/investigate", json={"prompt": "Topic A"}),
                client.post("/api/investigate", json={"prompt": "Topic B"}),
                client.post("/api/investigate", json={"prompt": "Topic C"}),
            )
            assert r_a.status_code == r_b.status_code == r_c.status_code == 202
            id_a = r_a.json()["investigation_id"]
            id_b = r_b.json()["investigation_id"]
            id_c = r_c.json()["investigation_id"]
            assert len({id_a, id_b, id_c}) == 3

            d_a, d_b, d_c = await asyncio.gather(
                _wait_until_terminal(client, id_a),
                _wait_until_terminal(client, id_b),
                _wait_until_terminal(client, id_c),
            )

            for tag, detail in (("Topic A", d_a), ("Topic B", d_b), ("Topic C", d_c)):
                assert detail["status"] == "completed"
                assert detail["prompt"] == tag
                for p in detail["panelists"]:
                    assert p["raw_response"].endswith(f"Response for -> {tag}")
                letter = tag[-1]
                assert detail["aggregation"]["final_answer"] == f"Merged {letter}"
                assert detail["aggregation"]["consensus"] == [f"Consensus {letter}"]


async def test_local_language_and_attachment_validation(tmp_path: Path) -> None:
    """Verify Hindi/Marathi/Kannada instructions, attachment forwarding, and disallowed MIME rejection."""
    settings = make_test_settings(tmp_path)
    seen_panelist_systems: list[str] = []
    seen_attachment_names: list[str] = []

    async def handler(slot: ModelSlotConfig, request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            if len(request.messages) >= 2 and request.messages[0].role == "system":
                seen_panelist_systems.append(request.messages[0].content)
                user_msg = request.messages[1]
            else:
                user_msg = request.messages[0]
            seen_attachment_names.extend(att.name for att in user_msg.attachments)
            return LLMGenerationResult(
                content="मराठी उत्तर नमुना",
                provider=slot.provider,
                model=slot.model,
                latency_ms=10,
            )
        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": ["एकमत मुद्दा"],
                    "contradictions": [],
                    "unique_insights": [],
                    "missing_information": [],
                    "final_answer": "अंतिम मराठी उत्तर",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=12,
        )

    app = create_app(settings=settings, provider_registry=FakeProviderRegistry(handler))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            bad_mime = await client.post(
                "/api/investigate",
                json={
                    "prompt": "Check exe",
                    "attachments": [
                        {
                            "name": "run.exe",
                            "mime_type": "application/x-msdownload",
                            "kind": "document",
                            "content_base64": "aGVsbG8=",
                        }
                    ],
                },
            )
            assert bad_mime.status_code == 422

            bad_lang = await client.post(
                "/api/investigate",
                json={"prompt": "Hello", "response_language": "fr"},
            )
            assert bad_lang.status_code == 422

            ok_resp = await client.post(
                "/api/investigate",
                json={
                    "prompt": "या फोटोबद्दल माहिती द्या",
                    "response_language": "mr",
                    "attachments": [
                        {
                            "name": "photo.png",
                            "mime_type": "image/png",
                            "kind": "image",
                            "content_base64": "aGVsbG8=",
                        },
                        {
                            "name": "context.txt",
                            "mime_type": "text/plain",
                            "kind": "text",
                            "text_content": "Leaf spot observed.",
                        },
                    ],
                },
            )
            assert ok_resp.status_code == 202
            detail = await _wait_until_terminal(client, ok_resp.json()["investigation_id"])

            assert detail["status"] == "completed"
            assert detail["config_snapshot"]["response_language"] == "mr"
            assert [a["name"] for a in detail["config_snapshot"]["attachments"]] == [
                "photo.png",
                "context.txt",
            ]
            assert detail["aggregation"]["final_answer"] == "अंतिम मराठी उत्तर"
            assert any("Marathi" in sys_prompt for sys_prompt in seen_panelist_systems)
            assert "photo.png" in seen_attachment_names
            assert "context.txt" in seen_attachment_names


async def test_tts_endpoint_regional_voices_and_validation(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify /api/tts supports offline Piper WAV models, Edge TTS fallback, and validation."""
    from app.api.routes import tts as tts_module

    seen_calls: list[tuple[str, str]] = []

    class FakeCommunicate:
        def __init__(self, text: str, voice: str) -> None:
            seen_calls.append((text, voice))

        async def stream(self):
            yield {"type": "audio", "data": b"ID3\x03\x00fake-mp3-bytes"}

    monkeypatch.setattr(tts_module.edge_tts, "Communicate", FakeCommunicate)
    # 1. Verify Edge TTS fallback when local ONNX folder has no models
    empty_voices = tmp_path / "no_piper"
    empty_voices.mkdir()
    monkeypatch.setattr(tts_module, "PIPER_VOICES_DIR", empty_voices)

    settings = make_test_settings(tmp_path)
    app = create_app(
        settings=settings,
        provider_registry=FakeProviderRegistry(lambda _s, _r: None),
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            for lang, expected_voice in (
                ("en", "en-IN-NeerjaNeural"),
                ("hi", "hi-IN-SwaraNeural"),
                ("mr", "mr-IN-AarohiNeural"),
                ("kn", "kn-IN-SapnaNeural"),
            ):
                resp = await client.post(
                    "/api/tts",
                    json={"text": "Regional test sample", "language": lang},
                )
                assert resp.status_code == 200
                assert resp.headers["content-type"].startswith("audio/mpeg")
                assert resp.content.startswith(b"ID3")
                assert seen_calls[-1] == ("Regional test sample", expected_voice)

            # 2. Verify offline Piper WAV path takes precedence when ONNX model exists
            (empty_voices / "mr_IN-google-medium.onnx").write_bytes(b"fake-onnx")
            monkeypatch.setattr(
                tts_module,
                "_synthesize_piper_wav",
                lambda text, path: b"RIFF\x00\x00\x00\x00WAVEfmt " + text.encode("utf-8"),
            )
            offline_resp = await client.post(
                "/api/tts",
                json={"text": "मराठी ऑफलाइन", "language": "mr"},
            )
            assert offline_resp.status_code == 200
            assert offline_resp.headers["content-type"].startswith("audio/wav")
            assert offline_resp.content.startswith(b"RIFF")

            blank = await client.post(
                "/api/tts",
                json={"text": "   ", "language": "hi"},
            )
            assert blank.status_code == 422

            bad_lang = await client.post(
                "/api/tts",
                json={"text": "Hello", "language": "fr"},
            )
            assert bad_lang.status_code == 422


async def test_multi_turn_conversation_history_forwarded(tmp_path: Path) -> None:
    """Verify multi-turn conversation_history reaches panelists and aggregator cleanly."""
    settings = make_test_settings(tmp_path)
    seen_panelist_msgs: list[list[tuple[str, str]]] = []
    seen_agg_user_msgs: list[str] = []

    async def handler(slot: ModelSlotConfig, request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            seen_panelist_msgs.append([(m.role, m.content) for m in request.messages])
            return LLMGenerationResult(
                content=f"Follow-up from slot {slot.slot_index}",
                provider=slot.provider,
                model=slot.model,
                latency_ms=10,
            )
        seen_agg_user_msgs.append(request.messages[-1].content)
        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": ["Follow-up agreement"],
                    "contradictions": [],
                    "unique_insights": [],
                    "missing_information": [],
                    "final_answer": "Follow-up chatbot answer",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=12,
        )

    app = create_app(settings=settings, provider_registry=FakeProviderRegistry(handler))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            bad_role = await client.post(
                "/api/investigate",
                json={
                    "prompt": "Follow up",
                    "conversation_history": [{"role": "system", "content": "hack"}],
                },
            )
            assert bad_role.status_code == 422

            ok_resp = await client.post(
                "/api/investigate",
                json={
                    "prompt": "Give a shorter summary of that.",
                    "conversation_history": [
                        {"role": "user", "content": "What is SQLite WAL?"},
                        {"role": "assistant", "content": "WAL enables concurrent reads."},
                    ],
                },
            )
            assert ok_resp.status_code == 202
            detail = await _wait_until_terminal(client, ok_resp.json()["investigation_id"])
            assert detail["status"] == "completed"
            assert detail["aggregation"]["final_answer"] == "Follow-up chatbot answer"
            assert seen_panelist_msgs[0][0][0] == "system"
            assert seen_panelist_msgs[0][1:] == [
                ("user", "What is SQLite WAL?"),
                ("assistant", "WAL enables concurrent reads."),
                ("user", "Give a shorter summary of that."),
            ]
            assert "### PRIOR CONVERSATION CONTEXT" in seen_agg_user_msgs[0]
            assert "What is SQLite WAL?" in seen_agg_user_msgs[0]


async def test_delete_single_and_clear_all_history_endpoints(tmp_path: Path) -> None:
    """Verify DELETE /api/investigate/{id} and DELETE /api/investigations remove rows cleanly."""
    settings = make_test_settings(tmp_path)

    async def handler(slot: ModelSlotConfig, _request: LLMGenerationRequest) -> LLMGenerationResult:
        if slot.role == "panelist":
            return LLMGenerationResult(
                content="Panel answer",
                provider=slot.provider,
                model=slot.model,
                latency_ms=5,
            )
        return LLMGenerationResult(
            content=json.dumps(
                {
                    "consensus": ["Ok"],
                    "contradictions": [],
                    "unique_insights": [],
                    "missing_information": [],
                    "final_answer": "Merged",
                }
            ),
            provider=slot.provider,
            model=slot.model,
            latency_ms=5,
        )

    app = create_app(settings=settings, provider_registry=FakeProviderRegistry(handler))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            r1 = await client.post("/api/investigate", json={"prompt": "First question"})
            r2 = await client.post("/api/investigate", json={"prompt": "Second question"})
            r3 = await client.post("/api/investigate", json={"prompt": "Third question"})
            id1, id2, id3 = (
                r1.json()["investigation_id"],
                r2.json()["investigation_id"],
                r3.json()["investigation_id"],
            )
            await asyncio.gather(
                _wait_until_terminal(client, id1),
                _wait_until_terminal(client, id2),
                _wait_until_terminal(client, id3),
            )

            del_one = await client.delete(f"/api/investigate/{id2}")
            assert del_one.status_code == 204
            missing = await client.get(f"/api/investigate/{id2}")
            assert missing.status_code == 404
            del_missing = await client.delete(f"/api/investigate/{id2}")
            assert del_missing.status_code == 404

            remaining = (await client.get("/api/investigations")).json()
            assert remaining["total"] == 2
            assert {item["id"] for item in remaining["items"]} == {id1, id3}

            cleared = await client.delete("/api/investigations")
            assert cleared.status_code == 200
            assert cleared.json()["deleted_count"] == 2

            after_clear = (await client.get("/api/investigations")).json()
            assert after_clear["total"] == 0
            assert after_clear["items"] == []
