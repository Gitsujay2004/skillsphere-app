import logging
import os
from email.message import EmailMessage
from typing import Optional

import aiosmtplib
import httpx

from app.core.config import BACKEND_DIR, settings

logger = logging.getLogger("uvicorn.error")


def mask_email(email: str) -> str:
    """Mask an email for logging, e.g. 'su***@gmail.com'. Never log secrets or lengths."""
    if not email or "@" not in email:
        return "***"
    local, _, domain = email.partition("@")
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


def smtp_configured() -> bool:
    """True only when real SMTP credentials are present (and not placeholders)."""
    return bool(
        settings.smtp_host
        and settings.smtp_username
        and settings.smtp_password
        and settings.smtp_from_email
        and "replace" not in settings.smtp_password.lower()
    )


def email_configured() -> bool:
    """True when an HTTPS email API (Brevo/Resend) or SMTP is configured."""
    return bool(settings.brevo_api_key or settings.resend_api_key or smtp_configured())


def smtp_password_normalized() -> str:
    """SMTP_PASSWORD with all whitespace removed (App Passwords are shown as
    'abcd efgh ijkl mnop'). Never returns secrets beyond this module's use."""
    return "".join((settings.smtp_password or "").split())


def _masked_preview(value: str) -> str:
    """A short masked preview, e.g. 'vj***mj'. Never reveals the full secret."""
    if not value:
        return "(empty)"
    if len(value) <= 4:
        return "(too short to preview)"
    return f"{value[:2]}***{value[-2:]}"


def _password_info(value: str) -> str:
    has_spaces = " " in value or "\t" in value or "\n" in value
    has_quotes = '"' in value or "'" in value
    return (
        f"len={len(value)} spaces={has_spaces} quotes={has_quotes} "
        f"masked={_masked_preview(value)}"
    )


def log_smtp_settings() -> None:
    """Log the exact SMTP values in use, fully masked. Shows what backend/.env
    actually contains vs what pydantic-settings loaded, so a wrong value, a
    missing .env, or a shell-environment override is immediately visible."""
    raw = {}
    try:
        from dotenv import dotenv_values

        raw = dotenv_values(BACKEND_DIR / ".env")
    except Exception:
        logger.warning(
            "[EMAIL] Could not read %s for diagnostics.", BACKEND_DIR / ".env"
        )

    raw_pw = raw.get("SMTP_PASSWORD") or ""
    loaded_pw = settings.smtp_password or ""
    user = settings.smtp_username or "(unset)"
    env_override = os.environ.get("SMTP_PASSWORD")

    logger.info(
        "[EMAIL] SMTP settings loaded — "
        "SMTP_HOST=%s SMTP_PORT=%d SMTP_USERNAME=%s (full_email=%s) | "
        "SMTP_PASSWORD raw .env: %s | SMTP_PASSWORD loaded by settings: %s | "
        "shell env SMTP_PASSWORD override present: %s | "
        "env_file=%s exists=%s",
        settings.smtp_host or "(unset)",
        settings.smtp_port,
        mask_email(user) if user != "(unset)" else user,
        "@" in user,
        _password_info(raw_pw),
        _password_info(loaded_pw),
        env_override is not None,
        BACKEND_DIR / ".env",
        os.path.exists(BACKEND_DIR / ".env"),
    )
    if env_override is not None and env_override != raw_pw:
        logger.warning(
            "[EMAIL] An SMTP_PASSWORD shell/environment variable overrides "
            "backend/.env (pydantic-settings gives env vars priority). value "
            "used: %s. Unset it if it is stale or wrong.",
            _password_info(env_override),
        )


def smtp_password_looks_like_gmail_app_password() -> bool:
    """A Gmail App Password is exactly 16 ASCII letters (no digits, no symbols,
    no spaces). Any other length or character set strongly suggests the regular
    account password was used, which Gmail rejects over SMTP with 535."""
    normalized = smtp_password_normalized()
    return len(normalized) == 16 and normalized.isalpha()


def _password_format_summary() -> str:
    normalized = smtp_password_normalized()
    return (
        f"length={len(normalized)} character(s) after removing spaces, "
        f"all-letters={normalized.isalpha()}"
    )


async def _send_via_https_api(to_email: str, subject: str, body_html: str) -> Optional[bool]:
    """Try sending via Brevo or Resend HTTPS API (Port 443). Returns None if neither is configured."""
    sender_email = settings.smtp_from_email or settings.smtp_username
    if settings.brevo_api_key:
        if not sender_email:
            logger.warning("[EMAIL] BREVO_API_KEY is set but SMTP_FROM_EMAIL is empty.")
            return False
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    "https://api.brevo.com/v3/smtp/email",
                    headers={
                        "api-key": settings.brevo_api_key,
                        "Content-Type": "application/json",
                    },
                    json={
                        "sender": {"name": settings.smtp_from_name, "email": sender_email},
                        "to": [{"email": to_email}],
                        "subject": subject,
                        "htmlContent": body_html,
                    },
                )
            if resp.status_code < 400:
                logger.info("[EMAIL] Sent '%s' via Brevo to %s", subject, mask_email(to_email))
                return True
            logger.error("[EMAIL] Brevo send to %s failed: HTTP %s %s", mask_email(to_email), resp.status_code, resp.text[:300])
            return False
        except Exception:
            logger.error("[EMAIL] Brevo send to %s FAILED", mask_email(to_email), exc_info=True)
            return False

    if settings.resend_api_key:
        from_header = (
            f"{settings.smtp_from_name} <{sender_email}>"
            if sender_email
            else f"{settings.smtp_from_name} <onboarding@resend.dev>"
        )
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {settings.resend_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "from": from_header,
                        "to": [to_email],
                        "subject": subject,
                        "html": body_html,
                    },
                )
            if resp.status_code < 400:
                logger.info("[EMAIL] Sent '%s' via Resend to %s", subject, mask_email(to_email))
                return True
            logger.error("[EMAIL] Resend send to %s failed: HTTP %s %s", mask_email(to_email), resp.status_code, resp.text[:300])
            return False
        except Exception:
            logger.error("[EMAIL] Resend send to %s FAILED", mask_email(to_email), exc_info=True)
            return False

    return None


async def send_email(to_email: str, subject: str, body_html: str) -> bool:
    """Send an HTML email via HTTPS API (if configured) or SMTP.

    Port/security pairing is derived from the configured port so 587 uses
    STARTTLS and 465 uses implicit TLS — the two are NOT interchangeable.
    There is NO console fallback: a missing config or a failed send means the
    recipient gets no email, and the error is logged with the handshake stage.
    """
    https_result = await _send_via_https_api(to_email, subject, body_html)
    if https_result is not None:
        return https_result

    if not smtp_configured():
        logger.warning(
            "[EMAIL] Email delivery is not configured — set BREVO_API_KEY / RESEND_API_KEY "
            "or SMTP_* in backend/.env, otherwise the email to %s is NOT sent.",
            mask_email(to_email),
        )
        return False

    message = EmailMessage()
    message["From"] = f"{settings.smtp_from_name} <{settings.smtp_from_email}>"
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content("Please view this email in an HTML-capable email client.")
    message.add_alternative(body_html, subtype="html")

    use_implicit_tls = settings.smtp_port == 465
    smtp_kwargs = {
        "hostname": settings.smtp_host,
        "port": settings.smtp_port,
        "username": settings.smtp_username,
        "password": smtp_password_normalized(),
        "start_tls": not use_implicit_tls,
        "use_tls": use_implicit_tls,
        "timeout": 30,
    }

    try:
        await aiosmtplib.send(message, **smtp_kwargs)
        logger.info("[EMAIL] Sent '%s' to %s", subject, mask_email(to_email))
        return True
    except aiosmtplib.SMTPAuthenticationError as auth_exc:
        logger.error(
            "[EMAIL] SMTP authentication FAILED for %s (host=%s port=%d tls=%s): %r. "
            "Gmail's '535 Username and Password not accepted' means the credentials "
            "were rejected. SMTP_PASSWORD in backend/.env MUST be a 16-character "
            "Gmail App Password, not the regular Gmail password. Regenerate one at "
            "https://myaccount.google.com/apppasswords (2-Step Verification must be "
            "ON) and update SMTP_PASSWORD. Current password format: %s.",
            mask_email(settings.smtp_username),
            settings.smtp_host,
            settings.smtp_port,
            "implicit" if use_implicit_tls else "starttls",
            auth_exc,
            _password_format_summary(),
        )
        return False
    except Exception:
        logger.error(
            "[EMAIL] SMTP send to %s FAILED (host=%s port=%d tls=%s). The email was "
            "NOT delivered — see traceback for the handshake failure point "
            "(connect, STARTTLS, auth, or send).",
            mask_email(to_email),
            settings.smtp_host,
            settings.smtp_port,
            "implicit" if use_implicit_tls else "starttls",
            exc_info=True,
        )
        return False


def otp_email_html(first_name: str, otp: str, expiry_minutes: int = 10) -> str:
    return f"""<!DOCTYPE html>
<html>
  <body style="margin:0;padding:0;background-color:#f5f5f4;font-family:Arial,Helvetica,sans-serif;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color:#f5f5f4;padding:32px 16px;">
      <tr>
        <td align="center">
          <table role="presentation" width="100%%" cellpadding="0" cellspacing="0" style="max-width:480px;width:100%;background-color:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e7e5e4;">
            <tr>
              <td style="background-color:#16a34a;padding:20px 32px;text-align:center;">
                <span style="color:#ffffff;font-size:20px;font-weight:bold;letter-spacing:1px;">SkillSphere</span>
              </td>
            </tr>
            <tr>
              <td style="padding:32px 40px 8px;text-align:center;">
                <h1 style="margin:0;font-size:22px;color:#1c1917;">Hi {first_name}, verify your email</h1>
                <p style="margin:12px 0 0;color:#57534e;font-size:14px;line-height:20px;">
                  Use the verification code below to finish setting up your SkillSphere account.
                </p>
              </td>
            </tr>
            <tr>
              <td align="center" style="padding:24px 40px;">
                <div style="display:inline-block;font-size:36px;line-height:44px;font-weight:bold;letter-spacing:10px;text-indent:10px;color:#111827;background-color:#f5f5f4;border-radius:12px;padding:16px 20px;">{otp}</div>
              </td>
            </tr>
            <tr>
              <td style="padding:0 40px 24px;text-align:center;">
                <p style="margin:0;color:#78716c;font-size:13px;">This code expires in {expiry_minutes} minutes.</p>
                <p style="margin:8px 0 0;color:#78716c;font-size:13px;">If you didn't create a SkillSphere account, you can safely ignore this email.</p>
              </td>
            </tr>
          </table>
          <p style="margin:16px 0 0;color:#a8a29e;font-size:12px;">SkillSphere — learn together, grow together</p>
        </td>
      </tr>
    </table>
  </body>
</html>"""


async def send_otp_email(first_name: str, email: str, otp: str, expiry_minutes: int = 10) -> bool:
    """Deliver the account-verification OTP by email. Real SMTP delivery only —
    no console fallback: if the send fails or SMTP is not configured, the OTP
    is never surfaced anywhere (so delivery failure stays loud and fixable)."""
    return await send_email(
        to_email=email,
        subject="Your SkillSphere verification code",
        body_html=otp_email_html(first_name, otp, expiry_minutes),
    )


def password_reset_otp_email_html(first_name: str, otp: str, expiry_minutes: int = 10) -> str:
    return f"""<!DOCTYPE html>
<html>
  <body style="margin:0;padding:0;background-color:#f5f5f4;font-family:Arial,Helvetica,sans-serif;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color:#f5f5f4;padding:32px 16px;">
      <tr>
        <td align="center">
          <table role="presentation" width="100%%" cellpadding="0" cellspacing="0" style="max-width:480px;width:100%;background-color:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e7e5e4;">
            <tr>
              <td style="background-color:#16a34a;padding:20px 32px;text-align:center;">
                <span style="color:#ffffff;font-size:20px;font-weight:bold;letter-spacing:1px;">SkillSphere</span>
              </td>
            </tr>
            <tr>
              <td style="padding:32px 40px 8px;text-align:center;">
                <h1 style="margin:0;font-size:22px;color:#1c1917;">Hi {first_name}, reset your password</h1>
                <p style="margin:12px 0 0;color:#57534e;font-size:14px;line-height:20px;">
                  Use the verification code below to reset your SkillSphere password.
                </p>
              </td>
            </tr>
            <tr>
              <td align="center" style="padding:24px 40px;">
                <div style="display:inline-block;font-size:36px;line-height:44px;font-weight:bold;letter-spacing:10px;text-indent:10px;color:#111827;background-color:#f5f5f4;border-radius:12px;padding:16px 20px;">{otp}</div>
              </td>
            </tr>
            <tr>
              <td style="padding:0 40px 24px;text-align:center;">
                <p style="margin:0;color:#78716c;font-size:13px;">This code expires in {expiry_minutes} minutes and can only be used once.</p>
                <p style="margin:8px 0 0;color:#78716c;font-size:13px;">If you didn't request a reset, you can safely ignore this email — your password won't change.</p>
              </td>
            </tr>
          </table>
          <p style="margin:16px 0 0;color:#a8a29e;font-size:12px;">SkillSphere — learn together, grow together</p>
        </td>
      </tr>
    </table>
  </body>
</html>"""


async def send_password_reset_otp_email(
    first_name: str, email: str, otp: str, expiry_minutes: int = 10
) -> bool:
    """Deliver the password-reset OTP by email. Real SMTP delivery only — no
    console fallback: if the send fails, the OTP is never surfaced anywhere so
    the delivery failure stays loud and fixable."""
    return await send_email(
        to_email=email,
        subject="Your SkillSphere password reset code",
        body_html=password_reset_otp_email_html(first_name, otp, expiry_minutes),
    )
