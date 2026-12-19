import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Tuple
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from database.connection import SessionLocal
from models.agent import Agent
from models.business import Business, PhoneNumber
from models.call import Call
from schemas.order import OrderCreate, OrderItemIn
from services.audio_handler import (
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


async def _send_tts_to_exotel(
    websocket: WebSocket,
    stream_sid: str,
    tts_bytes: bytes,
    target_sample_rate: int,
    sequence_number: int,
) -> Tuple[int, float]:
    """
    Convert TTS audio to raw Exotel PCM (mono 16-bit LE) and stream in 200ms chunks.
    Returns (updated_sequence_number, audio_duration_seconds).
    """
    pcm_bytes = convert_audio_to_exotel_pcm(tts_bytes, target_sample_rate=target_sample_rate)
    if not pcm_bytes:
        return sequence_number, 0.0

    duration_secs = len(pcm_bytes) / float(target_sample_rate * 2)
    chunk_size = int(target_sample_rate * 2 * 0.2)  # 200ms of 16-bit mono PCM (3200 bytes at 8kHz)
    for frame in chunk_pcm(pcm_bytes, chunk_size=chunk_size):
        sequence_number += 1
        await websocket.send_text(
            json.dumps(
                {
                    "event": "media",
                    "stream_sid": stream_sid,
                    "sequence_number": str(sequence_number),
                    "media": {"payload": encode_exotel_media(frame)},
                }
            )
        )

    await websocket.send_text(
        json.dumps(
            {
                "event": "mark",
                "stream_sid": stream_sid,
                "mark": {"name": f"tts_done_{sequence_number}"},
            }
        )
    )
    return sequence_number, duration_secs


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
    outbound_seq = 0
    ignore_audio_until = 0.0
    pcm_buffer = bytearray()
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
                        outbound_seq, dur = await _send_tts_to_exotel(
                            websocket, stream_sid, tts_bytes, target_sample_rate, outbound_seq
                        )
                        ignore_audio_until = time.monotonic() + dur + 0.35
                finally:
                    db.close()

            elif event == "mark":
                # Exotel finished playing a TTS segment; clear any echo captured during playback
                pcm_buffer.clear()

            elif event == "media":
                if time.monotonic() < ignore_audio_until:
                    continue

                media_obj = msg.get("media") or {}
                payload_b64 = media_obj.get("payload")
                if payload_b64:
                    pcm_buffer.extend(decode_exotel_media(payload_b64))

                # Process utterance every ~2.5 seconds (target_sample_rate * 2 bytes/sample * 2.5s)
                if len(pcm_buffer) >= int(target_sample_rate * 2 * 2.5):
                    raw_pcm = bytes(pcm_buffer)
                    pcm_buffer.clear()
                    if not has_speech(raw_pcm):
                        continue
                    wav_bytes = pcm16_to_wav(raw_pcm, sample_rate=target_sample_rate)

                    db = SessionLocal()
                    try:
                        business = db.query(Business).filter(Business.id == business_id).first()
                        agent = (
                            db.query(Agent)
                            .filter(Agent.business_id == business_id, Agent.status == "active")
                            .first()
                        )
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

                            tts_bytes = await voice_agent.text_to_speech_bytes(
                                reply_text, voice=agent.voice if agent else None
                            )
                            if tts_bytes:
                                outbound_seq, dur = await _send_tts_to_exotel(
                                    websocket, stream_sid, tts_bytes, target_sample_rate, outbound_seq
                                )
                                ignore_audio_until = time.monotonic() + dur + 0.35
                    except Exception as exc:
                        logger.warning("Exotel media processing error: %s", exc)
                    finally:
                        db.close()

            elif event == "stop":
                break

    except WebSocketDisconnect:
        logger.info("Exotel Voicebot WebSocket disconnected: %s", call_sid)
    finally:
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
