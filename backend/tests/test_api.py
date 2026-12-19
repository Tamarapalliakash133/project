import os
import sys
from pathlib import Path

os.environ["DATABASE_URL"] = "sqlite:///./test_voiceorder.db"

BACKEND_DIR = str(Path(__file__).resolve().parent.parent)
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import pytest
from fastapi.testclient import TestClient

from core.config import settings
from database.connection import engine
from main import app

settings.RAPIDROUTER_API_KEY = ""


@pytest.fixture(scope="module")
def client():
    db_file = Path("test_voiceorder.db")
    if db_file.exists():
        db_file.unlink()
    with TestClient(app) as c:
        yield c
    engine.dispose()
    if db_file.exists():
        db_file.unlink()


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_menu_crud(client):
    r = client.get("/api/v1/menu")
    assert r.status_code == 200
    assert len(r.json()) >= 10

    cats = client.get("/api/v1/menu/categories")
    assert cats.status_code == 200
    assert "Deluxe" in cats.json()

    created = client.post(
        "/api/v1/menu",
        json={
            "name": "Honeymoon Suite",
            "category": "Suite",
            "description": "Romantic suite with jacuzzi",
            "price": 9500.0,
            "is_available": True,
        },
    )
    assert created.status_code == 201
    item_id = created.json()["id"]

    patched = client.patch(f"/api/v1/menu/{item_id}", json={"is_available": False})
    assert patched.status_code == 200
    assert patched.json()["is_available"] is False

    deleted = client.delete(f"/api/v1/menu/{item_id}")
    assert deleted.status_code == 204


def test_order_idempotency_and_status_updates(client):
    payload = {
        "customer_name": "Ananya",
        "customer_phone": "+919876543210",
        "delivery_address": "Check-in: Dec 25, 2 guests",
        "idempotency_key": "idem-order-1",
        "items": [{"item_name": "Deluxe King Room", "quantity": 2}],
    }
    r1 = client.post("/api/v1/orders", json=payload)
    assert r1.status_code == 201
    order_id = r1.json()["id"]
    assert r1.json()["subtotal"] == 9000.0

    # Duplicate idempotency key returns same order
    r2 = client.post("/api/v1/orders", json=payload)
    assert r2.status_code == 201
    assert r2.json()["id"] == order_id

    for st in ["Confirmed", "Preparing", "Out for delivery", "Delivered"]:
        u = client.patch(f"/api/v1/orders/{order_id}/status", json={"order_status": st})
        assert u.status_code == 200
        assert u.json()["order_status"] == st

    # Verify DB room availability decremented from 5 -> 4 on booking, and restores on Cancel
    rooms = client.get("/api/v1/menu?search=Deluxe%20King%20Room").json()
    assert rooms[0]["available_rooms"] == 4
    client.patch(f"/api/v1/orders/{order_id}/status", json={"order_status": "Cancelled"})
    rooms_after = client.get("/api/v1/menu?search=Deluxe%20King%20Room").json()
    assert rooms_after[0]["available_rooms"] == 5


def test_voice_agent_workflow_and_call_history(client):
    agents = client.get("/api/v1/agents").json()
    assert len(agents) >= 1
    agent_id = agents[0]["id"]

    # Ask for sold-out room type
    t1 = client.post(
        f"/api/v1/agents/{agent_id}/test",
        json={"message": "I want Deluxe Sea View Room"},
    )
    assert t1.status_code == 200
    assert "unavailable" in t1.json()["reply_text"].lower()
    sid = t1.json()["session_id"]

    # The fallback booking flow collects one detail per turn.
    t2 = client.post(
        f"/api/v1/agents/{agent_id}/test",
        json={
            "session_id": sid,
            "message": "Book 2 Standard Single Room, check-in Dec 28, my name is Vikram",
        },
    )
    assert t2.status_code == 200
    assert "how many nights" in t2.json()["reply_text"].lower()

    t3 = client.post(
        f"/api/v1/agents/{agent_id}/test",
        json={"session_id": sid, "message": "2 nights"},
    )
    assert t3.status_code == 200
    assert "how many guests" in t3.json()["reply_text"].lower()

    t4 = client.post(
        f"/api/v1/agents/{agent_id}/test",
        json={"session_id": sid, "message": "2 guests"},
    )
    assert t4.status_code == 200
    assert "confirm" in t4.json()["reply_text"].lower()

    t5 = client.post(
        f"/api/v1/agents/{agent_id}/test",
        json={"session_id": sid, "message": "Yes confirm the order"},
    )
    assert t5.status_code == 200
    assert t5.json()["order_created_id"] is not None

    calls = client.get("/api/v1/calls").json()
    assert calls["total"] >= 1


def test_exotel_config_never_exposes_secrets(client):
    res = client.post(
        "/api/v1/integrations/exotel/configure",
        json={
            "exotel_account_sid": "AC_TEST_123",
            "exotel_api_key": "secret_key_xyz",
            "exotel_api_token": "secret_token_abc",
            "exotel_number": "+918012345678",
            "exotel_app_id": "app_999",
            "landing_flow": "Voicebot Flow",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert "secret_key_xyz" not in str(body)
    assert "secret_token_abc" not in str(body)
    assert body["has_api_key"] is True
    assert body["has_api_token"] is True


def test_dashboard_analytics_and_websockets(client):
    stats = client.get("/api/v1/dashboard/stats").json()
    assert stats["total_orders"] >= 2
    assert stats["total_revenue"] > 0

    with client.websocket_connect("/ws/dashboard?business_id=1") as ws:
        assert ws is not None

    for ws_path in ["/exotel/media", "/ws/exotel/media"]:
        with client.websocket_connect(ws_path) as exo_ws:
            exo_ws.send_json({"event": "connected", "protocol": "call"})
            exo_ws.send_json(
                {
                    "event": "start",
                    "stream_sid": "stream-test-1",
                    "start": {
                        "stream_sid": "stream-test-1",
                        "call_sid": "exo-call-ws-1",
                        "from": "+919988776655",
                        "to": "+918012345678",
                        "media_format": {"encoding": "linear16", "sample_rate": 8000},
                    },
                }
            )
            exo_ws.send_json({"event": "stop", "stream_sid": "stream-test-1"})


def test_audio_conversion_to_exotel_pcm():
    import io
    import wave
    from services.audio_handler import chunk_pcm, convert_audio_to_exotel_pcm

    # Create a 24kHz stereo 16-bit WAV (0.5s = 12000 frames)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\x10\x00\x20\x00" * 12000)

    pcm = convert_audio_to_exotel_pcm(buf.getvalue(), target_sample_rate=8000)
    assert not pcm.startswith(b"RIFF")
    # 0.5s at 8kHz mono 16-bit = 8000 bytes
    assert 7900 <= len(pcm) <= 8100
    assert len(pcm) % 2 == 0
    chunks = chunk_pcm(pcm, chunk_size=3200)
    assert len(chunks) == 3

    # Invalid/empty payloads must safely return empty PCM without crashing
    assert convert_audio_to_exotel_pcm(b"", target_sample_rate=8000) == b""
    assert convert_audio_to_exotel_pcm(b'{"error":"bad"}', target_sample_rate=8000) == b""


def test_tts_json_base64_and_invalid_extraction():
    import base64
    import io
    import wave
    import httpx
    from services.voice_agent import VoiceAgentAdapter

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x01\x00" * 400)
    wav_bytes = buf.getvalue()
    b64_wav = base64.b64encode(wav_bytes).decode("ascii")

    # Sarvam JSON format: {"audios": ["<base64>"]}
    json_resp = httpx.Response(
        200,
        headers={"content-type": "application/json"},
        json={"request_id": "req-1", "audios": [b64_wav]},
    )
    assert VoiceAgentAdapter._extract_tts_audio_bytes(json_resp) == wav_bytes

    # RapidRouter wrapped envelope: {"ok": true, "data": {"audios": ["<base64>"]}}
    wrapped_resp = httpx.Response(
        200,
        headers={"content-type": "application/json"},
        json={"ok": True, "data": {"audios": [b64_wav]}},
    )
    assert VoiceAgentAdapter._extract_tts_audio_bytes(wrapped_resp) == wav_bytes

    # Invalid base64 returns None safely
    bad_b64_resp = httpx.Response(
        200,
        headers={"content-type": "application/json"},
        json={"audios": ["not_valid_base64!!!"]},
    )
    assert VoiceAgentAdapter._extract_tts_audio_bytes(bad_b64_resp) is None

    # Empty body returns None safely
    empty_resp = httpx.Response(200, headers={"content-type": "audio/wav"}, content=b"")
    assert VoiceAgentAdapter._extract_tts_audio_bytes(empty_resp) is None

    # STT wrapped envelope: {"ok": true, "data": {"transcript": "yes"}}
    stt_wrapped = httpx.Response(
        200,
        headers={"content-type": "application/json"},
        json={"ok": True, "data": {"transcript": "yes I want Paneer Tikka"}},
    )
    assert VoiceAgentAdapter._extract_stt_transcript(stt_wrapped) == "yes I want Paneer Tikka"


def test_vad_endpointing():
    import struct
    from services.audio_handler import VoiceActivityDetector

    vad = VoiceActivityDetector(
        sample_rate=8000,
        speech_threshold=200,
        min_speech_ms=200,
        endpoint_silence_ms=400,
        pre_roll_ms=100,
    )
    # 100ms chunk = 800 samples = 1600 bytes
    silent_chunk = b"\x00\x00" * 800
    voiced_chunk = struct.pack("<800h", *([1500] * 800))

    # Silence should not trigger an utterance
    for _ in range(5):
        assert vad.process_chunk(silent_chunk) is None

    # 300ms of speech should not emit yet until trailing silence
    for _ in range(3):
        assert vad.process_chunk(voiced_chunk) is None

    # 400ms of trailing silence should trigger end-of-utterance
    emitted = None
    for _ in range(4):
        res = vad.process_chunk(silent_chunk)
        if res is not None:
            emitted = res
    assert emitted is not None
    assert len(emitted) > len(voiced_chunk)


def test_vad_can_confirm_fast_barge_in_without_losing_its_settings():
    import struct
    from services.audio_handler import VoiceActivityDetector

    # Three 20 ms voiced frames meet the 60 ms barge-in threshold. This is
    # deliberately faster than normal endpointing, so TTS can be interrupted.
    vad = VoiceActivityDetector(
        sample_rate=8000,
        speech_threshold=450,
        min_speech_ms=60,
        endpoint_silence_ms=550,
        pre_roll_ms=0,
    )
    voiced_20ms = struct.pack("<160h", *([1200] * 160))
    vad.process_chunk(voiced_20ms)
    assert vad.speech_started is False
    vad.process_chunk(voiced_20ms)
    assert vad.speech_started is False
    vad.process_chunk(voiced_20ms)
    assert vad.speech_started is True

    # A new media rate preserves the configured 60 ms / 550 ms timings rather
    # than reverting to the detector defaults.
    vad.set_sample_rate(16000)
    assert vad.speech_started is False
    assert vad.min_speech_bytes == 1920
    assert vad.endpoint_silence_bytes == 17600


def test_tts_number_normalization_to_english_words():
    from services.voice_agent import VoiceAgentAdapter

    out = VoiceAgentAdapter._normalize_tts_text("Deluxe King Room is ₹4500 with 5% tax, total 4725.50 rupees.")
    assert "four thousand five hundred rupees" in out
    assert "five percent" in out
    assert "four thousand seven hundred twenty five point five rupees" in out
    assert "₹" not in out


def test_selected_language_is_an_immutable_response_lock():
    from services.voice_agent import VoiceAgentAdapter

    adapter = VoiceAgentAdapter()
    state = adapter._state_for_turn({"items": []}, "Please speak in Hindi")
    assert state["preferred_language"] == "hi-IN"

    # Even if a provider tries to switch the code and answers in English, the
    # persisted language wins and the visible reply is replaced safely.
    turn = adapter._finalize_turn(
        state,
        {
            "reply_text": "I can help you in English.",
            "order_state": {"preferred_language": "en-IN"},
            "confirm_order": False,
            "end_call": False,
        },
    )
    assert turn["order_state"]["preferred_language"] == "hi-IN"
    assert turn["reply_text"] != "I can help you in English."
    assert "कृपया" in turn["reply_text"]

    # A reply in a different Indic script is also rejected instead of leaking
    # into the conversation after the lock has been established.
    telugu_turn = adapter._finalize_turn(
        {"preferred_language": "te-IN"},
        {"reply_text": "माफ़ कीजिए, मैं आपकी सहायता कर सकता हूँ।"},
    )
    assert "దయచేసి" in telugu_turn["reply_text"]
