import base64
import io
import logging
import struct
import wave
from typing import List, Optional

import av

logger = logging.getLogger(__name__)


def detect_audio_format(audio_bytes: bytes) -> Optional[str]:
    """Detect audio container format from magic bytes."""
    if len(audio_bytes) < 4:
        return None
    if audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        return "wav"
    if audio_bytes[:3] == b"ID3" or (audio_bytes[0] == 0xFF and (audio_bytes[1] & 0xE0) == 0xE0):
        return "mp3"
    if audio_bytes[:4] == b"OggS":
        return "ogg"
    if audio_bytes[:4] == b"fLaC":
        return "flac"
    return None


def decode_exotel_media(base64_payload: str) -> bytes:
    """Decode base64 linear16 PCM payload from Exotel Voicebot WebSocket."""
    return base64.b64decode(base64_payload)


def encode_exotel_media(pcm_bytes: bytes) -> str:
    """Encode raw linear16 little-endian PCM bytes to base64 for Exotel Voicebot playback."""
    return base64.b64encode(pcm_bytes).decode("ascii")


def pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 8000) -> bytes:
    """Wrap raw 16-bit signed little-endian mono PCM bytes into a WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def convert_audio_to_exotel_pcm(audio_bytes: bytes, target_sample_rate: int = 8000) -> bytes:
    """
    Validate audio container/codec and convert TTS output (WAV, MP3, OGG, FLAC)
    into raw mono, signed 16-bit little-endian PCM at target_sample_rate (default 8000 Hz)
    with NO container headers.
    """
    if not audio_bytes:
        logger.warning("TTS audio buffer is empty; skipping PCM conversion.")
        return b""

    fmt = detect_audio_format(audio_bytes)
    if not fmt:
        logger.error(
            "Unsupported or invalid TTS audio format (len=%d, head=%s).",
            len(audio_bytes),
            audio_bytes[:16].hex(),
        )
        return b""

    try:
        container = av.open(io.BytesIO(audio_bytes), format=fmt)
        resampler = av.AudioResampler(
            format="s16",
            layout="mono",
            rate=target_sample_rate,
        )
        pcm_chunks: List[bytes] = []
        for frame in container.decode(audio=0):
            for rf in resampler.resample(frame):
                valid_bytes = rf.samples * rf.format.bytes * len(rf.layout.channels)
                pcm_chunks.append(bytes(rf.planes[0])[:valid_bytes])
        for rf in resampler.resample(None):
            valid_bytes = rf.samples * rf.format.bytes * len(rf.layout.channels)
            pcm_chunks.append(bytes(rf.planes[0])[:valid_bytes])

        pcm = b"".join(pcm_chunks)
        if len(pcm) % 2 != 0:
            pcm = pcm[:-1]
        logger.info("Decoded %s (%d bytes) -> PCM (%d bytes at %dHz).", fmt, len(audio_bytes), len(pcm), target_sample_rate)
        return pcm
    except Exception as exc:
        logger.error("Failed to decode %s TTS audio (%d bytes) to PCM: %s", fmt, len(audio_bytes), exc)
        return b""


def chunk_pcm(pcm_bytes: bytes, chunk_size: int = 3200) -> List[bytes]:
    """
    Split raw 16-bit PCM audio into even-aligned chunks (default 3200 bytes = 200ms at 8kHz).
    """
    if not pcm_bytes:
        return []
    if chunk_size % 2 != 0:
        chunk_size -= 1
    return [pcm_bytes[i : i + chunk_size] for i in range(0, len(pcm_bytes), chunk_size)]


def has_speech(pcm_bytes: bytes, min_avg_amp: int = 120) -> bool:
    """Return True if raw 16-bit signed LE PCM contains voice energy above silence/noise."""
    n_samples = len(pcm_bytes) // 2
    if n_samples == 0:
        return False
    samples = struct.unpack(f"<{n_samples}h", pcm_bytes[: n_samples * 2])
    avg_amp = sum(abs(s) for s in samples) / n_samples
    return avg_amp >= min_avg_amp
