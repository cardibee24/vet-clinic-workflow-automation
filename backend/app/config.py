from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
DEFAULT_JWT_SECRET_KEY = "change-me-in-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8")

    PROJECT_NAME: str = "Vet Clinic Workflow Automation"
    ENVIRONMENT: str = "development"
    DATABASE_URL: str = "postgresql+psycopg://vetclinic:vetclinic@localhost:5432/vetclinic"
    BACKEND_CORS_ORIGINS: list[str] = ["http://localhost:5173"]

    JWT_SECRET_KEY: str = DEFAULT_JWT_SECRET_KEY
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 8

    # IANA zone the clinic operates in. "Today" and the daily ticket reset follow this,
    # not UTC. Timestamps are still stored as naive UTC (see app.core.clock).
    CLINIC_TIMEZONE: str = "UTC"

    # Per-IP limits on unauthenticated endpoints (requests per window).
    RATE_LIMIT_ENABLED: bool = True
    LOGIN_RATE_LIMIT: int = 10
    LOGIN_RATE_WINDOW_SECONDS: int = 300
    PUBLIC_RATE_LIMIT: int = 20
    PUBLIC_RATE_WINDOW_SECONDS: int = 60

    # Reminders. "log" only writes the message to the log (safe default, nothing is
    # sent); "live" sends through Twilio (SMS/WhatsApp) and SMTP (email).
    MESSAGING_PROVIDER: str = "log"
    # Public https URL of this API, used for provider delivery-status webhooks and
    # to verify their signatures.
    PUBLIC_BASE_URL: str | None = None
    # Prefixed to local phone numbers (e.g. "60" turns 012-345 6789 into +60123456789).
    DEFAULT_COUNTRY_CALLING_CODE: str | None = None
    TWILIO_ACCOUNT_SID: str | None = None
    TWILIO_AUTH_TOKEN: str | None = None
    TWILIO_SMS_FROM: str | None = None
    TWILIO_WHATSAPP_FROM: str | None = None
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM: str | None = None

    GOOGLE_API_KEY: str | None = None
    GROQ_API_KEY: str | None = None


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.ENVIRONMENT == "production" and settings.JWT_SECRET_KEY == DEFAULT_JWT_SECRET_KEY:
        raise RuntimeError(
            "JWT_SECRET_KEY is still the default placeholder. "
            "Set a real secret via the JWT_SECRET_KEY environment variable before running in production."
        )
    if settings.ENVIRONMENT == "production" and len(settings.JWT_SECRET_KEY.encode("utf-8")) < 32:
        raise RuntimeError(
            "JWT_SECRET_KEY must be at least 32 bytes in production. "
            'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    if settings.ENVIRONMENT == "production":
        bad =[o for o in settings.BACKEND_CORS_ORIGINS if o == "*" or not o.startswith("https://")]
        if bad:
            raise RuntimeError(
                f"BACKEND_CORS_ORIGINS must be explicit https:// origins in production (got {bad})."
            )
    try:
        ZoneInfo(settings.CLINIC_TIMEZONE)
    except ZoneInfoNotFoundError as exc:
        raise RuntimeError(f"CLINIC_TIMEZONE '{settings.CLINIC_TIMEZONE}' is not a valid IANA zone") from exc
    return settings
