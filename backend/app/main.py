import asyncio
import os
import traceback
import logging
from contextlib import asynccontextmanager

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.core.database import init_db
from app.core.config import settings
from app.core.email import (
    log_smtp_settings,
    mask_email,
    smtp_configured,
    smtp_password_looks_like_gmail_app_password,
)
from app.core.sms import sms_configured
from app.core.gemini import log_available_models
from app.routes import auth, skills, match, users, chat, sessions, resume, quiz, live_sessions, notifications, activity, oauth_router, search

logger = logging.getLogger("skillsphere")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()

    sweeper_task = None
    worker_task = None
    try:
        from app.services import local_notes

        recovery = await local_notes.startup_recovery()
        logger.info("[STARTUP] Notes pipeline recovery: %s", recovery)
        if getattr(settings, "notes_use_audio", False) or getattr(settings, "notes_use_local_llm", False):
            asyncio.create_task(asyncio.to_thread(local_notes.warmup_models))
        sweeper_task = asyncio.create_task(local_notes.start_notes_sweeper())
        worker_task = asyncio.create_task(local_notes.start_notes_worker())
    except Exception:
        logger.exception("[STARTUP] Notes pipeline recovery failed")

    _placeholder_keys = {"", "your_gemini_api_key_here", "CHANGE_ME", "REPLACE_ME"}
    if settings.gemini_api_key in _placeholder_keys:
        logger.warning(
            "[STARTUP] GEMINI_API_KEY is not set or is still the placeholder value. "
            "AI features (matching ranking, video quality scoring) will be disabled. "
            "Generate a real key at https://aistudio.google.com/apikey and set it in "
            f"backend/.env as GEMINI_API_KEY=<your_key>"
        )
    else:
        logger.info("[STARTUP] GEMINI_API_KEY loaded — AI features enabled")
        await asyncio.to_thread(log_available_models)

    log_smtp_settings()

    if smtp_configured():
        logger.info(
            "[EMAIL] SMTP configured: %s, user: %s",
            settings.smtp_host,
            mask_email(settings.smtp_username),
        )
        if (
            settings.smtp_host.lower() == "smtp.gmail.com"
            and not smtp_password_looks_like_gmail_app_password()
        ):
            logger.warning(
                "[EMAIL] SMTP_PASSWORD does NOT look like a 16-character Gmail "
                "App Password (no spaces, letters only). Gmail rejects anything "
                "else with 535 'Username and Password not accepted' — a regular "
                "Google password will NOT work. Regenerate a fresh App Password "
                "at https://myaccount.google.com/apppasswords (2-Step "
                "Verification must be ON) and update SMTP_PASSWORD in "
                "backend/.env."
            )
    else:
        logger.warning(
            "[EMAIL] SMTP not configured — OTP emails will NOT be sent. Set real "
            "SMTP_* values in backend/.env (SMTP_PASSWORD must be the actual "
            "16-character Gmail App Password, not the 'replace_with...' "
            "placeholder)."
        )

    if sms_configured():
        logger.info("[SMS] Twilio configured — phone verification OTPs will be sent via SMS")
    else:
        logger.warning(
            "[SMS] Twilio not configured - phone verification OTPs will be logged to "
            "console only. Set TWILIO_ACCOUNT_SID/TWILIO_AUTH_TOKEN/TWILIO_PHONE_NUMBER "
            "in backend/.env to enable real SMS delivery."
        )

    yield

    for background_task in (worker_task, sweeper_task):
        if background_task and not background_task.done():
            background_task.cancel()
            try:
                await background_task
            except Exception:
                pass


app = FastAPI(title="SkillSphere API", lifespan=lifespan)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    traceback.print_exc()
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Content-Range", "Accept-Ranges", "Content-Length"],
)

# Signed-cookie sessions — used only to keep OAuth CSRF `state` during the
# Google/Facebook redirect round-trip on this backend origin.
app.add_middleware(SessionMiddleware, secret_key=settings.jwt_secret, same_site="lax")


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "service": "skillsphere-backend-fastapi"}


app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(skills.router, prefix="/api/skills", tags=["skills"])
app.include_router(match.router, prefix="/api/match", tags=["match"])
app.include_router(users.router, prefix="/api/users", tags=["users"])
app.include_router(chat.router, prefix="/api/chat", tags=["chat"])
app.include_router(sessions.router, prefix="/api/sessions", tags=["sessions"])
app.include_router(resume.router, prefix="/api/resume", tags=["resume"])
app.include_router(quiz.router, prefix="/api/resume/quiz", tags=["quiz"])
app.include_router(live_sessions.router, prefix="/api/live-sessions", tags=["live-sessions"])
app.include_router(notifications.router, prefix="/api/notifications", tags=["notifications"])
app.include_router(activity.router, prefix="/api/activity", tags=["activity"])
app.include_router(search.router, prefix="/api/search", tags=["search"])
app.include_router(oauth_router, prefix="/api/oauth", tags=["oauth"])

uploads_dir = os.path.join(os.path.dirname(__file__), "..", "uploads")
app.mount("/api/uploads", StaticFiles(directory=uploads_dir), name="uploads")
