"""Unit tests for account-verification OTP delivery fallback (SMS -> Email -> Console)
and HTTPS email API transport (Brevo/Resend).
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core import email as email_mod
from app.core.config import settings
from app.routes import auth as auth_routes


@pytest.fixture(scope="session", autouse=True)
def database():
    """Override the shared DB fixture: these unit tests need no real MongoDB."""
    yield


@pytest.mark.asyncio
async def test_issue_otp_falls_back_to_email_when_sms_not_configured(monkeypatch):
    user = MagicMock()
    user.first_name = "Sujay"
    user.email = "sujay@example.com"
    user.phone_number = "9629798098"
    user.save = AsyncMock()

    monkeypatch.setattr(auth_routes, "sms_configured", lambda: False)
    monkeypatch.setattr(auth_routes, "email_configured", lambda: True)
    send_email_mock = AsyncMock(return_value=True)
    send_sms_mock = AsyncMock(return_value=False)
    monkeypatch.setattr(auth_routes, "send_otp_email", send_email_mock)
    monkeypatch.setattr(auth_routes, "send_otp_sms", send_sms_mock)

    channel = await auth_routes._issue_otp(user)

    assert channel == "email"
    assert len(user.phone_otp) == 6
    user.save.assert_awaited_once()
    send_email_mock.assert_awaited_once_with(
        "Sujay", "sujay@example.com", user.phone_otp, auth_routes.OTP_EXPIRY_MINUTES
    )
    send_sms_mock.assert_not_called()


@pytest.mark.asyncio
async def test_issue_otp_prefers_sms_when_twilio_succeeds(monkeypatch):
    user = MagicMock()
    user.first_name = "Sujay"
    user.email = "sujay@example.com"
    user.phone_number = "9629798098"
    user.save = AsyncMock()

    monkeypatch.setattr(auth_routes, "sms_configured", lambda: True)
    monkeypatch.setattr(auth_routes, "email_configured", lambda: True)
    send_email_mock = AsyncMock(return_value=True)
    send_sms_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(auth_routes, "send_otp_email", send_email_mock)
    monkeypatch.setattr(auth_routes, "send_otp_sms", send_sms_mock)

    channel = await auth_routes._issue_otp(user)

    assert channel == "sms"
    send_sms_mock.assert_awaited_once()
    send_email_mock.assert_not_called()


@pytest.mark.asyncio
async def test_send_email_uses_brevo_https_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "brevo_api_key", "xkeysib-test-key")
    monkeypatch.setattr(settings, "resend_api_key", "")
    monkeypatch.setattr(settings, "smtp_from_email", "sender@example.com")
    monkeypatch.setattr(settings, "smtp_from_name", "SkillSphere")

    fake_resp = MagicMock()
    fake_resp.status_code = 201
    fake_client = MagicMock()
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=False)
    fake_client.post = AsyncMock(return_value=fake_resp)

    with patch.object(email_mod.httpx, "AsyncClient", return_value=fake_client):
        ok = await email_mod.send_otp_email("Sujay", "user@example.com", "123456", 10)

    assert ok is True
    fake_client.post.assert_awaited_once()
    call_args = fake_client.post.call_args
    assert call_args.args[0] == "https://api.brevo.com/v3/smtp/email"
    assert call_args.kwargs["json"]["to"] == [{"email": "user@example.com"}]
