"""
OAuth sign-in for Google and Facebook.

Flow (server-side redirect):
  1. GET /api/oauth/google/login   redirects browser to Google's consent screen
  2. GET /api/oauth/google/callback exchanges the code, finds-or-creates the User,
      issues a JWT, then redirects the browser to {frontend_url}/oauth/callback?token=...
      (or ?error=... on failure). The frontend stores the JWT and routes to
      Dashboard / Complete Profile / Verify Email.

State for CSRF is kept in the signed session cookie (SessionMiddleware), which is
valid because the browser never leaves the backend origin during the OAuth round trip.
"""

import logging
import re
import secrets
from datetime import datetime
from typing import Optional
from urllib.parse import parse_qs, quote, urlparse

import httpx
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

# Configure Google OAuth — use the OpenID Connect discovery document so
# authlib can resolve jwks_uri (needed to verify the ID token signature
# during authorize_access_token).  The explicit endpoint URLs below act as
# static fallbacks that authlib uses *before* the discovery document is
# fetched (cached after the first request), avoiding repeated HTTP calls.
oauth.register(
    name="google",
    client_id=settings.google_client_id,
    client_secret=settings.google_client_secret,
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
    access_token_url="https://oauth2.googleapis.com/token",
    api_base_url="https://www.googleapis.com/oauth2/v3",
    userinfo_endpoint="https://www.googleapis.com/oauth2/v3/userinfo",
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
def _get_backend_callback_url(request: Request, provider: str) -> str:
    if settings.backend_url:
        return f"{settings.backend_url.rstrip('/')}/api/oauth/{provider}/callback"
    forwarded_host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    if forwarded_host and not forwarded_host.startswith(("localhost", "127.0.0.1")):
        proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
        return f"{proto}://{forwarded_host}/api/oauth/{provider}/callback"
    return f"http://localhost:{settings.port}/api/oauth/{provider}/callback"


def _get_frontend_base(request: Optional[Request] = None) -> str:
    if request:
        try:
            stored = request.session.get("frontend_origin")
            if stored:
                return stored
        except Exception:
            pass
        referer = request.headers.get("referer") or request.headers.get("origin")
        if referer:
            parsed = urlparse(referer)
            if parsed.scheme and parsed.netloc:
                return f"{parsed.scheme}://{parsed.netloc}"
    return settings.frontend_url


def _frontend(request: Optional[Request], path: str, **params) -> str:
    base = _get_frontend_base(request)
    url = f"{base.rstrip('/')}/{path.lstrip('/')}"
    if params:
        query = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in params.items())
        url = f"{url}?{query}"
    return url


def _redirect_error(request: Optional[Request], message: str) -> RedirectResponse:
    logger.warning("[OAUTH] %s", message)
    return RedirectResponse(url=_frontend(request, "oauth/callback", error=message))


async def _find_or_create_user(
    provider: str,
    email: str,
    first_name: str,
    last_name: str,
    full_name: str = "",
    photo: str = "",
) -> tuple[User, bool]:
    clean_email = (email or "").strip().lower()
    user = await User.find_one({"email": {"$regex": f"^{re.escape(clean_email)}$", "$options": "i"}})

    if user is None:
        name_parts = (full_name or "").split()
        fname = first_name or (name_parts[0] if name_parts else "")
        lname = last_name or (" ".join(name_parts[1:]) if len(name_parts) > 1 else "")

        user = User(
            first_name=fname or "New",
            last_name=lname or "Member",
            email=clean_email,
            phone_number="",
            password_hash=hash_password(secrets.token_urlsafe(32)),
            email_verified=True,
            profile_complete=False,
            profile_photo=photo or None,
            bio="",
            location="",
            experience_level="Beginner",
            availability=[],
            auth_providers=[provider],
        )
        await user.insert()
        logger.info("[OAUTH] Created new user %s via %s", clean_email, provider)
        return user, True

    user.email_verified = True
    if user.auth_providers is None:
        user.auth_providers = ["email"] if user.password_hash else []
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
    logger.info("[OAUTH] Existing user %s signed in via %s (providers: %s)", clean_email, provider, user.auth_providers)
    return user, False


async def _complete_oauth_login(
    request: Request,
    provider: str,
    email: str,
    first_name: str,
    last_name: str,
    full_name: str,
    photo: str,
) -> RedirectResponse:
    email = (email or "").strip().lower()
    if not email:
        return _redirect_error(request, f"{provider.title()} did not return an email address")

    user, _ = await _find_or_create_user(
        provider=provider,
        email=email,
        first_name=first_name or "",
        last_name=last_name or "",
        full_name=full_name or "",
        photo=photo or "",
    )
    token = create_access_token(str(user.id))
    return RedirectResponse(url=_frontend(request, "oauth/callback", token=token))
@router.get("/google/login")
async def google_login(request: Request):
    if not _is_configured("google"):
        return _redirect_error(
            request,
            "Google sign-in is not configured yet. Add GOOGLE_CLIENT_ID and "
            "GOOGLE_CLIENT_SECRET to backend/.env."
        )
    referer = request.headers.get("referer") or request.headers.get("origin")
    if referer:
        parsed = urlparse(referer)
        if parsed.scheme and parsed.netloc:
            request.session["frontend_origin"] = f"{parsed.scheme}://{parsed.netloc}"

    redirect_uri = _get_backend_callback_url(request, "google")
    logger.info("[OAUTH] Google login redirect_uri=%s", redirect_uri)
    try:
        return await oauth.google.authorize_redirect(
            request, redirect_uri, prompt="select_account"
        )
    except Exception as exc:
        logger.exception("[OAUTH] Google authorize_redirect failed")
        return _redirect_error(
            request,
            f"Could not reach Google for sign-in: {exc}"
        )
@router.get("/google/callback", name="google_callback")
async def google_callback(request: Request):
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError as exc:
        logger.warning("[OAUTH] Google OAuthError: %s - %s", exc.error, exc.description)
        return _redirect_error(request, f"Google sign-in failed: {exc.error or exc.description}")
    except Exception as exc:
        logger.exception("[OAUTH] Google token exchange failed")
        return _redirect_error(request, f"Google sign-in failed: {exc}")

    userinfo = token.get("userinfo") or {}
    return await _complete_oauth_login(
        request=request,
        provider="google",
        email=userinfo.get("email") or "",
        first_name=userinfo.get("given_name") or "",
        last_name=userinfo.get("family_name") or "",
        full_name=userinfo.get("name") or "",
        photo=userinfo.get("picture") or "",
    )
@router.get("/facebook/login")
async def facebook_login(request: Request):
    if not _is_configured("facebook"):
        return _redirect_error(
            request,
            "Facebook sign-in is not configured yet. Add FACEBOOK_CLIENT_ID and "
            "FACEBOOK_CLIENT_SECRET to backend/.env."
        )
    referer = request.headers.get("referer") or request.headers.get("origin")
    if referer:
        parsed = urlparse(referer)
        if parsed.scheme and parsed.netloc:
            request.session["frontend_origin"] = f"{parsed.scheme}://{parsed.netloc}"

    redirect_uri = _get_backend_callback_url(request, "facebook")
    try:
        return await oauth.facebook.authorize_redirect(
            request, redirect_uri, auth_type="reauthenticate"
        )
    except Exception as exc:
        logger.exception("[OAUTH] Facebook authorize_redirect failed")
        return _redirect_error(
            request,
            f"Could not reach Facebook for sign-in: {exc}"
        )
@router.get("/facebook/callback", name="facebook_callback")
async def facebook_callback(request: Request):
    code = request.query_params.get("code")
    if not code:
        error = request.query_params.get("error")
        if error:
            return _redirect_error(request, f"Facebook sign-in failed: {error}")
        return _redirect_error(request, "Facebook did not return an authorization code")

    redirect_uri = _get_backend_callback_url(request, "facebook")

    async with httpx.AsyncClient() as client:
        token_resp = await client.post(
            "https://graph.facebook.com/v19.0/oauth/access_token",
            data={
                "client_id": settings.facebook_client_id,
                "client_secret": settings.facebook_client_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            },
        )

    logger.info("[OAUTH] Facebook token exchange status=%d", token_resp.status_code)
    logger.info(
        "[OAUTH] Facebook token exchange content-type=%s",
        token_resp.headers.get("content-type"),
    )

    if token_resp.status_code != 200:
        return _redirect_error(
            request,
            f"Facebook token exchange failed: HTTP {token_resp.status_code}"
        )

    try:
        token = token_resp.json()
    except Exception:
        token = {k: v[0] for k, v in parse_qs(token_resp.text).items()}

    if "error" in token:
        fb_err = token["error"]
        msg = fb_err.get("message", fb_err) if isinstance(fb_err, dict) else fb_err
        return _redirect_error(request, f"Facebook sign-in failed: {msg}")

    access_token = token.get("access_token")
    if not access_token:
        return _redirect_error(request, "Facebook did not return an access token")

    async with httpx.AsyncClient() as client:
        me_resp = await client.get(
            "https://graph.facebook.com/me",
            params={
                "fields": "id,name,email,picture",
                "access_token": access_token,
            },
        )

    logger.info("[OAUTH] Facebook profile response status=%d", me_resp.status_code)

    if me_resp.status_code != 200:
        return _redirect_error(
            request,
            f"Could not fetch Facebook profile: HTTP {me_resp.status_code}"
        )

    me = me_resp.json()

    email = me.get("email") or ""
    if not email:
        return _redirect_error(
            request,
            "Your Facebook account has no public email address. Make sure your "
            "Facebook email is set to public, then try again."
        )

    name_parts = (me.get("name") or "").split()
    first_name = name_parts[0] if name_parts else ""
    last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""
    photo = (me.get("picture") or {}).get("data", {}).get("url") or ""

    return await _complete_oauth_login(
        request=request,
        provider="facebook",
        email=email,
        first_name=first_name,
        last_name=last_name,
        full_name=me.get("name") or "",
        photo=photo,
    )
