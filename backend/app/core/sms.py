"""SMS delivery via Twilio for phone-number OTP verification.

Mirrors app/core/email.py: real delivery once credentials are configured in
backend/.env, otherwise a console-log fallback so local testing never needs
paid SMS credits.

Uses httpx (already a dependency) against Twilio's REST API instead of the
`twilio` SDK, so no extra package is required.
"""

import logging

import httpx

from app.core.config import settings

logger = logging.getLogger("uvicorn.error")

TWILIO_API_BASE = "https://api.twilio.com/2010-04-01"


def mask_phone(phone: str) -> str:
    """Mask a phone number for logs/UI, e.g. '*******210'. Never log the full number."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if not digits:
        return "***"
    visible = digits[-2:]
    return f"{'*' * max(len(digits) - len(visible), 0)}{visible}"


def normalize_phone(phone: str) -> str:
    """Best-effort E.164 normalization.

    Numbers typed as a bare 10-digit Indian mobile are assumed to be +91;
    anything already prefixed with '+' is kept as-is.
    """
    raw = (phone or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    if raw.startswith("+"):
        return f"+{digits}"
    if len(digits) == 10:
        return f"+91{digits}"
    if not digits:
        return ""
    return f"+{digits}"


def sms_configured() -> bool:
    """True only when real Twilio credentials are present (and not placeholders)."""
    has_sender = bool(
        settings.twilio_phone_number or settings.twilio_messaging_service_sid
    )
    token = settings.twilio_auth_token or ""
    return bool(
        settings.twilio_account_sid
        and token
        and has_sender
        and not token.lower().startswith("replace")
        and "your_twilio" not in settings.twilio_account_sid.lower()
    )


async def send_sms(to_number: str, message: str) -> bool:
    """Send an SMS via Twilio. Returns True on success, False otherwise."""
    if not sms_configured():
        logger.warning(
            "[SMS] Twilio not configured - set TWILIO_ACCOUNT_SID/TWILIO_AUTH_TOKEN/"
            "TWILIO_PHONE_NUMBER in backend/.env to enable real SMS delivery "
            "(messages are being logged to console instead)."
        )
        return False

    to_e164 = normalize_phone(to_number)
    if not to_e164:
        logger.warning("[SMS] No destination number provided")
        return False

    data = {"To": to_e164, "Body": message}
    if settings.twilio_messaging_service_sid:
        data["MessagingServiceSid"] = settings.twilio_messaging_service_sid
    else:
        data["From"] = settings.twilio_phone_number

    url = (
        f"{TWILIO_API_BASE}/Accounts/{settings.twilio_account_sid}/Messages.json"
    )

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                url,
                data=data,
                auth=(settings.twilio_account_sid, settings.twilio_auth_token),
            )
        if response.status_code >= 400:
            logger.warning(
                "[SMS] Twilio send to %s failed: HTTP %s %s",
                mask_phone(to_number),
                response.status_code,
                response.text[:300],
            )
            return False
        logger.info("[SMS] Sent message to %s", mask_phone(to_number))
        return True
    except Exception as exc:
        logger.warning("[SMS] Twilio send to %s failed: %s", mask_phone(to_number), exc)
        return False


async def send_otp_sms(to_number: str, otp: str, expiry_minutes: int = 10) -> bool:
    """Deliver the verification OTP via SMS; always log it as a dev fallback."""
    message = (
        f"{otp} is your SkillSphere verification code. "
        f"It expires in {expiry_minutes} minutes. Never share this code."
    )
    sent = await send_sms(to_number, message)
    if not sent:
        logger.warning(
            "[SMS] DEV FALLBACK - OTP for %s: %s (valid for %d minutes)",
            mask_phone(to_number),
            otp,
            expiry_minutes,
        )
    return sent
