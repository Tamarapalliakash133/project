import json
import logging
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import CallSession
from app.schemas import OrderCreate, OrderItemIn, OrderOut, SimulateVoiceRequest, SimulateVoiceResponse
from app.services.exotel_service import exotel_service
from app.services.gemini_service import gemini_agent
from app.services.order_service import create_order_in_db, serialize_order
from app.services.sarvam_service import sarvam_service
from app.websocket_manager import ws_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/voice", tags=["Voice AI"])


def _get_or_create_session(db: Session, call_sid: str, caller_phone: str) -> CallSession:
    session = db.query(CallSession).filter(CallSession.call_sid == call_sid).first()
    if not session:
        session = CallSession(
            call_sid=call_sid,
            caller_phone=caller_phone,
            history_json="[]",
            order_state_json=json.dumps({"customer_phone": caller_phone, "items": []}),
            status="active",
        )
        db.add(session)
        db.commit()
        db.refresh(session)
    return session


async def _run_conversation_turn(
    db: Session,
    session: CallSession,
    user_text: str,
    source: str,
) -> Dict[str, Any]:
    history = json.loads(session.history_json or "[]")
    state = json.loads(session.order_state_json or "{}")

    result = await gemini_agent.process_turn(
        db=db,
        history=history,
        current_state=state,
        user_message=user_text,
        caller_phone=session.caller_phone,
    )

    reply_text = result["reply_text"]
    new_state = result.get("order_state") or state
    confirm_order = bool(result.get("confirm_order"))
    end_call = bool(result.get("end_call"))

    history.append({"role": "user", "text": user_text})
    history.append({"role": "assistant", "text": reply_text})

    created_order = None
    if confirm_order and new_state.get("items"):
        try:
            order_payload = OrderCreate(
                customer_name=new_state.get("customer_name") or "Hotel Guest",
                customer_phone=new_state.get("customer_phone") or session.caller_phone or "Unknown",
                order_type=new_state.get("order_type") or "Room Service",
                delivery_location=new_state.get("delivery_location") or "Room Service",
                special_instructions=new_state.get("special_instructions") or "",
                source=source,
                call_sid=session.call_sid,
                items=[
                    OrderItemIn(
                        item_name=i["item_name"],
                        quantity=int(i.get("quantity", 1)),
                    )
                    for i in new_state["items"]
                ],
            )
            created_order = create_order_in_db(db, order_payload)
            serialized = serialize_order(created_order)
            await ws_manager.broadcast("order_created", serialized)
            session.status = "completed"
        except ValueError as exc:
            # An item was unavailable or invalid; ask customer to adjust instead of ending call
            reply_text = f"Before I finalize your order: {exc} What would you like instead?"
            end_call = False
            history[-1]["text"] = reply_text

    if end_call and session.status == "active":
        session.status = "ended"

    session.history_json = json.dumps(history)
    session.order_state_json = json.dumps(new_state)
    db.commit()

    audio_url = await sarvam_service.text_to_speech(reply_text)
    return {
        "reply_text": reply_text,
        "audio_url": audio_url,
        "order_created": created_order,
        "call_ended": end_call,
        "extracted_state": new_state,
    }


@router.api_route("/exotel/incoming", methods=["GET", "POST"])
async def exotel_incoming_call(request: Request, db: Session = Depends(get_db)):
    """Exotel webhook when a customer calls the hotel's virtual number."""
    params = dict(request.query_params)
    if request.method == "POST":
        form = await request.form()
        params.update({k: str(v) for k, v in form.items()})

    call_sid = params.get("CallSid") or f"exo-{uuid.uuid4().hex[:10]}"
    caller_phone = params.get("From") or params.get("CallFrom") or "+910000000000"

    session = _get_or_create_session(db, call_sid, caller_phone)
    greeting = (
        f"Thank you for calling {settings.HOTEL_NAME}. "
        "I am your AI dining assistant. Would you like to hear today's menu or place a food order?"
    )

    history = json.loads(session.history_json or "[]")
    if not history:
        history.append({"role": "assistant", "text": greeting})
        session.history_json = json.dumps(history)
        db.commit()

    audio_url = await sarvam_service.text_to_speech(greeting)
    xml_body = exotel_service.build_voice_xml(
        text=greeting,
        audio_url=audio_url,
        action_url=f"{settings.BASE_URL.rstrip('/')}/api/voice/exotel/respond?CallSid={call_sid}&From={caller_phone}",
        end_call=False,
    )
    return Response(content=xml_body, media_type="application/xml")


@router.api_route("/exotel/respond", methods=["GET", "POST"])
async def exotel_respond(request: Request, db: Session = Depends(get_db)):
    """Exotel callback after caller speaks (receives RecordingUrl or SpeechResult)."""
    params = dict(request.query_params)
    if request.method == "POST":
        form = await request.form()
        params.update({k: str(v) for k, v in form.items()})

    call_sid = params.get("CallSid") or f"exo-{uuid.uuid4().hex[:10]}"
    caller_phone = params.get("From") or params.get("CallFrom") or "+910000000000"
    recording_url = params.get("RecordingUrl")
    transcript = params.get("SpeechResult") or params.get("Digits") or ""

    session = _get_or_create_session(db, call_sid, caller_phone)

    if recording_url and not transcript:
        try:
            audio_bytes = await exotel_service.download_recording(recording_url)
            transcript = await sarvam_service.speech_to_text(audio_bytes, filename="exotel.wav")
        except Exception as exc:
            logger.exception("Failed to transcribe Exotel recording: %s", exc)
            transcript = ""

    if not transcript.strip():
        retry_msg = "I didn't catch that. Could you please repeat what you would like to order?"
        audio_url = await sarvam_service.text_to_speech(retry_msg)
        xml_body = exotel_service.build_voice_xml(
            text=retry_msg,
            audio_url=audio_url,
            action_url=f"{settings.BASE_URL.rstrip('/')}/api/voice/exotel/respond?CallSid={call_sid}&From={caller_phone}",
            end_call=False,
        )
        return Response(content=xml_body, media_type="application/xml")

    turn = await _run_conversation_turn(
        db=db,
        session=session,
        user_text=transcript,
        source="AI Voice Call (Exotel)",
    )
    xml_body = exotel_service.build_voice_xml(
        text=turn["reply_text"],
        audio_url=turn["audio_url"],
        action_url=f"{settings.BASE_URL.rstrip('/')}/api/voice/exotel/respond?CallSid={call_sid}&From={caller_phone}",
        end_call=turn["call_ended"],
    )
    return Response(content=xml_body, media_type="application/xml")


@router.post("/simulate", response_model=SimulateVoiceResponse)
async def simulate_voice_turn(payload: SimulateVoiceRequest, db: Session = Depends(get_db)):
    """Simulate a voice call turn via text (uses Gemini Flash + Sarvam TTS + DB)."""
    session_id = payload.session_id or f"sim-{uuid.uuid4().hex[:10]}"
    session = _get_or_create_session(db, session_id, payload.caller_phone)

    turn = await _run_conversation_turn(
        db=db,
        session=session,
        user_text=payload.message,
        source="AI Voice Call",
    )
    order_out = OrderOut.model_validate(turn["order_created"]) if turn["order_created"] else None
    return SimulateVoiceResponse(
        session_id=session_id,
        reply_text=turn["reply_text"],
        audio_url=turn["audio_url"],
        order_created=order_out,
        call_ended=turn["call_ended"],
        extracted_state=turn["extracted_state"],
    )


@router.post("/simulate-audio", response_model=SimulateVoiceResponse)
async def simulate_voice_audio(
    file: UploadFile = File(...),
    session_id: Optional[str] = Form(default=None),
    caller_phone: str = Form(default="+919876543210"),
    db: Session = Depends(get_db),
):
    """Simulate a voice call turn using an uploaded audio clip (Sarvam STT -> Gemini -> Sarvam TTS)."""
    audio_bytes = await file.read()
    try:
        transcript = await sarvam_service.speech_to_text(audio_bytes, filename=file.filename or "audio.wav")
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not transcript:
        raise HTTPException(status_code=400, detail="Could not transcribe any speech from audio.")

    sid = session_id or f"sim-{uuid.uuid4().hex[:10]}"
    session = _get_or_create_session(db, sid, caller_phone)
    turn = await _run_conversation_turn(
        db=db,
        session=session,
        user_text=transcript,
        source="AI Voice Call",
    )
    order_out = OrderOut.model_validate(turn["order_created"]) if turn["order_created"] else None
    return SimulateVoiceResponse(
        session_id=sid,
        reply_text=turn["reply_text"],
        audio_url=turn["audio_url"],
        order_created=order_out,
        call_ended=turn["call_ended"],
        extracted_state=turn["extracted_state"],
    )
