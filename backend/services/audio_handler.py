import audioop
import base64
import io
import logging
import wave
from typing import List

logger = logging.getLogger(__name__)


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


def wav_to_pcm16(wav_bytes: bytes, target_sample_rate: int = 8000) -> bytes:
    """
    Extract raw PCM from a WAV container and convert to mono, signed 16-bit
    little-endian PCM at target_sample_rate (no WAV header).
    """
    buf = io.BytesIO(wav_bytes)
    with wave.open(buf, "rb") as wf:
        nchannels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())

    if nchannels == 2:
        frames = audioop.tomono(frames, sampwidth, 0.5, 0.5)
    elif nchannels > 2:
        # Downmix multi-channel by keeping first channel
        step = sampwidth * nchannels
        frames = b"".join(frames[i : i + sampwidth] for i in range(0, len(frames), step))

    if sampwidth != 2:
        frames = audioop.lin2lin(frames, sampwidth, 2)

    if framerate != target_sample_rate:
        frames, _ = audioop.ratecv(frames, 2, 1, framerate, target_sample_rate, None)

    # Ensure 16-bit sample alignment
    if len(frames) % 2 != 0:
        frames = frames[:-1]
    return frames


def convert_audio_to_exotel_pcm(audio_bytes: bytes, target_sample_rate: int = 8000) -> bytes:
    """
    Convert TTS output (WAV or MP3) into raw mono, signed 16-bit little-endian PCM
    at target_sample_rate (default 8000 Hz) with NO container headers.
    """
    if not audio_bytes:
        return b""

    if audio_bytes[:4] == b"RIFF":
        return wav_to_pcm16(audio_bytes, target_sample_rate=target_sample_rate)

    # Decode MP3 / OGG / other compressed audio via PyAV
    try:
        import av

        container = av.open(io.BytesIO(audio_bytes))
        resampler = av.AudioResampler(
            format="s16",
            layout="mono",
            rate=target_sample_rate,
        )
        pcm_chunks: List[bytes] = []
        for frame in container.decode(audio=0):
            resampled_frames = resampler.resample(frame)
            for rf in resampled_frames:
                pcm_chunks.append(rf.to_ndarray().tobytes())
        # Flush resampler
        for rf in resampler.resample(None):
            pcm_chunks.append(rf.to_ndarray().tobytes())

        pcm = b"".join(pcm_chunks)
        if len(pcm) % 2 != 0:
            pcm = pcm[:-1]
        return pcm
    except Exception as exc:
        logger.error("Failed to decode TTS audio to PCM: %s", exc)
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
