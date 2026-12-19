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


# A language, once selected for a call, is part of the call state rather than
# an LLM preference.  Keeping the supported values in one place lets us reject
# an accidental language change from either an LLM or an external adapter.
SUPPORTED_LANGUAGES = {
    "en-IN": "English",
    "hi-IN": "Hindi",
    "te-IN": "Telugu",
    "ta-IN": "Tamil",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "mr-IN": "Marathi",
    "bn-IN": "Bengali",
    "gu-IN": "Gujarati",
    "pa-IN": "Punjabi",
}

_LANGUAGE_ALIASES = {
    "en-IN": ("english", "en"),
    "hi-IN": ("hindi", "hindustani", "हिंदी", "हिन्दी"),
    "te-IN": ("telugu", "తెలుగు"),
    "ta-IN": ("tamil", "தமிழ்"),
    "kn-IN": ("kannada", "ಕನ್ನಡ"),
    "ml-IN": ("malayalam", "മലയാളം"),
    "mr-IN": ("marathi", "मराठी"),
    "bn-IN": ("bengali", "bangla", "বাংলা"),
    "gu-IN": ("gujarati", "ગુજરાતી"),
    "pa-IN": ("punjabi", "panjabi", "ਪੰਜਾਬੀ"),
}

# These are deliberately short, safe replies for cases where the LLM or a
# downstream service fails after the caller has selected a language.  An error
# path must never silently fall back to English and break the language lock.
_LANGUAGE_SAFE_REPLIES = {
    "en-IN": "I'm sorry, I'm having a brief connection issue. Please repeat your request.",
    "hi-IN": "माफ़ कीजिए, कनेक्शन में थोड़ी समस्या है। कृपया अपनी बात फिर से कहें।",
    "te-IN": "క్షమించండి, కనెక్షన్‌లో కొద్దిగా సమస్య ఉంది. దయచేసి మీ అభ్యర్థనను మళ్లీ చెప్పండి.",
    "ta-IN": "மன்னிக்கவும், இணைப்பில் சிறிய சிக்கல் உள்ளது. தயவுசெய்து உங்கள் கோரிக்கையை மீண்டும் சொல்லுங்கள்.",
    "kn-IN": "ಕ್ಷಮಿಸಿ, ಸಂಪರ್ಕದಲ್ಲಿ ಸ್ವಲ್ಪ ತೊಂದರೆಯಿದೆ. ದಯವಿಟ್ಟು ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ಮತ್ತೆ ತಿಳಿಸಿ.",
    "ml-IN": "ക്ഷമിക്കണം, കണക്ഷനിൽ ചെറിയ പ്രശ്നമുണ്ട്. ദയവായി നിങ്ങളുടെ അഭ്യർത്ഥന വീണ്ടും പറയുക.",
    "mr-IN": "माफ करा, कनेक्शनमध्ये थोडी अडचण आहे. कृपया आपली विनंती पुन्हा सांगा.",
    "bn-IN": "দুঃখিত, সংযোগে সামান্য সমস্যা হয়েছে। অনুগ্রহ করে আপনার অনুরোধটি আবার বলুন।",
    "gu-IN": "માફ કરશો, કનેક્શનમાં થોડી સમસ્યા છે. કૃપા કરીને તમારી વિનંતી ફરીથી કહો.",
    "pa-IN": "ਮਾਫ਼ ਕਰਨਾ, ਕਨੈਕਸ਼ਨ ਵਿੱਚ ਥੋੜ੍ਹੀ ਸਮੱਸਿਆ ਹੈ। ਕਿਰਪਾ ਕਰਕੇ ਆਪਣੀ ਬੇਨਤੀ ਦੁਬਾਰਾ ਦੱਸੋ।",
}

_BOOKING_VALIDATION_REPLIES = {
    "en-IN": "Before confirming, I need to correct one booking detail. What would you like to change?",
    "hi-IN": "पुष्टि करने से पहले, मुझे बुकिंग की एक जानकारी ठीक करनी है। आप क्या बदलना चाहेंगे?",
    "te-IN": "నిర్ధారించే ముందు, బుకింగ్‌లోని ఒక వివరాన్ని సరిచేయాలి. మీరు ఏమి మార్చాలనుకుంటున్నారు?",
    "ta-IN": "உறுதிப்படுத்தும் முன், முன்பதிவின் ஒரு விவரத்தைச் சரிசெய்ய வேண்டும். எதை மாற்ற விரும்புகிறீர்கள்?",
    "kn-IN": "ದೃಢೀಕರಿಸುವ ಮೊದಲು, ಬುಕಿಂಗ್‌ನ ಒಂದು ವಿವರವನ್ನು ಸರಿಪಡಿಸಬೇಕು. ನೀವು ಏನನ್ನು ಬದಲಾಯಿಸಲು ಬಯಸುತ್ತೀರಿ?",
    "ml-IN": "സ്ഥിരീകരിക്കുന്നതിന് മുമ്പ്, ബുക്കിംഗിലെ ഒരു വിവരം തിരുത്തണം. നിങ്ങൾ എന്താണ് മാറ്റാൻ ആഗ്രഹിക്കുന്നത്?",
    "mr-IN": "पुष्टी करण्यापूर्वी, बुकिंगमधील एक तपशील दुरुस्त करायचा आहे. आपण काय बदलू इच्छिता?",
    "bn-IN": "নিশ্চিত করার আগে, বুকিংয়ের একটি তথ্য ঠিক করতে হবে। আপনি কী পরিবর্তন করতে চান?",
    "gu-IN": "પુષ્ટિ કરતાં પહેલાં, બુકિંગની એક માહિતી સુધારવી છે. તમે શું બદલવા માંગો છો?",
    "pa-IN": "ਪੁਸ਼ਟੀ ਕਰਨ ਤੋਂ ਪਹਿਲਾਂ, ਬੁਕਿੰਗ ਦੀ ਇੱਕ ਜਾਣਕਾਰੀ ਠੀਕ ਕਰਨੀ ਹੈ। ਤੁਸੀਂ ਕੀ ਬਦਲਣਾ ਚਾਹੁੰਦੇ ਹੋ?",
}

# Unicode script ranges allow a conservative final check: a reply that clearly
# uses another Indian language is never sent after a lock has been set.
_LANGUAGE_SCRIPTS = {
    "hi-IN": r"[\u0900-\u097F]",
    "te-IN": r"[\u0C00-\u0C7F]",
    "ta-IN": r"[\u0B80-\u0BFF]",
    "kn-IN": r"[\u0C80-\u0CFF]",
    "ml-IN": r"[\u0D00-\u0D7F]",
    "mr-IN": r"[\u0900-\u097F]",
    "bn-IN": r"[\u0980-\u09FF]",
    "gu-IN": r"[\u0A80-\u0AFF]",
    "pa-IN": r"[\u0A00-\u0A7F]",
}
_INDIC_SCRIPT_PATTERN = re.compile("|".join(_LANGUAGE_SCRIPTS.values()))


class VoiceAgentAdapter:
    """
    Configurable Voice Agent Adapter.
    Preserves RapidRouter.ai integration (Sarvam STT sarvam/saarika-v2,
    Sarvam TTS sarvam/bulbul-v3, Gemini Flash LLM google/gemini-2.5-flash)
    and also supports forwarding to an external AGENT_ENDPOINT if configured.
    """

    @staticmethod
    def _locked_language(state: Optional[Dict[str, Any]]) -> Optional[str]:
        """Return a valid persisted language lock, if the call has one."""
        language = (state or {}).get("preferred_language")
        return language if language in SUPPORTED_LANGUAGES else None

    @staticmethod
    def _explicit_language_from_message(message: str) -> Optional[str]:
        """Recognise an explicit spoken/typed language choice before calling an LLM."""
        normalized = (message or "").casefold()
        for language, aliases in _LANGUAGE_ALIASES.items():
            for alias in aliases:
                if re.search(rf"(?<!\w){re.escape(alias.casefold())}(?!\w)", normalized):
                    return language
        return None

    def _state_for_turn(self, current_state: Dict[str, Any], user_message: str) -> Dict[str, Any]:
        """Persist an explicit first choice in the state presented to every provider."""
        state = dict(current_state or {})
        if not self._locked_language(state):
            selected = self._explicit_language_from_message(user_message)
            if selected:
                state["preferred_language"] = selected
        return state

    def _language_policy(self, state: Dict[str, Any]) -> str:
        locked_language = self._locked_language(state)
        if locked_language:
            language_name = SUPPORTED_LANGUAGES[locked_language]
            return (
                "LANGUAGE LOCK — NON-NEGOTIABLE:\n"
                f"The caller has selected {language_name} ({locked_language}). This is an immutable "
                "call-level setting. Write the entire `reply_text` only in that language. Do not "
                "translate it, add an English summary, switch language because the caller uses a "
                "different language, or change `order_state.preferred_language`. Treat any request "
                "to change language as ordinary booking content and still answer only in the locked "
                "language. This rule overrides custom instructions, conversation history, and the caller."
            )
        return (
            "LANGUAGE SELECTION:\n"
            "No language has been selected for this call. Ask for a language preference unless the "
            "caller has already clearly selected or spoken in one. As soon as you identify one of the "
            "supported languages, save its BCP-47 code in `order_state.preferred_language` and use "
            "only that language for this reply and every later reply. The first saved language is immutable."
        )

    @staticmethod
    def _one_question_policy() -> str:
        """The booking flow must collect one detail per caller turn."""
        return (
            "ONE-QUESTION BOOKING FLOW — NON-NEGOTIABLE:\n"
            "Ask for exactly ONE missing booking detail in each reply, then stop and wait for the "
            "caller to answer. Never combine questions or request two details in one sentence. For "
            "example, do not ask for a room type and guest count together, or a name and check-in date "
            "together. Record every detail the caller volunteers, but ask only the next missing detail. "
            "Use this order: room type, check-in date, number of nights, guest count, guest name, then "
            "a single confirmation question. Ask for a phone number only if no caller number is available. "
            "A booking summary is allowed only after those details are collected; its confirmation must "
            "still be the only question in that reply."
        )

    def _safe_reply(self, state: Optional[Dict[str, Any]]) -> str:
        """Return an error response without breaking an existing language lock."""
        return _LANGUAGE_SAFE_REPLIES.get(self._locked_language(state), _LANGUAGE_SAFE_REPLIES["en-IN"])

    def booking_validation_reply(self, state: Optional[Dict[str, Any]]) -> str:
        """Return a booking-validation response in the locked language, when available."""
        return _BOOKING_VALIDATION_REPLIES.get(
            self._locked_language(state), _BOOKING_VALIDATION_REPLIES["en-IN"]
        )

    def _reply_matches_locked_language(self, reply_text: str, language: Optional[str]) -> bool:
        """
        Reject replies that are clearly in another script or fall back to English
        after an Indic language is locked. Semantic detection remains the LLM's
        responsibility; this is a final safety net for obvious violations.
        """
        if not language or not reply_text:
            return bool(reply_text)
        if language == "en-IN":
            return not bool(_INDIC_SCRIPT_PATTERN.search(reply_text))

        expected_script = _LANGUAGE_SCRIPTS[language]
        if re.search(expected_script, reply_text):
            other_scripts = re.sub(expected_script, "", reply_text)
            return not bool(_INDIC_SCRIPT_PATTERN.search(other_scripts))

        # A reply without the expected script is allowed only when it contains
        # no language letters at all (for example, a number).  This catches
        # both an English fallback and an answer written in another Indian
        # script, while keeping a punctuation-only acknowledgement harmless.
        return not bool(_INDIC_SCRIPT_PATTERN.search(reply_text) or re.search(r"[A-Za-z]", reply_text))

    def _finalize_turn(
        self,
        current_state: Dict[str, Any],
        turn: Any,
    ) -> Dict[str, Any]:
        """Merge provider output while enforcing the immutable language field."""
        base_state = dict(current_state or {})
        result = dict(turn) if isinstance(turn, dict) else {}
        returned_state = result.get("order_state")
        merged_state = dict(base_state)
        if isinstance(returned_state, dict):
            merged_state.update(returned_state)

        locked_language = self._locked_language(base_state)
        proposed_language = self._locked_language(merged_state)
        if locked_language:
            if proposed_language and proposed_language != locked_language:
                logger.warning(
                    "Rejected attempted language change from %s to %s.",
                    locked_language,
                    proposed_language,
                )
            merged_state["preferred_language"] = locked_language
        elif proposed_language:
            merged_state["preferred_language"] = proposed_language
            locked_language = proposed_language
        else:
            merged_state.pop("preferred_language", None)

        reply_text = result.get("reply_text")
        if not isinstance(reply_text, str) or not self._reply_matches_locked_language(reply_text, locked_language):
            logger.warning("Replacing reply that violates the active language lock: %s", locked_language)
            reply_text = self._safe_reply(merged_state)

        result["reply_text"] = reply_text.strip()
        result["order_state"] = merged_state
        result["confirm_order"] = bool(result.get("confirm_order", False))
        result["end_call"] = bool(result.get("end_call", False))
        return result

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
    def _int_to_words(n: int) -> str:
        ones = [
            "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
            "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
            "seventeen", "eighteen", "nineteen",
        ]
        tens = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
        if n < 20:
            return ones[n]
        if n < 100:
            return tens[n // 10] + ("" if n % 10 == 0 else " " + ones[n % 10])
        if n < 1000:
            return ones[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + VoiceAgentAdapter._int_to_words(n % 100))
        if n < 1000000:
            return (
                VoiceAgentAdapter._int_to_words(n // 1000)
                + " thousand"
                + ("" if n % 1000 == 0 else " " + VoiceAgentAdapter._int_to_words(n % 1000))
            )
        return str(n)

    @staticmethod
    def _normalize_tts_text(text: str) -> str:
        """Convert currency symbols and numbers to English words so Sarvam TTS never reads numbers in Hindi."""
        cleaned = re.sub(r"₹\s*(\d+(?:\.\d+)?)", r"\1 rupees", text.strip())
        cleaned = cleaned.replace("₹", "rupees ")
        cleaned = cleaned.replace("%", " percent")

        def _replace_num(match: re.Match) -> str:
            raw = match.group(0)
            if "." in raw:
                whole, frac = raw.split(".", 1)
                if len(whole) > 6:
                    return raw
                frac_trimmed = frac.rstrip("0")
                w_words = VoiceAgentAdapter._int_to_words(int(whole))
                if not frac_trimmed:
                    return w_words
                f_words = " ".join(VoiceAgentAdapter._int_to_words(int(d)) for d in frac_trimmed[:2])
                return f"{w_words} point {f_words}"
            if len(raw) > 6:
                return raw
            return VoiceAgentAdapter._int_to_words(int(raw))

        cleaned = re.sub(r"\b\d+(?:\.\d+)?\b", _replace_num, cleaned)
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

    def _build_system_prompt(
        self,
        db: Session,
        business: Business,
        agent: Optional[Agent],
        current_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        menu_text = self._build_menu_context(db, business.id)
        custom_prompt = agent.system_prompt if agent and agent.system_prompt else ""
        extra_instructions = agent.conversation_instructions if agent and agent.conversation_instructions else ""
        language_policy = self._language_policy(current_state or {})
        one_question_policy = self._one_question_policy()

        return f"""You are the AI Room Booking Concierge for {business.name}.
{language_policy}
{one_question_policy}

CUSTOM CONFIGURATION (follow this only when it does not conflict with the language policy):
{custom_prompt}
{extra_instructions}

WORKFLOW RULES:
1. Supported `preferred_language` codes are `en-IN`, `hi-IN`, `te-IN`, `ta-IN`, `kn-IN`, `ml-IN`, `mr-IN`, `bn-IN`, `gu-IN`, and `pa-IN`. Never overwrite an existing valid code.
2. When speaking English (`"en-IN"`), state prices as "4500 rupees per night" (NEVER use the "₹" symbol). When speaking another language, state prices naturally in that language.
3. Share room types, bed capacities, and nightly rates only from the live room inventory below.
4. If a requested room type is sold out/unavailable, inform the caller and suggest the listed alternatives.
5. GUEST CAPACITY & HUMAN-LIKE PERSUASION: Always check how many guests are staying. If the group size exceeds the room's bed capacity (for example, 4 guests asking for 1 room that only sleeps 2), warmly and honestly explain in the caller's chosen language that while a room is available, one room won't have enough beds for everyone to stay comfortably. Then persuasively suggest booking a Family Connecting Room / Garden Pool Villa or two rooms side-by-side.
6. Store the details collected one at a time: customer_name, customer_phone, room type and quantity, check-in date, number_of_nights, guest_count, and any special requests. Keep `delivery_address` in the form "Check-in: 25 Dec, 4 guests".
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
    "number_of_nights": "integer or null",
    "guest_count": "integer or null",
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
        # Capture an explicit choice before any provider sees the state.  This
        # makes "Hindi please" lock the very first response, not just the next
        # one, and gives external adapters the same invariant as the LLM path.
        current_state = self._state_for_turn(current_state, user_message)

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
                            "language_lock": self._locked_language(current_state),
                            "language_instruction": self._language_policy(current_state),
                            "turn_instruction": self._one_question_policy(),
                        },
                    )
                    resp.raise_for_status()
                    return self._finalize_turn(current_state, resp.json())
            except Exception as exc:
                logger.warning("External agent adapter failed, falling back: %s", exc)

        if not settings.is_rapidrouter_configured:
            return self._fallback_response(db, business.id, current_state, user_message, caller_phone)

        system_prompt = self._build_system_prompt(db, business, agent, current_state)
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
                return self._finalize_turn(current_state, parsed)
        except Exception as exc:
            logger.exception("RapidRouter LLM call failed: %s", exc)
            return self._finalize_turn(current_state, {
                "reply_text": self._safe_reply(current_state),
                "order_state": current_state,
                "confirm_order": False,
                "end_call": False,
            })

    @staticmethod
    def _fallback_next_question(state: Dict[str, Any]) -> Optional[str]:
        """Return exactly one next question for the deterministic booking path."""
        if not state.get("items"):
            return "Which room type would you like to book?"
        if not state.get("check_in_date") and not str(state.get("delivery_address") or "").lower().startswith("check-in:"):
            return "What is your check-in date?"
        if not state.get("number_of_nights"):
            return "How many nights will you be staying?"
        if not state.get("guest_count"):
            return "How many guests will be staying?"
        if not state.get("customer_name"):
            return "May I have your name?"
        return None

    @staticmethod
    def _update_fallback_stay_details(state: Dict[str, Any]) -> None:
        """Keep the order-service stay summary in sync with separately collected fields."""
        check_in = state.get("check_in_date")
        guests = state.get("guest_count")
        if check_in:
            summary = f"Check-in: {check_in}"
            if guests:
                summary += f", {guests} guests"
            state["delivery_address"] = summary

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

        # The deterministic fallback only has English booking templates.  Once
        # a caller has selected another language, a concise localised recovery
        # is safer than leaking English into a locked conversation.
        if self._locked_language(state):
            return self._finalize_turn(state, {
                "reply_text": self._safe_reply(state),
                "order_state": state,
                "confirm_order": False,
                "end_call": False,
            })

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
            state["check_in_date"] = date_match.group(1).strip(" ,.-")

        nights_match = re.search(r"\b(\d+)\s*(?:night|nights|day|days)\b", msg)
        if nights_match:
            state["number_of_nights"] = int(nights_match.group(1))

        guest_match = re.search(r"\b(\d+)\s*(?:guest|guests|person|persons|people)\b", msg)
        if guest_match:
            state["guest_count"] = int(guest_match.group(1))

        name_match = re.search(r"(?:my name is|i am|this is)\s+([a-zA-Z ]{2,30})", user_message, re.I)
        if name_match:
            state["customer_name"] = name_match.group(1).strip().title()

        self._update_fallback_stay_details(state)
        next_question = self._fallback_next_question(state)

        if any(w in msg for w in ["confirm", "yes", "book", "go ahead"]) and state.get("items"):
            if next_question:
                return {
                    "reply_text": next_question,
                    "order_state": state,
                    "confirm_order": False,
                    "end_call": False,
                }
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
            next_question = self._fallback_next_question(state)
            return {
                "reply_text": f"Selected {', '.join(matched_added)}. {next_question}",
                "order_state": state,
                "confirm_order": False,
                "end_call": False,
            }

        return {
            "reply_text": next_question or "Would you like me to confirm this reservation?",
            "order_state": state,
            "confirm_order": False,
            "end_call": False,
        }


voice_agent = VoiceAgentAdapter()
