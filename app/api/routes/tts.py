"""Text-to-Speech endpoint for Voice Tutor (offline Piper ONNX primary, Edge TTS fallback)."""

import asyncio
import io
from pathlib import Path
import threading
import wave

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

import edge_tts

from app.api.dependencies import require_authenticated_user
from app.schemas.auth import UserPublicSchema
from app.schemas.investigation import ResponseLanguage

router = APIRouter(prefix="/api", tags=["TTS"])

PIPER_VOICES_DIR = Path(__file__).resolve().parent.parent.parent.parent / "piper_voices"

PIPER_VOICE_MAP: dict[str, str] = {
    "en": "en_US-lessac-medium",
    "hi": "hi_IN-rohan-medium",
    "mr": "mr_IN-google-medium",
    "kn": "kn_IN-google-medium",
}

EDGE_VOICE_MAP: dict[str, str] = {
    "en": "en-IN-NeerjaNeural",
    "hi": "hi-IN-SwaraNeural",
    "mr": "mr-IN-AarohiNeural",
    "kn": "kn-IN-SapnaNeural",
}

_VOICE_CACHE: dict[str, object] = {}
_VOICE_LOCK = threading.Lock()


class TTSRequest(BaseModel):
    """Request payload for synthesizing regional Voice Tutor audio."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(..., min_length=1, max_length=4000)
    language: ResponseLanguage = Field(default="en")

    @field_validator("text")
    @classmethod
    def validate_text_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Text for Voice Tutor playback must not be blank.")
        return cleaned


def _get_piper_voice(model_path: Path):
    key = str(model_path)
    with _VOICE_LOCK:
        cached = _VOICE_CACHE.get(key)
        if cached is not None:
            return cached
        from piper_tts import PiperVoice

        loaded = PiperVoice.load(model_path)
        _VOICE_CACHE[key] = loaded
        return loaded


def _synthesize_piper_wav(text: str, model_path: Path) -> bytes:
    voice = _get_piper_voice(model_path)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
    return buf.getvalue()


@router.post(
    "/tts",
    status_code=status.HTTP_200_OK,
    summary="Synthesize regional Voice Tutor speech audio (offline WAV or online MP3)",
    responses={
        200: {"content": {"audio/wav": {}, "audio/mpeg": {}}},
        502: {"description": "Speech synthesis unavailable"},
    },
)
async def synthesize_speech(
    payload: TTSRequest,
    _current_user: UserPublicSchema | None = Depends(require_authenticated_user),
) -> Response:
    """Synthesize regional speech locally via Piper ONNX when installed, else via Edge TTS."""
    piper_name = PIPER_VOICE_MAP.get(payload.language, PIPER_VOICE_MAP["en"])
    piper_model_path = PIPER_VOICES_DIR / f"{piper_name}.onnx"

    if piper_model_path.is_file():
        try:
            wav_bytes = await asyncio.to_thread(
                _synthesize_piper_wav, payload.text, piper_model_path
            )
            if wav_bytes:
                return Response(
                    content=wav_bytes,
                    media_type="audio/wav",
                    headers={"Cache-Control": "no-store"},
                )
        except Exception:
            # Fall through to online Edge TTS if local synthesis fails unexpectedly
            pass

    voice = EDGE_VOICE_MAP.get(payload.language, EDGE_VOICE_MAP["en"])
    try:
        communicator = edge_tts.Communicate(payload.text, voice)
        audio_buffer = bytearray()
        async for chunk in communicator.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                audio_buffer.extend(chunk["data"])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to synthesize Voice Tutor audio at this moment.",
        ) from exc

    if not audio_buffer:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Voice Tutor returned an empty audio stream.",
        )

    return Response(
        content=bytes(audio_buffer),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
    )
