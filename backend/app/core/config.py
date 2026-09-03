from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db_name: str = "skillsphere"

    jwt_secret: str = "replace_this_with_a_long_random_secret"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 10080  # 7 days

    gemini_api_key: str = ""

    # OAuth (Google / Facebook) — fill in from the developer consoles.
    # Leave empty to keep the social-login buttons disabled (graceful error).
    google_client_id: str = ""
    google_client_secret: str = ""
    facebook_client_id: str = ""
    facebook_client_secret: str = ""

    # Frontend origin — OAuth callbacks redirect the browser here with the JWT.
    frontend_url: str = "http://localhost:5173"

    # SMTP email delivery — leave user/password empty to fall back to
    # console logging of emails (dev mode). Accepts either SMTP_USER or
    # SMTP_USERNAME, and SMTP_FROM or SMTP_FROM_EMAIL, in backend/.env.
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

    port: int = 8000

    class Config:
        env_file = str(BACKEND_DIR / ".env")


settings = Settings()
