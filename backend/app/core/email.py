import logging
from email.message import EmailMessage

import aiosmtplib

from app.core.config import settings

logger = logging.getLogger("uvicorn.error")


def mask_email(email: str) -> str:
    """Mask an email for logging, e.g. 'su***@gmail.com'. Never log secrets or lengths."""
    if not email or "@" not in email:
        return "***"
    local, _, domain = email.partition("@")
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


def smtp_configured() -> bool:
    return bool(
        settings.smtp_host
        and settings.smtp_username
        and settings.smtp_password
        and settings.smtp_from_email
        and "replace_with" not in settings.smtp_password.lower()
    )


async def send_email(to_email: str, subject: str, body_html: str) -> bool:
    """Send an HTML email via SMTP. Returns True on success, False otherwise."""
    if not smtp_configured():
        logger.warning(
            "[EMAIL] SMTP not configured — set SMTP_HOST/SMTP_USERNAME/SMTP_PASSWORD/"
            "SMTP_FROM_EMAIL in backend/.env to enable real email delivery "
            "(emails are being logged to console instead)."
        )
        return False

    message = EmailMessage()
    message["From"] = f"{settings.smtp_from_name} <{settings.smtp_from_email}>"
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content("Please view this email in an HTML-capable email client.")
    message.add_alternative(body_html, subtype="html")

    try:
        await aiosmtplib.send(
            message,
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_username,
            password=settings.smtp_password,
            start_tls=True,
        )
        logger.info("[EMAIL] Sent '%s' to %s", subject, to_email)
        return True
    except Exception as exc:
        logger.warning("[EMAIL] SMTP send to %s failed: %s", to_email, exc)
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
    """Deliver the OTP by email; always log it to the console as a dev fallback."""
    sent = await send_email(
        to_email=email,
        subject="Your SkillSphere verification code",
        body_html=otp_email_html(first_name, otp, expiry_minutes),
    )
    if not sent:
        logger.warning(
            "[EMAIL] DEV FALLBACK — OTP for %s: %s (valid for %d minutes)",
            email,
            otp,
            expiry_minutes,
        )
    return sent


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
    """Deliver the password-reset OTP by email.

    Sends for real via SMTP once credentials are configured in .env;
    the console warning is only a fallback for when they are genuinely missing.
    """
    sent = await send_email(
        to_email=email,
        subject="Your SkillSphere password reset code",
        body_html=password_reset_otp_email_html(first_name, otp, expiry_minutes),
    )
    if not sent:
        logger.warning(
            "[EMAIL] DEV FALLBACK — password reset OTP for %s: %s (valid for %d minutes)",
            email,
            otp,
            expiry_minutes,
        )
    return sent
