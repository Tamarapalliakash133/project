import base64
import json
import logging
import re
import uuid
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy.orm import Session

from core.config import BASE_DIR, settings
from models.agent import Agent
from models.business import Business
from models.menu import MenuItem

logger = logging.getLogger(__name__)

AUDIO_DIR = BASE_DIR / "static" / "audio"
AUDIO_DIR.mkdir(parents=True, exist_ok=True)


class VoiceAgentAdapter:
    """
    Configurable Voice Agent Adapter.
    Preserves RapidRouter.ai integration (Sarvam STT sarvam/saarika-v2,
    Sarvam TTS sarvam/bulbul-v3, Gemini Flash LLM google/gemini-2.5-flash)
    and also supports forwarding to an external AGENT_ENDPOINT if configured.
    """

    @staticmethod
    def _extract_stt_transcript(resp: httpx.Response) -> str:
        payload = resp.json()
        target = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        transcript = ""
        for key in ("transcript", "text", "data"):
            val = target.get(key)
            if isinstance(val, str) and val.strip():
                transcript = val.strip()
                break
        logger.info(
            "STT response: status=%s, keys=%s, data_keys=%s, transcript=%r",
            resp.status_code,
            list(payload.keys()),
            list(target.keys()) if target is not payload else None,
            transcript,
        )
        return transcript

    async def speech_to_text(self, audio_bytes: bytes, filename: str = "audio.wav") -> str:
        if not settings.is_rapidrouter_configured:
            raise RuntimeError("RAPIDROUTER_API_KEY is not configured in backend/.env.")

        url = f"{settings.RAPIDROUTER_BASE_URL.rstrip('/')}/audio/transcriptions"
        headers = {
            "Authorization": f"Bearer {settings.RAPIDROUTER_API_KEY}",
            "Content-Type": "application/json",
        }
        body = {
            "model": settings.RAPIDROUTER_STT_MODEL,
            "audio_b64": base64.b64encode(audio_bytes).decode("ascii"),
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=headers, json=body)
            if resp.status_code >= 400:
                logger.warning("RapidRouter STT error %s: %s", resp.status_code, resp.text)
            resp.raise_for_status()
            return self._extract_stt_transcript(resp)

    @staticmethod
    def _normalize_tts_text(text: str) -> str:
        """Convert currency symbols to English words so Sarvam TTS speaks prices in English."""
        cleaned = re.sub(r"₹\s*(\d+(?:\.\d+)?)", r"\1 rupees", text.strip())
        cleaned = cleaned.replace("₹", "rupees ")
        return cleaned[:500]

    async def text_to_speech(
        self,
        text: str,
        voice: Optional[str] = None,
        language_code: str = "en-IN",
    ) -> Optional[str]:
        cleaned = (
            self._normalize_tts_text(text)
            if language_code == "en-IN"
            else text.strip()[:500]
        )
        if not cleaned or not settings.is_rapidrouter_configured:
            return None

        selected_voice = voice or settings.RAPIDROUTER_TTS_VOICE
        if selected_voice == "anushka" and "bulbul-v3" in settings.RAPIDROUTER_TTS_MODEL:
            selected_voice = "ritu"

        url = f"{settings.RAPIDROUTER_BASE_URL.rstrip('/')}/audio/speech"
        headers = {
            "Authorization": f"Bearer {settings.RAPIDROUTER_API_KEY}",
            "Content-Type": "application/json",
        }
        body = {
            "model": settings.RAPIDROUTER_TTS_MODEL,
            "input": cleaned,
            "voice": selected_voice,
            "language_code": language_code or "en-IN",
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, headers=headers, json=body)
                if resp.status_code >= 400:
                    logger.warning("RapidRouter Sarvam TTS error %s: %s", resp.status_code, resp.text)
                resp.raise_for_status()
                audio_bytes = self._extract_tts_audio_bytes(resp)
                if not audio_bytes:
                    return None
                ext = "wav" if audio_bytes[:4] == b"RIFF" else "mp3"
                file_name = f"{uuid.uuid4().hex}.{ext}"
                (AUDIO_DIR / file_name).write_bytes(audio_bytes)
                return f"/static/audio/{file_name}"
        except Exception as exc:
            logger.warning("RapidRouter Sarvam TTS failed: %s", exc)
            return None

    @staticmethod
    def _extract_tts_audio_bytes(resp: httpx.Response) -> Optional[bytes]:
        """
        Inspect TTS HTTP response (status, content-type, JSON/Base64 vs binary)
        and return validated audio bytes or None.
        """
        content_type = (resp.headers.get("content-type") or "").lower()
        raw = resp.content or b""
        logger.info(
            "TTS response: status=%s, content_type=%s, raw_bytes=%d",
            resp.status_code,
            content_type,
            len(raw),
        )
        if not raw:
            logger.warning("TTS response body is empty.")
            return None

        if "application/json" in content_type or raw.lstrip().startswith(b"{"):
            try:
                payload = resp.json()
            except Exception as exc:
                logger.error("Failed to parse JSON TTS response: %s", exc)
                return None

            target = payload.get("data") if isinstance(payload.get("data"), dict) else payload

            b64_audio = None
            field_found = None
            if isinstance(target.get("audios"), list) and target["audios"]:
                b64_audio = target["audios"][0]
                field_found = "audios[0]"
            else:
                for key in ("audio", "audio_b64", "audio_base64", "b64_json", "data"):
                    val = target.get(key)
                    if isinstance(val, str) and val:
                        b64_audio = val
                        field_found = key
                        break

            logger.info("TTS JSON audio field=%s", field_found or "missing")
            if not b64_audio or not isinstance(b64_audio, str):
                logger.warning(
                    "TTS JSON response missing valid audio field. Keys=%s, DataKeys=%s",
                    list(payload.keys()),
                    list(target.keys()) if target is not payload else None,
                )
                return None

            if "," in b64_audio and b64_audio.startswith("data:"):
                b64_audio = b64_audio.split(",", 1)[1]

            try:
                decoded = base64.b64decode(b64_audio, validate=True)
                logger.info("Decoded Base64 TTS audio: %d bytes", len(decoded))
                return decoded if decoded else None
            except Exception as exc:
                logger.error("Invalid Base64 in TTS JSON field %s: %s", field_found, exc)
                return None

        return raw

    async def text_to_speech_bytes(
        self,
        text: str,
        voice: Optional[str] = None,
        language_code: str = "en-IN",
    ) -> Optional[bytes]:
        cleaned = (
            self._normalize_tts_text(text)
            if language_code == "en-IN"
            else text.strip()[:500]
        )
        if not cleaned or not settings.is_rapidrouter_configured:
            return None

        selected_voice = voice or settings.RAPIDROUTER_TTS_VOICE
        if selected_voice == "anushka" and "bulbul-v3" in settings.RAPIDROUTER_TTS_MODEL:
            selected_voice = "ritu"

        url = f"{settings.RAPIDROUTER_BASE_URL.rstrip('/')}/audio/speech"
        headers = {
            "Authorization": f"Bearer {settings.RAPIDROUTER_API_KEY}",
            "Content-Type": "application/json",
        }
        body = {
            "model": settings.RAPIDROUTER_TTS_MODEL,
            "input": cleaned,
            "voice": selected_voice,
            "language_code": language_code or "en-IN",
            "response_format": "wav",
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, headers=headers, json=body)
                if resp.status_code >= 400:
                    logger.warning("RapidRouter TTS bytes error %s: %s", resp.status_code, resp.text)
                resp.raise_for_status()
                return self._extract_tts_audio_bytes(resp)
        except Exception as exc:
            logger.warning("RapidRouter TTS bytes failed: %s", exc)
            return None

    @staticmethod
    def _room_capacity_hint(name: str, category: str) -> str:
        lower = name.lower()
        if "single" in lower:
            return "max 1-2 guests (1 queen bed)"
        if "family" in lower or "villa" in lower or "presidential" in lower:
            return "max 4 guests (multiple beds)"
        if "suite" in lower:
            return "max 3 guests (1 king bed + sofa)"
        if "twin" in lower or "double" in lower:
            return "max 2-3 guests (2 beds)"
        return "max 2 guests (1 king bed)"

    def _build_menu_context(self, db: Session, business_id: int) -> str:
        items = (
            db.query(MenuItem)
            .filter(MenuItem.business_id == business_id)
            .order_by(MenuItem.category, MenuItem.name)
            .all()
        )
        available_lines = []
        unavailable_lines = []
        for item in items:
            cap = self._room_capacity_hint(item.name, item.category)
            if item.is_available and item.available_rooms > 0:
                available_lines.append(
                    f"- {item.name} ({item.category}, {cap}): {item.price:.0f} rupees per night "
                    f"({item.available_rooms} rooms available) — {item.description}"
                )
            else:
                alt = f" | Suggested alternatives: {item.alternatives}" if item.alternatives else ""
                unavailable_lines.append(f"- {item.name} ({item.category}, {cap}): SOLD OUT / UNAVAILABLE{alt}")

        return (
            "AVAILABLE ROOM TYPES:\n"
            + "\n".join(available_lines)
            + "\n\nSOLD OUT ROOMS (Suggest alternatives instead):\n"
            + ("\n".join(unavailable_lines) if unavailable_lines else "- None")
        )

    def _build_system_prompt(self, db: Session, business: Business, agent: Optional[Agent]) -> str:
        menu_text = self._build_menu_context(db, business.id)
        custom_prompt = agent.system_prompt if agent and agent.system_prompt else ""
        extra_instructions = agent.conversation_instructions if agent and agent.conversation_instructions else ""

        return f"""You are the AI Room Booking Concierge for {business.name}.
{custom_prompt}
{extra_instructions}

WORKFLOW RULES:
1. LANGUAGE SELECTION & LOCK: If `order_state.preferred_language` is null/empty, first ask the caller which language they prefer (English, Hindi, Telugu, Tamil, Kannada, etc.) unless they already stated a language in their message. As soon as the caller specifies or speaks in a preferred language, set `order_state.preferred_language` to its BCP-47 code (`"en-IN"` for English, `"hi-IN"` for Hindi, `"te-IN"` for Telugu, `"ta-IN"` for Tamil, `"kn-IN"` for Kannada, `"ml-IN"` for Malayalam, `"mr-IN"` for Marathi, `"bn-IN"` for Bengali, `"gu-IN"` for Gujarati, `"pa-IN"` for Punjabi) and from that moment on, speak ONLY in that chosen language for the entire rest of the call.
2. When speaking English (`"en-IN"`), state prices as "4500 rupees per night" (NEVER use the "₹" symbol). When speaking another language, state prices naturally in that language.
3. Share room types, bed capacities, and nightly rates only from the live room inventory below.
4. If a requested room type is sold out/unavailable, inform the caller and suggest the listed alternatives.
5. GUEST CAPACITY & HUMAN-LIKE PERSUASION: Always check how many guests are staying. If the group size exceeds the room's bed capacity (for example, 4 guests asking for 1 room that only sleeps 2), warmly and honestly explain in the caller's chosen language that while a room is available, one room won't have enough beds for everyone to stay comfortably. Then persuasively suggest booking a Family Connecting Room / Garden Pool Villa or two rooms side-by-side.
6. Collect: customer_name, customer_phone, room type and quantity (number of nights/rooms), check-in date and guest count (put this in delivery_address, e.g. "Check-in: 25 Dec, 4 guests"), and any special requests (notes).
7. Read back the booking summary with nightly rate, number of nights, 5% tax, and total bill, then ask for confirmation.
8. Never set confirm_order to true until the caller explicitly confirms the reservation.
9. Keep spoken replies concise (under 3 sentences, no markdown).

{menu_text}

RESPONSE JSON SCHEMA:
{{
  "reply_text": "Spoken reply to caller in preferred_language",
  "order_state": {{
    "preferred_language": "en-IN | hi-IN | te-IN | ta-IN | kn-IN | ml-IN | mr-IN | bn-IN | gu-IN | pa-IN or null",
    "customer_name": "string or null",
    "customer_phone": "string or null",
    "delivery_address": "Check-in date and guest details or null",
    "notes": "string",
    "items": [{{"item_name": "Exact Room Type Name", "quantity": 1}}]
  }},
  "confirm_order": false,
  "end_call": false
}}
"""

    async def process_turn(
        self,
        db: Session,
        business: Business,
        agent: Optional[Agent],
        history: List[Dict[str, Any]],
        current_state: Dict[str, Any],
        user_message: str,
        caller_phone: str,
    ) -> Dict[str, Any]:
        # If an external custom agent endpoint is configured (not RapidRouter), forward to it
        if (
            agent
            and agent.adapter_endpoint
            and "rapidrouter.ai" not in agent.adapter_endpoint
            and settings.AGENT_API_KEY
        ):
            try:
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.post(
                        agent.adapter_endpoint,
                        headers={"Authorization": f"Bearer {settings.AGENT_API_KEY}"},
                        json={
                            "message": user_message,
                            "history": history[-12:],
                            "order_state": current_state,
                            "caller_phone": caller_phone,
                            "menu": self._build_menu_context(db, business.id),
                        },
                    )
                    resp.raise_for_status()
                    return resp.json()
            except Exception as exc:
                logger.warning("External agent adapter failed, falling back: %s", exc)

        if not settings.is_rapidrouter_configured:
            return self._fallback_response(db, business.id, current_state, user_message, caller_phone)

        system_prompt = self._build_system_prompt(db, business, agent)
        messages = [{"role": "system", "content": system_prompt}]
        for turn in history[-12:]:
            messages.append({"role": "user" if turn["role"] == "user" else "assistant", "content": turn["text"]})

        messages.append(
            {
                "role": "user",
                "content": f"{user_message}\n[Context: caller_phone={caller_phone}, state={json.dumps(current_state)}]",
            }
        )

        model_name = (agent.model if agent and agent.model else settings.RAPIDROUTER_LLM_MODEL)
        url = f"{settings.RAPIDROUTER_BASE_URL.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.RAPIDROUTER_API_KEY}",
            "Content-Type": "application/json",
        }
        body = {
            "model": model_name,
            "messages": messages,
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, headers=headers, json=body)
                resp.raise_for_status()
                payload = resp.json()
                target = (
                    payload["data"]
                    if isinstance(payload.get("data"), dict) and "choices" in payload["data"]
                    else payload
                )
                raw_text = (target["choices"][0]["message"]["content"] or "").strip()
                if raw_text.startswith("```"):
                    raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.S)
                parsed = json.loads(raw_text)
                parsed.setdefault("reply_text", "Could you please repeat that?")
                parsed.setdefault("order_state", current_state)
                parsed.setdefault("confirm_order", False)
                parsed.setdefault("end_call", False)
                return parsed
        except Exception as exc:
            logger.exception("RapidRouter LLM call failed: %s", exc)
            return {
                "reply_text": "I'm having a brief connection issue. Could you please repeat your order?",
                "order_state": current_state,
                "confirm_order": False,
                "end_call": False,
            }

    def _fallback_response(
        self,
        db: Session,
        business_id: int,
        current_state: Dict[str, Any],
        user_message: str,
        caller_phone: str,
    ) -> Dict[str, Any]:
        msg = user_message.lower()
        state = dict(current_state)
        state.setdefault("customer_phone", caller_phone)
        state.setdefault("items", [])

        menu_items = db.query(MenuItem).filter(MenuItem.business_id == business_id).all()
        matched_added = []
        unavailable_hits = []

        for item in menu_items:
            if item.name.lower() in msg:
                if item.is_available and item.available_rooms > 0:
                    qty = 1
                    m = re.search(rf"(\d+)\s+{re.escape(item.name.lower())}", msg)
                    if m:
                        qty = int(m.group(1))
                    state["items"].append({"item_name": item.name, "quantity": qty})
                    matched_added.append(f"{qty} {item.name}")
                else:
                    alt = f" Would you like {item.alternatives} instead?" if item.alternatives else ""
                    unavailable_hits.append(f"Sorry, {item.name} is currently unavailable.{alt}")

        if unavailable_hits:
            return {
                "reply_text": " ".join(unavailable_hits),
                "order_state": state,
                "confirm_order": False,
                "end_call": False,
            }

        if "menu" in msg or "room" in msg and not matched_added and not unavailable_hits:
            avail = [f"{m.name} ({m.price:.0f} rupees)" for m in menu_items if m.is_available][:5]
            return {
                "reply_text": f"We have {', '.join(avail)}, and more. Which room type would you like to book?",
                "order_state": state,
                "confirm_order": False,
                "end_call": False,
            }

        date_match = re.search(r"(?:check[- ]?in|date|on)\s+([a-zA-Z0-9 ,/-]{3,25})", msg)
        if date_match:
            state["delivery_address"] = f"Check-in: {date_match.group(1).strip()}"

        name_match = re.search(r"(?:my name is|i am|this is)\s+([a-zA-Z ]{2,30})", user_message, re.I)
        if name_match:
            state["customer_name"] = name_match.group(1).strip().title()

        if any(w in msg for w in ["confirm", "yes", "book", "go ahead"]) and state.get("items"):
            state.setdefault("customer_name", "Guest")
            state.setdefault("delivery_address", "Standard Check-in")
            return {
                "reply_text": (
                    f"Thank you {state['customer_name']}! Your room reservation for {state['delivery_address']} "
                    "is confirmed."
                ),
                "order_state": state,
                "confirm_order": True,
                "end_call": True,
            }

        if matched_added:
            return {
                "reply_text": (
                    f"Selected {', '.join(matched_added)}. Please share your name and check-in date, "
                    "or say confirm to complete the booking."
                ),
                "order_state": state,
                "confirm_order": False,
                "end_call": False,
            }

        return {
            "reply_text": (
                "Welcome! Ask about available rooms or say a room type like Deluxe King Room and your check-in date."
            ),
            "order_state": state,
            "confirm_order": False,
            "end_call": False,
        }


voice_agent = VoiceAgentAdapter()
