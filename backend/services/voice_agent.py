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

    async def text_to_speech(self, text: str, voice: Optional[str] = None) -> Optional[str]:
        cleaned = self._normalize_tts_text(text)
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
            "language_code": "en-IN",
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

    async def text_to_speech_bytes(self, text: str, voice: Optional[str] = None) -> Optional[bytes]:
        cleaned = self._normalize_tts_text(text)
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
            "language_code": "en-IN",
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
            if item.is_available:
                available_lines.append(
                    f"- {item.name} ({item.category}): {item.price:.0f} rupees — {item.description}"
                )
            else:
                alt = f" | Alternatives: {item.alternatives}" if item.alternatives else ""
                unavailable_lines.append(f"- {item.name} ({item.category}): UNAVAILABLE{alt}")

        return (
            "AVAILABLE MENU ITEMS:\n"
            + "\n".join(available_lines)
            + "\n\nUNAVAILABLE ITEMS (Suggest alternatives instead):\n"
            + ("\n".join(unavailable_lines) if unavailable_lines else "- None")
        )

    def _build_system_prompt(self, db: Session, business: Business, agent: Optional[Agent]) -> str:
        menu_text = self._build_menu_context(db, business.id)
        custom_prompt = agent.system_prompt if agent and agent.system_prompt else ""
        extra_instructions = agent.conversation_instructions if agent and agent.conversation_instructions else ""

        return f"""You are the AI Voice Ordering Agent for {business.name}.
{custom_prompt}
{extra_instructions}

WORKFLOW RULES:
1. Always speak strictly in English. Never speak or write Hindi or any other language.
2. Always state prices in English words/numbers like "320 rupees" — NEVER use the "₹" symbol.
3. Share menu items and prices only from the live menu below.
4. If an item is unavailable, inform the customer and suggest the listed alternatives.
5. Collect: customer_name, customer_phone, ordered items & quantities, the exact full delivery_address (house/flat number, street, area, and landmark — do NOT ask for a room number or table number), and any notes.
6. Read back the order summary with prices in rupees, 5% tax, and total bill, then ask for confirmation.
7. Never set confirm_order to true until the customer explicitly confirms.
8. Keep spoken replies concise (under 3 sentences, no markdown).

{menu_text}

RESPONSE JSON SCHEMA:
{{
  "reply_text": "Spoken reply to customer",
  "order_state": {{
    "customer_name": "string or null",
    "customer_phone": "string or null",
    "delivery_address": "string or null",
    "notes": "string",
    "items": [{{"item_name": "Exact Menu Item Name", "quantity": 1}}]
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
                if item.is_available:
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

        if "menu" in msg:
            avail = [f"{m.name} ({settings.CURRENCY_SYMBOL}{m.price:.0f})" for m in menu_items if m.is_available][:6]
            return {
                "reply_text": f"Today we have {', '.join(avail)}, and more. What would you like to order?",
                "order_state": state,
                "confirm_order": False,
                "end_call": False,
            }

        room_match = re.search(r"room\s+(\w+)", msg)
        table_match = re.search(r"table\s+(\w+)", msg)
        if room_match:
            state["delivery_address"] = f"Room {room_match.group(1)}"
        elif table_match:
            state["delivery_address"] = f"Table {table_match.group(1)}"

        name_match = re.search(r"(?:my name is|i am|this is)\s+([a-zA-Z ]{2,30})", user_message, re.I)
        if name_match:
            state["customer_name"] = name_match.group(1).strip().title()

        if any(w in msg for w in ["confirm", "yes", "place order", "go ahead"]) and state.get("items"):
            state.setdefault("customer_name", "Guest")
            state.setdefault("delivery_address", "Room Service")
            return {
                "reply_text": (
                    f"Thank you {state['customer_name']}! Your order for {state['delivery_address']} "
                    "is confirmed and sent to our kitchen."
                ),
                "order_state": state,
                "confirm_order": True,
                "end_call": True,
            }

        if matched_added:
            return {
                "reply_text": (
                    f"Added {', '.join(matched_added)}. Please share your name and room/table or delivery address, "
                    "or say confirm to place the order."
                ),
                "order_state": state,
                "confirm_order": False,
                "end_call": False,
            }

        return {
            "reply_text": (
                "Welcome! Add RAPIDROUTER_API_KEY in backend/.env for full AI. "
                "You can ask for the menu or say an item like Paneer Tikka and Room 205."
            ),
            "order_state": state,
            "confirm_order": False,
            "end_call": False,
        }


voice_agent = VoiceAgentAdapter()
