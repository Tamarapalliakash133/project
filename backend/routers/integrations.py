from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from core.config import settings
from core.dependencies import get_active_business
from database.connection import get_db
from models.business import Business, PhoneNumber
from models.call import Call
from schemas.business import ExotelConfigIn, ExotelConfigOut
from services.exotel_service import build_exotel_config_out, test_exotel_credentials
from websocket.dashboard import dashboard_ws_manager

router = APIRouter(prefix="/api/v1/integrations/exotel", tags=["Exotel Integration"])


def _get_or_create_phone(db: Session, business: Business) -> PhoneNumber:
    phone = db.query(PhoneNumber).filter(PhoneNumber.business_id == business.id).first()
    if not phone:
        ws_base = settings.BASE_URL.replace("http://", "ws://").replace("https://", "wss://").rstrip("/")
        phone = PhoneNumber(
            business_id=business.id,
            websocket_endpoint=f"{ws_base}/ws/exotel/media",
        )
        db.add(phone)
        db.commit()
        db.refresh(phone)
    return phone


@router.get("/config", response_model=ExotelConfigOut)
def get_exotel_config(
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    phone = _get_or_create_phone(db, business)
    return build_exotel_config_out(db, business, phone)


@router.post("/configure", response_model=ExotelConfigOut)
def configure_exotel(
    payload: ExotelConfigIn,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    phone = _get_or_create_phone(db, business)
    phone.exotel_account_sid = payload.exotel_account_sid.strip()
    phone.exotel_number = payload.exotel_number.strip()
    phone.exotel_app_id = payload.exotel_app_id.strip()
    phone.landing_flow = payload.landing_flow.strip() or "Voicebot Flow"
    if payload.exotel_api_key:
        phone.exotel_api_key_enc = payload.exotel_api_key.strip()
    if payload.exotel_api_token:
        phone.exotel_api_token_enc = payload.exotel_api_token.strip()

    if phone.exotel_account_sid and phone.exotel_api_key_enc and phone.exotel_api_token_enc:
        phone.integration_status = "Configured"
    db.commit()
    db.refresh(phone)
    return build_exotel_config_out(db, business, phone)


@router.post("/test")
async def test_exotel(
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    phone = _get_or_create_phone(db, business)
    result = await test_exotel_credentials(phone)
    phone.integration_status = result["status"]
    if result["ok"]:
        phone.last_connected_at = datetime.now(timezone.utc)
    db.commit()
    return result


@router.get("/status")
def get_exotel_status(
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    phone = _get_or_create_phone(db, business)
    return {
        "integration_status": phone.integration_status,
        "exotel_number": phone.exotel_number,
        "last_connected_at": phone.last_connected_at,
    }


@router.post("/webhook")
async def exotel_status_webhook(
    request: Request,
    db: Session = Depends(get_db),
    business: Business = Depends(get_active_business),
):
    """
    Processes supported Exotel call status callback events (Initiated, Ringing, Answered,
    Completed, Failed, Missed) and updates the database + dashboard in real time.
    """
    params = dict(request.query_params)
    try:
        form = await request.form()
        params.update({k: str(v) for k, v in form.items()})
    except Exception:
        pass

    call_sid = params.get("CallSid")
    if not call_sid:
        return {"status": "ignored", "reason": "Missing CallSid"}

    raw_status = (params.get("Status") or params.get("CallStatus") or "").lower()
    status_map = {
        "initiated": "Initiated",
        "ringing": "Ringing",
        "in-progress": "Answered",
        "answered": "Answered",
        "completed": "Completed",
        "failed": "Failed",
        "busy": "Missed",
        "no-answer": "Missed",
        "missed": "Missed",
    }
    mapped_status = status_map.get(raw_status)
    if not mapped_status:
        return {"status": "ignored", "reason": f"Unsupported callback status: {raw_status}"}

    call_rec = db.query(Call).filter(Call.call_sid == call_sid).first()
    if not call_rec:
        call_rec = Call(
            business_id=business.id,
            call_sid=call_sid,
            caller_number=params.get("From") or params.get("CallFrom") or "",
            call_direction="inbound",
            call_status=mapped_status,
        )
        db.add(call_rec)
    else:
        call_rec.call_status = mapped_status
        if params.get("RecordingUrl"):
            call_rec.recording_url = params["RecordingUrl"]
        if params.get("ConversationDuration") or params.get("Duration"):
            try:
                call_rec.duration = int(params.get("ConversationDuration") or params.get("Duration"))
            except ValueError:
                pass
        if mapped_status in ("Completed", "Failed", "Missed"):
            call_rec.ended_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(call_rec)

    event_name = "call_ended" if mapped_status in ("Completed", "Failed", "Missed") else "call_started"
    await dashboard_ws_manager.broadcast(
        event_name,
        {
            "id": call_rec.id,
            "call_sid": call_rec.call_sid,
            "caller_number": call_rec.caller_number,
            "call_status": call_rec.call_status,
            "duration": call_rec.duration,
        },
        business_id=business.id,
    )
    return {"status": "processed", "call_id": call_rec.id, "call_status": mapped_status}
