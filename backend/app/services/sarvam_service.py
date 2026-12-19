import logging
import uuid
from typing import Optional

import httpx

from app.config import BASE_DIR, settings

logger = logging.getLogger(__name__)

AUDIO_DIR = BASE_DIR / "static" / "audio"
AUDIO_DIR.mkdir(parents=True, exist_ok=True)


class SarvamService:
    """
    Speech-to-Text (STT) and Text-to-Speech (TTS) via RapidRouter.ai
    using Sarvam models (sarvam/saarika-v2 and sarvam/bulbul-v3).
    """

    async def speech_to_text(self, audio_bytes: bytes, filename: str = "audio.wav") -> str:
        if not settings.is_rapidrouter_configured:
            raise RuntimeError(
                "RAPIDROUTER_API_KEY is not configured in backend/.env."
            )

        url = f"{settings.RAPIDROUTER_BASE_URL.rstrip('/')}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {settings.RAPIDROUTER_API_KEY}"}
        files = {"file": (filename, audio_bytes, "audio/wav")}
        data = {"model": settings.RAPIDROUTER_STT_MODEL}

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=headers, files=files, data=data)
            resp.raise_for_status()
            payload = resp.json()
            return (payload.get("text") or payload.get("transcript") or "").strip()

    async def text_to_speech(self, text: str) -> Optional[str]:
        """
        Convert text to speech via RapidRouter.ai (/audio/speech) using Sarvam Bulbul.
        Saves the audio file to static/audio/ and returns its URL path.
        """
        cleaned = text.strip()[:500]
        if not cleaned or not settings.is_rapidrouter_configured:
            return None

        url = f"{settings.RAPIDROUTER_BASE_URL.rstrip('/')}/audio/speech"
        headers = {
            "Authorization": f"Bearer {settings.RAPIDROUTER_API_KEY}",
            "Content-Type": "application/json",
        }
        body = {
            "model": settings.RAPIDROUTER_TTS_MODEL,
            "input": cleaned,
            "voice": settings.RAPIDROUTER_TTS_VOICE,
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, headers=headers, json=body)
                resp.raise_for_status()
                file_name = f"{uuid.uuid4().hex}.mp3"
                (AUDIO_DIR / file_name).write_bytes(resp.content)
                return f"/static/audio/{file_name}"
        except Exception as exc:
            logger.warning("RapidRouter Sarvam TTS failed: %s", exc)
            return None


sarvam_service = SarvamService()
