"""Standalone SMTP login test using the SAME settings loaded by the app.

Run from the backend directory:
    (venv) PS D:\\skillsphere-app\\skillsphere-app\\backend> python tests\\test_smtp.py

Uses only the stdlib ``smtplib`` (no FastAPI, no aiosmtplib) so you can verify
the credentials loaded from backend/.env independently of the web app. Exits
0 on success, 1 on any failure. Passwords/emails are only ever printed masked.
"""

import os
import smtplib
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import dotenv_values  # noqa: E402

from app.core.config import BACKEND_DIR as CONFIG_BACKEND_DIR, settings  # noqa: E402


def mask_email(email: str) -> str:
    if not email or "@" not in email:
        return "***"
    local, _, domain = email.partition("@")
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


def masked_preview(value: str) -> str:
    if not value:
        return "(empty)"
    if len(value) <= 4:
        return "(too short to preview)"
    return f"{value[:2]}***{value[-2:]}"


def pw_info(value: str) -> str:
    has_spaces = any(c in value for c in " \t\n")
    has_quotes = '"' in value or "'" in value
    return (
        f"len={len(value)} spaces={has_spaces} quotes={has_quotes} "
        f"masked={masked_preview(value)}"
    )


def main() -> int:
    print(f"CWD            : {os.getcwd()}")
    print(f"config BACKEND_DIR : {CONFIG_BACKEND_DIR}")
    env_path = CONFIG_BACKEND_DIR / ".env"
    print(f"backend/.env exists : {env_path.exists()}")

    raw = dotenv_values(env_path) if env_path.exists() else {}
    print(f".env keys      : {sorted(k for k in raw if k.startswith('SMTP'))}")

    host = settings.smtp_host or "(unset)"
    port = settings.smtp_port
    user = settings.smtp_username or "(unset)"
    pw = settings.smtp_password or ""
    pw_norm = "".join(pw.split())

    print()
    print("Loaded values (masked):")
    print(f"  SMTP_HOST       : {host}")
    print(f"  SMTP_PORT       : {port} ({'implicit TLS (465)' if port == 465 else 'STARTTLS (587)'})")
    print(f"  SMTP_USERNAME   : {mask_email(user) if user != '(unset)' else user}")
    print(f"     is full email: {'@' in user!r}")
    print(f"  SMTP_PASSWORD raw .env : {pw_info(raw.get('SMTP_PASSWORD') or '')}")
    print(f"  SMTP_PASSWORD loaded   : {pw_info(pw)}")
    print(f"  SMTP_PASSWORD normalized: {pw_info(pw_norm)}")
    env_override = os.environ.get("SMTP_PASSWORD")
    print(f"  SMTP_PASSWORD env override: {'YES' if env_override is not None else 'no'}")
    print(f"  SMTP_FROM_EMAIL : {mask_email(settings.smtp_from_email) if settings.smtp_from_email else '(unset)'}")

    if not host or not user or not pw_norm:
        print("\nERROR: SMTP_HOST / SMTP_USERNAME / SMTP_PASSWORD are missing or empty.")
        return 1

    print(f"\nAttempting STARTTLS login to {host}:{port} via plain smtplib ...")
    try:
        if port == 465:
            client = smtplib.SMTP_SSL(host, port, timeout=30)
        else:
            client = smtplib.SMTP(host, port, timeout=30)
            client.ehlo()
            client.starttls()
            client.ehlo()

        username = user
        client.login(username, pw_norm)
        client.noop()
        client.quit()
        print(f"OK  : LOGIN SUCCEEDED for {mask_email(username)} using the loaded password.")
        return 0

    except smtplib.SMTPAuthenticationError as exc:
        print(f"FAIL: SMTPAuthenticationError: {exc.smtp_code} {exc.smtp_error!r}")
        print(
            "      Gmail '535 5.7.8 Username and Password not accepted' means the "
            "credentials were rejected by Gmail itself. The loaded SMTP_PASSWORD is "
            f"{pw_info(pw_norm)} — it MUST be a CURRENT 16-character Gmail App "
            "Password for the exact account above (2-Step Verification ON, generated "
            "at https://myaccount.google.com/apppasswords). Regenerate it and retry."
        )
        return 1
    except Exception as exc:
        print(f"FAIL: connection/handshake error: {exc!r}")
        return 1


if __name__ == "__main__":
    sys.exit(main())