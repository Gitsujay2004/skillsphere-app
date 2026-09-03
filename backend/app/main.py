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
from app.core.email import mask_email, smtp_configured
from app.core.gemini import log_available_models
from app.routes import auth, skills, match, users, chat, sessions, resume, quiz, live_sessions, notifications, activity, oauth_router, search

logger = logging.getLogger("skillsphere")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()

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
        log_available_models()

    if smtp_configured():
        logger.info(
            "[EMAIL] SMTP configured: %s, user: %s",
            settings.smtp_host,
            mask_email(settings.smtp_username),
        )
    else:
        logger.warning(
            "[EMAIL] SMTP not configured — OTP emails will be logged to console only. "
            "Set real SMTP_* values in backend/.env (SMTP_PASSWORD must be the actual "
            "app password, not the 'replace_with...' placeholder)."
        )

    yield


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
