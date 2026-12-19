from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application configuration loaded from backend/.env."""

    HOTEL_NAME: str = "The Grand Horizon Hotel"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    BASE_URL: str = "http://localhost:8000"
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'hotel_orders.db').as_posix()}"
    TAX_RATE: float = 0.05
    CURRENCY_SYMBOL: str = "₹"

    # RapidRouter.ai Unified Gateway (Gemini Flash LLM + Sarvam STT & TTS)
    RAPIDROUTER_API_KEY: str = ""
    RAPIDROUTER_BASE_URL: str = "https://rapidrouter.ai/api/v1"
    RAPIDROUTER_LLM_MODEL: str = "google/gemini-2.5-flash"
    RAPIDROUTER_STT_MODEL: str = "sarvam/saarika-v2"
    RAPIDROUTER_TTS_MODEL: str = "sarvam/bulbul-v3"
    RAPIDROUTER_TTS_VOICE: str = "anushka"

    # Exotel
    EXOTEL_ACCOUNT_SID: str = ""
    EXOTEL_API_KEY: str = ""
    EXOTEL_API_TOKEN: str = ""
    EXOTEL_SUBDOMAIN: str = "api.exotel.com"
    EXOTEL_CALLER_ID: str = ""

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


settings = Settings()
