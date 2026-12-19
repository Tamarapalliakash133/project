import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from database.connection import SessionLocal
from models.agent import Agent
from models.business import Business, PhoneNumber
from models.call import Call
from schemas.order import OrderCreate, OrderItemIn
from services.audio_handler import (
    VoiceActivityDetector,
    chunk_pcm,
    convert_audio_to_exotel_pcm,
    decode_exotel_media,
    encode_exotel_media,
    has_speech,
    pcm16_to_wav,
)
from services.order_service import create_order_idempotent, serialize_order
from services.voice_agent import voice_agent
from websocket.dashboard import dashboard_ws_manager

logger = logging.getLogger(__name__)
router = APIRouter()


_FILLER_PHRASES = [
    "Just a moment, let me check that for you.",
    "One second please, checking our availability.",
    "Sure, give me a moment while I check.",
]
_FILLER_PCM_CACHE: dict[int, bytes] = {}


async def _get_filler_pcm(idx: int, voice: Optional[str], target_sample_rate: int) -> bytes:
    """Return cached 8kHz PCM for a quick conversational filler phrase."""
    if idx in _FILLER_PCM_CACHE:
        return _FILLER_PCM_CACHE[idx]
    phrase = _FILLER_PHRASES[idx % len(_FILLER_PHRASES)]
    tts_bytes = await voice_agent.text_to_speech_bytes(phrase, voice=voice)
    if not tts_bytes:
        return b""
    pcm = convert_audio_to_exotel_pcm(tts_bytes, target_sample_rate=target_sample_rate)
    if pcm:
        _FILLER_PCM_CACHE[idx] = pcm
    return pcm


async def _stream_pcm_to_exotel(
    websocket: WebSocket,
    stream_sid: str,
    pcm_bytes: bytes,
    target_sample_rate: int,
    seq_state: dict,
    on_done: Optional[callable] = None,
    send_clear_on_cancel: bool = True,
) -> None:
    """Stream raw PCM in real-time 200ms chunks so the receive loop stays responsive."""
    try:
        if not pcm_bytes:
            return

        chunk_size = int(target_sample_rate * 2 * 0.2)  # 200ms of 16-bit mono PCM
        for frame in chunk_pcm(pcm_bytes, chunk_size=chunk_size):
            seq_state["seq"] += 1
            await websocket.send_text(
                json.dumps(
                    {
                        "event": "media",
                        "stream_sid": stream_sid,
                        "sequence_number": str(seq_state["seq"]),
                        "media": {"payload": encode_exotel_media(frame)},
                    }
                )
            )
            await asyncio.sleep(0.18)

        await websocket.send_text(
            json.dumps(
                {
                    "event": "mark",
                    "stream_sid": stream_sid,
                    "mark": {"name": f"tts_done_{seq_state['seq']}"},
                }
            )
        )
    except asyncio.CancelledError:
        if send_clear_on_cancel:
            await websocket.send_text(
                json.dumps({"event": "clear", "stream_sid": stream_sid})
            )
        raise
    finally:
        if on_done:
            on_done()


async def _stream_tts_to_exotel(
    websocket: WebSocket,
    stream_sid: str,
    tts_bytes: bytes,
    target_sample_rate: int,
    seq_state: dict,
    on_done: callable,
) -> None:
    pcm_bytes = convert_audio_to_exotel_pcm(tts_bytes, target_sample_rate=target_sample_rate)
    await _stream_pcm_to_exotel(
        websocket, stream_sid, pcm_bytes, target_sample_rate, seq_state, on_done=on_done
    )


@router.websocket("/exotel/media")
@router.websocket("/ws/exotel/media")
async def exotel_media_websocket(websocket: WebSocket):
    """
    Exotel Voicebot WebSocket protocol handler (/exotel/media and /ws/exotel/media).
    Handles: connected, start, media (base64 linear16 8kHz PCM), dtmf, and stop events.
    """
    await websocket.accept()

    stream_sid = ""
    call_sid = f"exo-{uuid.uuid4().hex[:10]}"
    caller_number = "+910000000000"
    business_id = 1
    call_db_id = None
    target_sample_rate = 8000
    seq_state = {"seq": 0}
    tts_task: Optional[asyncio.Task] = None
    is_ai_speaking = False
    barge_in_bytes = 0
    filler_turn = 0
    vad = VoiceActivityDetector(sample_rate=target_sample_rate, endpoint_silence_ms=550)

    def _mark_tts_done() -> None:
        nonlocal is_ai_speaking
        is_ai_speaking = False

    async def _start_tts(tts_bytes: bytes) -> None:
        nonlocal tts_task, is_ai_speaking, barge_in_bytes
        if tts_task and not tts_task.done():
            tts_task.cancel()
            try:
                await tts_task
            except asyncio.CancelledError:
                pass
        barge_in_bytes = 0
        is_ai_speaking = True
        tts_task = asyncio.create_task(
            _stream_tts_to_exotel(
                websocket, stream_sid, tts_bytes, target_sample_rate, seq_state, _mark_tts_done
            )
        )
    history = []
    order_state = {"items": []}
    started_at = datetime.now(timezone.utc)

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            event = msg.get("event")

            if event == "connected":
                logger.info("Exotel Voicebot WebSocket connected: %s", msg)

            elif event == "start":
                start_data = msg.get("start") or {}
                stream_sid = msg.get("stream_sid") or start_data.get("stream_sid") or stream_sid
                call_sid = start_data.get("call_sid") or call_sid
                caller_number = start_data.get("from") or caller_number
                to_number = start_data.get("to") or ""
                media_format = start_data.get("media_format") or {}
                if media_format.get("sample_rate"):
                    try:
                        target_sample_rate = int(media_format["sample_rate"])
                    except (TypeError, ValueError):
                        target_sample_rate = 8000
                vad.set_sample_rate(target_sample_rate)

                db = SessionLocal()
                try:
                    phone_rec = (
                        db.query(PhoneNumber)
                        .filter(PhoneNumber.exotel_number == to_number)
                        .first()
                    )
                    if phone_rec:
                        business_id = phone_rec.business_id
                        phone_rec.last_connected_at = datetime.now(timezone.utc)
                        phone_rec.integration_status = "Connected"

                    business = db.query(Business).filter(Business.id == business_id).first()
                    agent = (
                        db.query(Agent)
                        .filter(Agent.business_id == business_id, Agent.status == "active")
                        .first()
                    )

                    call_rec = db.query(Call).filter(Call.call_sid == call_sid).first()
                    if not call_rec:
                        call_rec = Call(
                            business_id=business_id,
                            agent_id=agent.id if agent else None,
                            call_sid=call_sid,
                            caller_number=caller_number,
                            call_direction="inbound",
                            call_status="Answered",
                            started_at=started_at,
                        )
                        db.add(call_rec)
                    if agent:
                        agent.last_active_at = datetime.now(timezone.utc)
                    db.commit()
                    db.refresh(call_rec)
                    call_db_id = call_rec.id

                    await dashboard_ws_manager.broadcast(
                        "call_started",
                        {
                            "id": call_rec.id,
                            "call_sid": call_sid,
                            "caller_number": caller_number,
                            "call_status": "Answered",
                            "started_at": call_rec.started_at.isoformat(),
                        },
                        business_id=business_id,
                    )

                    greeting = (
                        agent.greeting_message
                        if agent and agent.greeting_message
                        else f"Thank you for calling {business.name if business else 'us'}. How may I take your order?"
                    )
                    history.append({"role": "assistant", "text": greeting})
                    tts_bytes = await voice_agent.text_to_speech_bytes(
                        greeting, voice=agent.voice if agent else None
                    )
                    if tts_bytes:
                        await _start_tts(tts_bytes)
                finally:
                    db.close()

            elif event == "mark":
                # Exotel finished playing a TTS segment
                is_ai_speaking = False
                barge_in_bytes = 0

            elif event == "media":
                media_obj = msg.get("media") or {}
                payload_b64 = media_obj.get("payload")
                if not payload_b64:
                    continue

                pcm_chunk = decode_exotel_media(payload_b64)

                # Barge-in detection while AI is speaking
                if is_ai_speaking:
                    if has_speech(pcm_chunk, min_avg_amp=650):
                        barge_in_bytes += len(pcm_chunk)
                        # ~200ms of clear user speech interrupts the AI immediately
                        if barge_in_bytes >= int(target_sample_rate * 2 * 0.2):
                            logger.info("User barge-in detected; interrupting AI playback.")
                            if tts_task and not tts_task.done():
                                tts_task.cancel()
                                try:
                                    await tts_task
                                except asyncio.CancelledError:
                                    pass
                            is_ai_speaking = False
                            barge_in_bytes = 0
                            vad.reset()
                            vad.process_chunk(pcm_chunk)
                    else:
                        barge_in_bytes = 0
                    continue

                utterance_pcm = vad.process_chunk(pcm_chunk)
                if utterance_pcm is not None:
                    wav_bytes = pcm16_to_wav(utterance_pcm, sample_rate=target_sample_rate)

                    db = SessionLocal()
                    try:
                        business = db.query(Business).filter(Business.id == business_id).first()
                        agent = (
                            db.query(Agent)
                            .filter(Agent.business_id == business_id, Agent.status == "active")
                            .first()
                        )
                        agent_voice = agent.voice if agent else None

                        # Play cached quick filler immediately if already warmed, while STT+LLM run
                        filler_task: Optional[asyncio.Task] = None
                        if filler_turn in _FILLER_PCM_CACHE:
                            filler_pcm = _FILLER_PCM_CACHE[filler_turn]
                            filler_task = asyncio.create_task(
                                _stream_pcm_to_exotel(
                                    websocket,
                                    stream_sid,
                                    filler_pcm,
                                    target_sample_rate,
                                    seq_state,
                                    send_clear_on_cancel=False,
                                )
                            )
                        else:
                            # Warm cache in background for future turns without blocking
                            asyncio.create_task(
                                _get_filler_pcm(filler_turn, agent_voice, target_sample_rate)
                            )
                        filler_turn = (filler_turn + 1) % len(_FILLER_PHRASES)

                        transcript = await voice_agent.speech_to_text(wav_bytes, filename="exotel.wav")
                        if transcript:
                            history.append({"role": "user", "text": transcript})
                            turn = await voice_agent.process_turn(
                                db=db,
                                business=business,
                                agent=agent,
                                history=history[:-1],
                                current_state=order_state,
                                user_message=transcript,
                                caller_phone=caller_number,
                            )
                            reply_text = turn["reply_text"]
                            order_state = turn.get("order_state") or order_state
                            history.append({"role": "assistant", "text": reply_text})

                            if turn.get("confirm_order") and order_state.get("items"):
                                try:
                                    order_payload = OrderCreate(
                                        customer_name=order_state.get("customer_name") or "Guest",
                                        customer_phone=order_state.get("customer_phone") or caller_number,
                                        delivery_address=order_state.get("delivery_address") or "Room Service",
                                        notes=order_state.get("notes") or "",
                                        conversation_summary=reply_text,
                                        call_id=call_db_id,
                                        idempotency_key=f"call-{call_sid}",
                                        items=[
                                            OrderItemIn(
                                                item_name=i["item_name"],
                                                quantity=int(i.get("quantity", 1)),
                                            )
                                            for i in order_state["items"]
                                        ],
                                    )
                                    order, created_new = create_order_idempotent(db, business, order_payload)
                                    if created_new:
                                        if call_db_id:
                                            call_rec = db.query(Call).filter(Call.id == call_db_id).first()
                                            if call_rec:
                                                call_rec.order_generated = True
                                        await dashboard_ws_manager.broadcast(
                                            "new_order",
                                            serialize_order(order),
                                            business_id=business_id,
                                        )
                                except ValueError as exc:
                                    reply_text = f"Before confirming: {exc} What would you like instead?"

                            if call_db_id:
                                call_rec = db.query(Call).filter(Call.id == call_db_id).first()
                                if call_rec:
                                    call_rec.transcript = json.dumps(history)
                                    call_rec.extracted_info = json.dumps(order_state)
                                    db.commit()

                            preferred_lang = order_state.get("preferred_language") or "en-IN"
                            tts_bytes = await voice_agent.text_to_speech_bytes(
                                reply_text, voice=agent_voice, language_code=preferred_lang
                            )
                            if filler_task and not filler_task.done():
                                await filler_task
                            if tts_bytes:
                                await _start_tts(tts_bytes)
                        elif filler_task and not filler_task.done():
                            filler_task.cancel()
                    except Exception as exc:
                        logger.warning("Exotel media processing error: %s", exc)
                    finally:
                        db.close()

            elif event == "stop":
                break

    except WebSocketDisconnect:
        logger.info("Exotel Voicebot WebSocket disconnected: %s", call_sid)
    finally:
        if tts_task and not tts_task.done():
            tts_task.cancel()
        ended_at = datetime.now(timezone.utc)
        duration = int((ended_at - started_at).total_seconds())
        if call_db_id:
            db = SessionLocal()
            try:
                call_rec = db.query(Call).filter(Call.id == call_db_id).first()
                if call_rec:
                    call_rec.call_status = "Completed"
                    call_rec.ended_at = ended_at
                    call_rec.duration = max(duration, call_rec.duration)
                    call_rec.transcript = json.dumps(history)
                    call_rec.extracted_info = json.dumps(order_state)
                    db.commit()
                    await dashboard_ws_manager.broadcast(
                        "call_ended",
                        {
                            "id": call_rec.id,
                            "call_sid": call_sid,
                            "call_status": "Completed",
                            "duration": call_rec.duration,
                            "order_generated": call_rec.order_generated,
                        },
                        business_id=business_id,
                    )
            finally:
                db.close()
