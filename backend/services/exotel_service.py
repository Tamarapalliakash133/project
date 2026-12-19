import httpx
from sqlalchemy.orm import Session

from core.config import settings
from models.agent import Agent
from models.business import Business, PhoneNumber
from schemas.business import ExotelConfigOut


def build_exotel_config_out(
    db: Session,
    business: Business,
    phone: PhoneNumber,
) -> ExotelConfigOut:
    agent = (
        db.query(Agent)
        .filter(Agent.business_id == business.id, Agent.status == "active")
        .first()
    )
    ws_base = settings.BASE_URL.replace("http://", "ws://").replace("https://", "wss://").rstrip("/")
    ws_endpoint = phone.websocket_endpoint or f"{ws_base}/ws/exotel/media"

    return ExotelConfigOut(
        exotel_account_sid=phone.exotel_account_sid or "",
        exotel_number=phone.exotel_number or "",
        exotel_app_id=phone.exotel_app_id or "",
        landing_flow=phone.landing_flow or "Voicebot Flow",
        websocket_endpoint=ws_endpoint,
        integration_status=phone.integration_status or "Not Configured",
        has_api_key=bool(phone.exotel_api_key_enc),
        has_api_token=bool(phone.exotel_api_token_enc),
        connected_agent_name=agent.name if agent else None,
        last_connected_at=phone.last_connected_at,
    )


async def test_exotel_credentials(phone: PhoneNumber) -> dict:
    """Verify Exotel credentials against Exotel Account API without exposing secrets."""
    if not (phone.exotel_account_sid and phone.exotel_api_key_enc and phone.exotel_api_token_enc):
        return {
            "ok": False,
            "status": "Not Configured",
            "message": "Exotel Account SID, API Key, and API Token are required.",
        }

    url = (
        f"https://{settings.EXOTEL_SUBDOMAIN}/v1/Accounts/"
        f"{phone.exotel_account_sid}.json"
    )
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                url,
                auth=(phone.exotel_api_key_enc, phone.exotel_api_token_enc),
            )
            if resp.status_code == 200:
                return {
                    "ok": True,
                    "status": "Connected",
                    "message": "Successfully authenticated with Exotel API.",
                }
            return {
                "ok": False,
                "status": "Error",
                "message": f"Exotel API returned HTTP {resp.status_code}.",
            }
    except Exception as exc:
        return {
            "ok": False,
            "status": "Error",
            "message": f"Connection failed: {exc}",
        }
