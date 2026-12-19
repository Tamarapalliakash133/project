from xml.sax.saxutils import escape
import httpx

from app.config import settings


class ExotelService:
    """Helpers for Exotel inbound call XML responses and recording retrieval."""

    @staticmethod
    def build_voice_xml(
        text: str,
        audio_url: str | None = None,
        action_url: str | None = None,
        end_call: bool = False,
    ) -> str:
        """
        Build an Exotel-compatible Voice XML response.
        Uses <Play> when Sarvam TTS audio is generated, otherwise falls back to <Say>.
        """
        if audio_url:
            full_audio_url = (
                audio_url
                if audio_url.startswith("http")
                else f"{settings.BASE_URL.rstrip('/')}{audio_url}"
            )
            prompt_tag = f"<Play>{escape(full_audio_url)}</Play>"
        else:
            prompt_tag = f'<Say voice="woman" language="en-IN">{escape(text)}</Say>'

        if end_call:
            return f'<?xml version="1.0" encoding="UTF-8"?>\n<Response>\n  {prompt_tag}\n  <Hangup/>\n</Response>'

        record_action = action_url or f"{settings.BASE_URL.rstrip('/')}/api/voice/exotel/respond"
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<Response>\n"
            f"  {prompt_tag}\n"
            f'  <Record action="{escape(record_action)}" method="POST" maxLength="20" '
            'finishOnKey="#" playBeep="false" trim="trim-silence"/>\n'
            "</Response>"
        )

    @staticmethod
    async def download_recording(recording_url: str) -> bytes:
        """Download caller audio recording from Exotel using Basic Auth if configured."""
        auth = None
        if settings.is_exotel_configured:
            auth = (settings.EXOTEL_API_KEY, settings.EXOTEL_API_TOKEN)

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(recording_url, auth=auth, follow_redirects=True)
            resp.raise_for_status()
            return resp.content


exotel_service = ExotelService()
