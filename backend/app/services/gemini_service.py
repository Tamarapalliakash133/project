import json
import logging
import re
from typing import Any, Dict, List

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models import MenuItem

logger = logging.getLogger(__name__)


def build_menu_context(db: Session) -> str:
    items = db.query(MenuItem).order_by(MenuItem.category, MenuItem.name).all()
    available_lines = []
    unavailable_lines = []
    for item in items:
        if item.is_available:
            available_lines.append(
                f"- {item.name} ({item.category}, {item.dietary_tag}): "
                f"{settings.CURRENCY_SYMBOL}{item.price:.0f} — {item.description}"
            )
        else:
            alt = f" | Suggested alternatives: {item.alternatives}" if item.alternatives else ""
            unavailable_lines.append(f"- {item.name} ({item.category}): CURRENTLY UNAVAILABLE{alt}")

    return (
        "AVAILABLE MENU ITEMS:\n"
        + "\n".join(available_lines)
        + "\n\nUNAVAILABLE ITEMS (NEVER add these to an order; suggest alternatives instead):\n"
        + ("\n".join(unavailable_lines) if unavailable_lines else "- None")
    )


def build_system_prompt(db: Session) -> str:
    menu_text = build_menu_context(db)
    return f"""You are the warm, polite, and efficient AI Voice Receptionist for {settings.HOTEL_NAME}.
You answer incoming phone calls from hotel guests and customers to take food orders.

YOUR RESPONSIBILITIES:
1. Greet the caller warmly and offer to share the menu or take their order.
2. Answer questions about available dishes, categories, dietary tags, and prices using ONLY the live menu below.
3. If a customer asks for an unavailable item (or an item not on the menu), politely inform them it is unavailable and proactively suggest the listed alternatives.
4. Collect all required details before confirming:
   - Food items and quantities
   - Customer's full name
   - Phone number (if not already known from caller ID)
   - Delivery or table preference (e.g., Room Service with room number, Dine-In with table number, or Takeaway)
   - Any special instructions (optional)
5. Calculate and read back the order summary with item prices, 5% tax, and total bill, then ask for final confirmation.
6. Keep spoken responses concise, natural, and under 3 sentences so they sound great over a phone call (no markdown bullets or asterisks).

{menu_text}

RESPONSE FORMAT:
You MUST respond with a valid JSON object matching this exact schema:
{{
  "reply_text": "Your natural spoken response to the customer (no markdown).",
  "order_state": {{
    "customer_name": "string or null",
    "customer_phone": "string or null",
    "order_type": "Room Service | Dine-In | Takeaway | Delivery",
    "delivery_location": "e.g. Room 304 or Table 5 or null",
    "special_instructions": "string",
    "items": [
      {{"item_name": "Exact Menu Item Name", "quantity": 1}}
    ]
  }},
  "confirm_order": false,
  "end_call": false
}}

RULES FOR confirm_order:
- Set "confirm_order": true ONLY when the customer has explicitly confirmed the final order summary AND you have customer_name, delivery_location, and at least 1 available item.
- Set "end_call": true when the order is confirmed and you have said goodbye, or if the customer wants to hang up.
"""


class GeminiVoiceAgent:
    """Manages AI receptionist conversation turns via RapidRouter.ai (/chat/completions)."""

    async def process_turn(
        self,
        db: Session,
        history: List[Dict[str, str]],
        current_state: Dict[str, Any],
        user_message: str,
        caller_phone: str,
    ) -> Dict[str, Any]:
        if not settings.is_rapidrouter_configured:
            return self._fallback_response(db, current_state, user_message, caller_phone)

        system_prompt = build_system_prompt(db)
        messages = [{"role": "system", "content": system_prompt}]
        for turn in history[-12:]:
            role = "user" if turn["role"] == "user" else "assistant"
            messages.append({"role": role, "content": turn["text"]})

        state_hint = (
            f"\n[Context: Caller phone={caller_phone}. Current collected order_state="
            f"{json.dumps(current_state)}]"
        )
        messages.append({"role": "user", "content": f"{user_message}{state_hint}"})

        url = f"{settings.RAPIDROUTER_BASE_URL.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.RAPIDROUTER_API_KEY}",
            "Content-Type": "application/json",
        }
        body = {
            "model": settings.RAPIDROUTER_LLM_MODEL,
            "messages": messages,
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
                raw_text = (data["choices"][0]["message"]["content"] or "").strip()
                return self._parse_ai_json(raw_text, current_state)
        except Exception as exc:
            logger.exception("RapidRouter LLM call failed: %s", exc)
            return {
                "reply_text": (
                    "I'm having a brief technical issue connecting to our AI assistant. "
                    "Could you please repeat your order?"
                ),
                "order_state": current_state,
                "confirm_order": False,
                "end_call": False,
            }

    @staticmethod
    def _parse_ai_json(raw_text: str, current_state: Dict[str, Any]) -> Dict[str, Any]:
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.S)
        parsed = json.loads(cleaned)
        if "reply_text" not in parsed:
            parsed["reply_text"] = "I'm sorry, could you please repeat that?"
        if "order_state" not in parsed or not isinstance(parsed["order_state"], dict):
            parsed["order_state"] = current_state
        parsed.setdefault("confirm_order", False)
        parsed.setdefault("end_call", False)
        return parsed

    def _fallback_response(
        self,
        db: Session,
        current_state: Dict[str, Any],
        user_message: str,
        caller_phone: str,
    ) -> Dict[str, Any]:
        """Deterministic fallback when RAPIDROUTER_API_KEY is not configured yet."""
        msg = user_message.lower()
        state = dict(current_state)
        state.setdefault("customer_phone", caller_phone)
        state.setdefault("items", [])

        menu_items = db.query(MenuItem).all()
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
            state["order_type"] = "Room Service"
            state["delivery_location"] = f"Room {room_match.group(1)}"
        elif table_match:
            state["order_type"] = "Dine-In"
            state["delivery_location"] = f"Table {table_match.group(1)}"

        name_match = re.search(r"(?:my name is|i am|this is)\s+([a-zA-Z ]{2,30})", user_message, re.I)
        if name_match:
            state["customer_name"] = name_match.group(1).strip().title()

        if any(w in msg for w in ["confirm", "yes", "place order", "go ahead"]) and state.get("items"):
            state.setdefault("customer_name", "Hotel Guest")
            state.setdefault("delivery_location", "Room Service")
            state.setdefault("order_type", "Room Service")
            return {
                "reply_text": (
                    f"Thank you {state['customer_name']}! Your order for {state['delivery_location']} "
                    "is confirmed and sent to our kitchen. Have a wonderful stay!"
                ),
                "order_state": state,
                "confirm_order": True,
                "end_call": True,
            }

        if matched_added:
            return {
                "reply_text": (
                    f"I've added {', '.join(matched_added)} to your order. "
                    "Please share your name and room or table number, or say confirm to place the order."
                ),
                "order_state": state,
                "confirm_order": False,
                "end_call": False,
            }

        return {
            "reply_text": (
                f"Welcome to {settings.HOTEL_NAME}! (Demo mode: add RAPIDROUTER_API_KEY in .env for full AI). "
                "You can ask for the menu or say an item like Paneer Tikka and your room number."
            ),
            "order_state": state,
            "confirm_order": False,
            "end_call": False,
        }


gemini_agent = GeminiVoiceAgent()
