"""
End-to-end SMTP delivery test for OTP emails.

Sends a real password-reset OTP through the exact production code path
(app.core.email.send_password_reset_otp_email), so it reads SMTP_* from
backend/.env, builds the real HTML body, and reports whether delivery happens.

Usage:
    cd backend
    python scripts/test_smtp.py [recipient_email]

If no recipient is given, defaults to sujaykumar26773@gmail.com.

Exit code 0 = email handed to Gmail (check the inbox/spam).
Exit code 1 = send failed; the full traceback is printed.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings
from app.core.email import mask_email, send_password_reset_otp_email, smtp_configured


def _random_otp() -> str:
    import secrets

    return f"{secrets.randbelow(1000000):06d}"


async def main() -> int:
    recipient = sys.argv[1] if len(sys.argv) > 1 else "sujaykumar26773@gmail.com"

    print("=" * 60)
    print("SMTP delivery test")
    print("=" * 60)
    print(f"host        : {settings.smtp_host or '(unset)'}")
    print(f"port        : {settings.smtp_port}")
    print(f"username    : {mask_email(settings.smtp_username) if settings.smtp_username else '(unset)'}")
    tls_mode = "implicit TLS (465)" if settings.smtp_port == 465 else "STARTTLS (587+)"
    print(f"tls mode    : {tls_mode}")
    print(f"from        : {mask_email(settings.smtp_from_email) if settings.smtp_from_email else '(unset)'}")
    print(f"configured  : {smtp_configured()}")
    print(f"recipient   : {recipient}")
    print("=" * 60)

    if not smtp_configured():
        print("\nSMTP credentials are unset/placeholder in backend/.env.")
        print("Set real SMTP_* values before running this test.")
        return 1

    otp = _random_otp()
    sent = await send_password_reset_otp_email(
        first_name="SMTP Test",
        email=recipient,
        otp=otp,
        expiry_minutes=10,
    )

    print("-" * 60)
    if sent:
        print(f"[OK] Handed to SMTP at {settings.smtp_host}:{settings.smtp_port}.")
        print("     Check the recipient inbox/spam within a few seconds.")
        return 0
    print(f"[FAILED] OTP {otp} was NOT delivered to {recipient}.")
    print("         See the [EMAIL] SMTP send ... FAILED log above for the traceback.")
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))