"""
OAuth sign-in for Google and Facebook.

Flow (server-side redirect):
  1. GET /api/auth/google/login   redirects browser to Google's consent screen
  2. GET /api/auth/google/callback exchanges the code, finds-or-creates the User,
      issues a JWT, then redirects the browser to {frontend_url}/oauth/callback?token=...
      (or ?error=... on failure). The frontend stores the JWT and routes to
      Dashboard / Complete Profile / Verify Email.

State for CSRF is kept in the signed session cookie (SessionMiddleware), which is
valid because the browser never leaves the backend origin during the OAuth round trip.
"""

import logging
import secrets
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Request
from starlette.responses import RedirectResponse

from authlib.integrations.starlette_client import OAuth, OAuthError

from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.user import User

logger = logging.getLogger("skillsphere.oauth")
router = APIRouter()

# Initialize OAuth with Authlib
oauth = OAuth()

# Configure Google OAuth
oauth.register(
    name="google",
    client_id=settings.google_client_id,
    client_secret=settings.google_client_secret,
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)

# Configure Facebook OAuth
oauth.register(
    name="facebook",
    client_id=settings.facebook_client_id,
    client_secret=settings.facebook_client_secret,
    access_token_url="https://graph.facebook.com/v19.0/oauth/access_token",
    authorize_url="https://www.facebook.com/v19.0/dialog/oauth",
    client_kwargs={"scope": "email public_profile"},
)
def _is_configured(provider: str) -> bool:
    client_id = (
        settings.google_client_id if provider == "google" else settings.facebook_client_id
    )
    client_secret = (
        settings.google_client_secret
        if provider == "google"
        else settings.facebook_client_secret
    )
    return bool(client_id and client_secret)
def _frontend(path: str, **params) -> str:
    url = f"{settings.frontend_url.rstrip('/')}/{path.lstrip('/')}"
    if params:
        query = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in params.items())
        url = f"{url}?{query}"
    return url
def _redirect_error(message: str) -> RedirectResponse:
    logger.warning("[OAUTH] %s", message)
    return RedirectResponse(url=_frontend("oauth/callback", error=message))
async def _find_or_create_user(
    provider: str,
    email: str,
    first_name: str,
    last_name: str,
    full_name: str = "",
    photo: str = "",
) -> tuple[User, bool]:
    user = await User.find_one(User.email == email)

    if user is None:
        name_parts = (full_name or "").split()
        fname = first_name or (name_parts[0] if name_parts else "")
        lname = last_name or (" ".join(name_parts[1:]) if len(name_parts) > 1 else "")

        user = User(
            first_name=fname or "New",
            last_name=lname or "Member",
            email=email,
            phone_number="",
            password_hash=hash_password(secrets.token_urlsafe(32)),
            email_verified=True,
            email_verification_token=None,
            profile_complete=False,
            profile_photo=photo or None,
            bio="",
            location="",
            experience_level="Beginner",
            availability=[],
            auth_providers=[provider],
        )
        await user.insert()
        logger.info("[OAUTH] Created new user %s via %s", email, provider)
        return user, True

    user.email_verified = True
    user.email_verification_token = None
    if provider not in user.auth_providers:
        user.auth_providers.append(provider)
    if photo and not user.profile_photo:
        user.profile_photo = photo
    if not user.first_name:
        user.first_name = first_name or "New"
    if not user.last_name:
        user.last_name = last_name or "Member"
    user.updated_at = datetime.utcnow()
    await user.save()
    logger.info("[OAUTH] Existing user %s signed in via %s", email, provider)
    return user, False
async def _complete_oauth_login(
    provider: str, email: str, first_name: str, last_name: str, full_name: str, photo: str
) -> RedirectResponse:
    email = (email or "").strip().lower()
    if not email:
        return _redirect_error(f"{provider.title()} did not return an email address")

    user, _ = await _find_or_create_user(
        provider=provider,
        email=email,
        first_name=first_name or "",
        last_name=last_name or "",
        full_name=full_name or "",
        photo=photo or "",
    )
    token = create_access_token(str(user.id))
    return RedirectResponse(url=_frontend("oauth/callback", token=token))
@router.get("/api/auth/google/login")
async def google_login(request: Request):
    if not _is_configured("google"):
        return _redirect_error(
            "Google sign-in is not configured yet. Add GOOGLE_CLIENT_ID and "
            "GOOGLE_CLIENT_SECRET to backend/.env."
        )
    redirect_uri = str(request.url_for("google_callback"))
    return await oauth.google.authorize_redirect(request, redirect_uri)
@router.get("/api/auth/google/callback", name="google_callback")
async def google_callback(request: Request):
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError as exc:
        return _redirect_error(f"Google sign-in failed: {exc.error or exc.description}")

    userinfo = token.get("userinfo") or {}
    return await _complete_oauth_login(
        provider="google",
        email=userinfo.get("email") or "",
        first_name=userinfo.get("given_name") or "",
        last_name=userinfo.get("family_name") or "",
        full_name=userinfo.get("name") or "",
        photo=userinfo.get("picture") or "",
    )
@router.get("/api/auth/facebook/login")
async def facebook_login(request: Request):
    if not _is_configured("facebook"):
        return _redirect_error(
            "Facebook sign-in is not configured yet. Add FACEBOOK_CLIENT_ID and "
            "FACEBOOK_CLIENT_SECRET to backend/.env."
        )
    redirect_uri = str(request.url_for("facebook_callback"))
    return await oauth.facebook.authorize_redirect(request, redirect_uri)
@router.get("/api/auth/facebook/callback", name="facebook_callback")
async def facebook_callback(request: Request):
    try:
        token = await oauth.facebook.authorize_access_token(request)
    except OAuthError as exc:
        return _redirect_error(f"Facebook sign-in failed: {exc.error or exc.description}")

    access_token = token.get("access_token")
    if not access_token:
        return _redirect_error("Facebook did not return an access token")

    try:
        resp = await oauth.facebook.get(
            "https://graph.facebook.com/me",
            params={"fields": "id,name,email,picture", "access_token": access_token},
        )
        me = resp.json()
    except Exception as exc:  # noqa: BLE001
        return _redirect_error(f"Could not fetch Facebook profile: {exc}")

    email = me.get("email") or ""
    if not email:
        return _redirect_error(
            "Your Facebook account has no public email address. Make sure your "
            "Facebook email is set to public, then try again."
        )

    name_parts = (me.get("name") or "").split()
    first_name = name_parts[0] if name_parts else ""
    last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""
    photo = (me.get("picture") or {}).get("data", {}).get("url") or ""

    return await _complete_oauth_login(
        provider="facebook",
        email=email,
        first_name=first_name,
        last_name=last_name,
        full_name=me.get("name") or "",
        photo=photo,
    )
