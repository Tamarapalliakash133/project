import base64
import io
import wave
from typing import List


def decode_exotel_media(base64_payload: str) -> bytes:
    """Decode base64 linear16 8kHz PCM payload from Exotel Voicebot WebSocket."""
    return base64.b64decode(base64_payload)


def encode_exotel_media(pcm_bytes: bytes) -> str:
    """Encode linear16 8kHz PCM bytes to base64 for Exotel Voicebot playback."""
    return base64.b64encode(pcm_bytes).decode("ascii")


def pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 8000) -> bytes:
    """Wrap raw 16-bit mono PCM bytes into a standard WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def wav_to_pcm16(wav_bytes: bytes) -> bytes:
    """Extract raw PCM frames from a WAV file."""
    buf = io.BytesIO(wav_bytes)
    with wave.open(buf, "rb") as wf:
        return wf.readframes(wf.getnframes())


def chunk_pcm(pcm_bytes: bytes, chunk_size: int = 3200) -> List[bytes]:
    """Split PCM audio into 200ms frames (3200 bytes at 8kHz 16-bit mono) for smooth streaming."""
    return [pcm_bytes[i : i + chunk_size] for i in range(0, len(pcm_bytes), chunk_size)]
