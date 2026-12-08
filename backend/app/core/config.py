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
    # tiny, base, small, medium, large. `small` balances speed and accuracy.
    whisper_model: str = "small"

    # ── Automatic background notes pipeline (Phase 3) ──────────────────
    # auto -> Gemini (if GEMINI_API_KEY is valid) -> Ollama -> deterministic.
    notes_llm_provider: str = "auto"
    notes_job_timeout_seconds: int = 900
    notes_job_deadline_seconds: int = 90
    notes_worker_poll_seconds: float = 2.0
    notes_job_heartbeat_seconds: int = 15
    notes_queued_stale_seconds: int = 120
    notes_gemini_max_retries: int = 2
    notes_stuck_minutes: int = 30
    notes_stale_live_minutes: int = 180
    notes_max_timeline_items: int = 800
    notes_max_transcript_chars: int = 40000
    notes_max_ocr_items: int = 120
    notes_max_chat_items: int = 300
    notes_map_chunk_chars: int = 6000
    notes_ocr_min_confidence: float = 0.35
    notes_whisper_no_speech_threshold: float = 0.6
    notes_whisper_chunk_seconds: int = 600

    # ── Local "Generate Notes" pipeline (no API keys) ──────────────────
    # Ollama runs the map-reduce summarization. Switch to a stronger model
    # (e.g. llama3.2:3b) for better quality without touching code.
    ollama_base_url: str = "http://localhost:11434"
    ollama_notes_model: str = "llama3.2:3b"
    ollama_timeout_seconds: int = 60
    ollama_connect_timeout_seconds: float = 5.0
    ollama_num_ctx: int = 4096
    ollama_num_predict: int = 512
    ollama_num_thread: int = 0
    ollama_keep_alive: str = "30m"

    # Whisper transcription backend: openai | faster (default faster if installed else openai)
    whisper_backend: str = "faster"
    whisper_compute_type: str = "int8"
    whisper_beam_size: int = 1
    whisper_vad_filter: bool = True
    whisper_condition_on_previous_text: bool = False

    # OCR engine for screen-share / whiteboard snapshots:
    #   auto        -> try easyocr, then pytesseract (whichever is installed)
    #   easyocr     -> force easyocr (pure pip, no system binary)
    #   pytesseract -> force pytesseract (needs the Tesseract binary on PATH)
    ocr_engine: str = "auto"
    ocr_languages: str = "en"
    notes_max_ocr_frames: int = 12
    notes_ocr_max_px: int = 1280
    notes_quick_first: bool = True
    gemini_concurrency: int = 3

    # Per-stage pipeline timeouts (seconds)
    notes_extract_timeout_seconds: int = 120
    notes_transcribe_timeout_seconds: int = 180
    notes_ocr_timeout_seconds: int = 120
    notes_llm_timeout_seconds: int = 60
    notes_pdf_timeout_seconds: int = 60

    # 90-second Hard Deadline and Stage Budgets
    notes_budget_finalize: int = 5
    notes_budget_transcribe: int = 25
    notes_budget_ocr: int = 20
    notes_budget_llm: int = 25
    notes_budget_render: int = 5
    notes_ollama_min_seconds: int = 60
    notes_stale_days: int = 7
    notes_upgrade_in_background: bool = False

    # Visual Slide & Whiteboard Notes Pipeline (Audio-Free, Gemini-Only)
    notes_use_audio: bool = False
    notes_use_local_llm: bool = False
    notes_ocr_fallback: bool = True
    notes_extract_provider: str = "auto"  # auto | gemini | ocr
    notes_frames_per_call: int = 6
    notes_gemini_concurrency: int = 3
    notes_max_frames: int = 40
    notes_include_chat: bool = True
    notes_pdf_min_pages: int = 3
    notes_pdf_max_pages: int = 8
    notes_pdf_max_images: int = 0
    notes_pdf_engine: str = "reportlab"  # reportlab | fpdf
    notes_relevance_threshold: float = 0.25

    # OAuth (Google / Facebook) — fill in from the developer consoles.
    # Leave empty to keep the social-login buttons disabled (graceful error).
    google_client_id: str = ""
    google_client_secret: str = ""
    facebook_client_id: str = ""
    facebook_client_secret: str = ""

    # Frontend origin — OAuth callbacks redirect the browser here with the JWT.
    frontend_url: str = (
        "https://localhost:5173"
        if (BACKEND_DIR.parent / "frontend" / "certs" / "cert.pem").exists()
        else "http://localhost:5173"
    )
    # Deployed backend origin (e.g. https://skillsphere-app-gcuh.onrender.com)
    # for OAuth provider callback URIs; falls back to request host or localhost.
    backend_url: str = ""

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

    # Optional HTTPS email APIs (recommended on hosts like Render Free that block SMTP ports 465/587)
    brevo_api_key: str = ""
    resend_api_key: str = ""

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

    # Grace period before a classroom whose teacher dropped is auto-ended.
    teacher_disconnect_grace_seconds: int = 60

    # Live classroom capture pipeline (Phase 2).
    snapshot_interval_seconds: int = 10
    snapshot_skip_unchanged: bool = True
    max_snapshots_per_session: int = 600
    max_snapshot_file_bytes: int = 5 * 1024 * 1024
    recording_chunk_max_bytes: int = 20 * 1024 * 1024
    recording_max_bytes: int = 1024 * 1024 * 1024
    recording_retention_days: int = 0
    ffmpeg_timeout_seconds: int = 120
    ffprobe_timeout_seconds: int = 20

    port: int = 8000

    class Config:
        env_file = str(BACKEND_DIR / ".env")


settings = Settings()
