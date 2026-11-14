from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db_name: str = "skillsphere"

    jwt_secret: str = "replace_this_with_a_long_random_secret"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 10080  # 7 days

    gemini_api_key: str = ""
    gemini_model: str = ""

    # Local Whisper transcription model (openai-whisper). One of:
    # tiny, base, small, medium, large. `base` balances speed and accuracy.
    whisper_model: str = "base"

    # ── Local "Generate Notes" pipeline (no API keys) ──────────────────
    # Ollama runs the map-reduce summarization. Switch to a stronger model
    # (e.g. llama3.2:3b) for better quality without touching code.
    ollama_base_url: str = "http://localhost:11434"
    ollama_notes_model: str = "llama3.2:1b"
    ollama_timeout_seconds: int = 240

    # OCR engine for screen-share / whiteboard snapshots:
    #   auto        -> try easyocr, then pytesseract (whichever is installed)
    #   easyocr     -> force easyocr (pure pip, no system binary)
    #   pytesseract -> force pytesseract (needs the Tesseract binary on PATH)
    ocr_engine: str = "auto"
    ocr_languages: str = "en"

    # OAuth (Google / Facebook) — fill in from the developer consoles.
    # Leave empty to keep the social-login buttons disabled (graceful error).
    google_client_id: str = ""
    google_client_secret: str = ""
    facebook_client_id: str = ""
    facebook_client_secret: str = ""

    # Frontend origin — OAuth callbacks redirect the browser here with the JWT.
    frontend_url: str = "http://localhost:5173"

    # SMS delivery (Twilio) — phone OTP verification. Leave the SID/token
    # empty to fall back to console logging of the OTP (dev mode).
    # TWILIO_PHONE_NUMBER must be a Twilio-owned number in E.164 format
    # (e.g. +14155552671). Alternatively set TWILIO_MESSAGING_SERVICE_SID.
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    twilio_messaging_service_sid: str = ""

    # SMTP email delivery. Accepts either SMTP_USER or SMTP_USERNAME, and
    # SMTP_FROM or SMTP_FROM_EMAIL, in backend/.env. There is NO console
    # fallback: if these are missing, emails are simply not sent.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = Field(
        default="", validation_alias=AliasChoices("SMTP_USER", "SMTP_USERNAME")
    )
    smtp_password: str = ""
    smtp_from_email: str = Field(
        default="", validation_alias=AliasChoices("SMTP_FROM", "SMTP_FROM_EMAIL")
    )
    smtp_from_name: str = "SkillSphere"

    @field_validator("smtp_password")
    @classmethod
    def _normalize_smtp_password(cls, value: str) -> str:
        """Gmail App Passwords are displayed with spaces ('abcd efgh ijkl mnop')
        but the token itself has none. Strip ALL whitespace so the exact
        16-character token is what gets sent to Gmail."""
        if value:
            value = (
                value.strip()
                .replace(" ", "")
                .replace("\t", "")
                .replace("\r", "")
                .replace("\n", "")
            )
        return value

    port: int = 8000

    class Config:
        env_file = str(BACKEND_DIR / ".env")


settings = Settings()
