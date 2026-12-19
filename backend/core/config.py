from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """VoiceOrder AI application settings loaded from backend/.env."""

    APP_NAME: str = "VoiceOrder AI"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    BASE_URL: str = "http://localhost:8000"
    FRONTEND_URL: str = "http://localhost:5173"
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'voiceorder.db').as_posix()}"
    TAX_RATE: float = 0.05
    CURRENCY_SYMBOL: str = "₹"

    # RapidRouter.ai Unified Gateway (Gemini Flash LLM + Sarvam STT & TTS)
    RAPIDROUTER_API_KEY: str = ""
    RAPIDROUTER_BASE_URL: str = "https://rapidrouter.ai/api/v1"
    RAPIDROUTER_LLM_MODEL: str = "google/gemini-2.5-flash"
    RAPIDROUTER_STT_MODEL: str = "sarvam/saarika-v2"
    RAPIDROUTER_TTS_MODEL: str = "sarvam/bulbul-v3"
    RAPIDROUTER_TTS_VOICE: str = "anushka"

    # Optional external custom voice agent adapter
    AGENT_ENDPOINT: str = ""
    AGENT_API_KEY: str = ""

    # Exotel Telephony
    EXOTEL_ACCOUNT_SID: str = ""
    EXOTEL_API_KEY: str = ""
    EXOTEL_API_TOKEN: str = ""
    EXOTEL_PHONE_NUMBER: str = ""
    EXOTEL_CALLER_ID: str = ""
    EXOTEL_APP_ID: str = ""
    EXOTEL_SUBDOMAIN: str = "api.exotel.com"

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_rapidrouter_configured(self) -> bool:
        return bool(
            self.RAPIDROUTER_API_KEY
            and "your_rapidrouter_api_key" not in self.RAPIDROUTER_API_KEY
        )

    @property
    def is_exotel_configured(self) -> bool:
        return bool(
            self.EXOTEL_ACCOUNT_SID
            and "your_exotel" not in self.EXOTEL_ACCOUNT_SID
            and self.EXOTEL_API_KEY
            and self.EXOTEL_API_TOKEN
        )

    @property
    def effective_exotel_number(self) -> str:
        return self.EXOTEL_PHONE_NUMBER or self.EXOTEL_CALLER_ID


settings = Settings()
