import os
import sys

from dotenv import dotenv_values

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
sys.path.insert(0, BACKEND_ROOT)


def show(label, value):
    if value is None or value == "":
        print(f"  {label}: <EMPTY/UNSET>")
        return
    if isinstance(value, str):
        spaces = " " in value or "\t" in value
        quotes = "\"" in value or "'" in value
        print(
            f"  {label}: {value!r}\n"
            f"            len={len(value)}  spaces={spaces}  quotes={quotes}"
        )
    else:
        print(f"  {label}: {value!r}")


def main():
    cwd = os.getcwd()
    print(f"CWD: {cwd}")
    print(f"backend/.env exists: {os.path.exists(os.path.join(BACKEND_ROOT, '.env'))}")

    from app.core.config import BACKEND_DIR, settings

    env_path = os.path.join(str(BACKEND_DIR), ".env")
    print(f"config.py BACKEND_DIR: {BACKEND_DIR}")
    print(f"settings env_file path exists: {os.path.exists(env_path)}")
    print(f"python-dotenv parsed keys: {list(dotenv_values(env_path).keys())}")

    print("\nLoaded via pydantic settings:")
    show("SMTP_HOST", settings.smtp_host)
    show("SMTP_PORT", settings.smtp_port)
    show("SMTP_USERNAME", settings.smtp_username)
    show("SMTP_FROM_EMAIL", settings.smtp_from_email)
    pw = settings.smtp_password
    print(f"  SMTP_PASSWORD: len={len(pw)}  first4={pw[:4]!r}  last4={pw[-4:]!r}")

    print("\nRaw env var (os.getenv) available overrides:")
    show("SMTP_HOST (os)", os.getenv("SMTP_HOST"))
    show("SMTP_PASSWORD (os, len)", os.getenv("SMTP_PASSWORD"))


if __name__ == "__main__":
    main()