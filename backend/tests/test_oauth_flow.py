import pytest
from starlette.requests import Request
from beanie import init_beanie
from motor.motor_asyncio import AsyncIOMotorClient

from app.models.user import User
from app.routes.oauth import _get_frontend_base, _frontend, _find_or_create_user
from app.routes.auth import login, LoginRequest
from app.core.config import settings
from app.core.security import hash_password

def test_get_frontend_base():
    # 1. Default should be settings.frontend_url
    assert _get_frontend_base(None) == settings.frontend_url

    # 2. From Referer header (HTTPS)
    scope = {
        "type": "http",
        "headers": [(b"referer", b"https://localhost:5173/login")],
        "session": {},
    }
    req = Request(scope)
    assert _get_frontend_base(req) == "https://localhost:5173"

    # 3. From Referer header (HTTP)
    scope_http = {
        "type": "http",
        "headers": [(b"referer", b"http://localhost:5173/login")],
        "session": {},
    }
    req_http = Request(scope_http)
    assert _get_frontend_base(req_http) == "http://localhost:5173"

    # 4. From Session
    scope_sess = {
        "type": "http",
        "headers": [],
        "session": {"frontend_origin": "https://localhost:5173"},
    }
    req_sess = Request(scope_sess)
    assert _get_frontend_base(req_sess) == "https://localhost:5173"

def test_frontend_url_formatting():
    scope = {
        "type": "http",
        "headers": [],
        "session": {"frontend_origin": "https://localhost:5173"},
    }
    req = Request(scope)
    url = _frontend(req, "oauth/callback", token="abc123xyz")
    assert url == "https://localhost:5173/oauth/callback?token=abc123xyz"

@pytest.mark.asyncio
async def test_find_or_create_user_account_linking():
    client = AsyncIOMotorClient("mongodb://localhost:27017")
    db = client["skillsphere_test"]
    await init_beanie(database=db, document_models=[User])

    test_email = "oauth_test_link@example.com"
    await User.find(User.email == test_email).delete()

    # 1. Create user with email/password first
    user = User(
        first_name="Initial",
        last_name="User",
        email=test_email,
        phone_number="1234567890",
        password_hash=hash_password("MySecretPass123!"),
        email_verified=False,
        auth_providers=["email"],
    )
    await user.insert()

    # 2. User signs in with Google using same email
    linked_user, is_new = await _find_or_create_user(
        provider="google",
        email=test_email.upper(),  # test case insensitivity
        first_name="GoogleFirst",
        last_name="GoogleLast",
        full_name="GoogleFirst GoogleLast",
        photo="https://example.com/photo.jpg",
    )

    assert is_new is False
    assert linked_user.id == user.id
    assert "email" in linked_user.auth_providers
    assert "google" in linked_user.auth_providers
    assert linked_user.email_verified is True
    assert linked_user.profile_photo == "https://example.com/photo.jpg"

    # 3. User can still log in with their email and password!
    login_res = await login(LoginRequest(email=test_email, password="MySecretPass123!"))
    assert "access_token" in login_res
    assert login_res["user"]["email"] == test_email

    # Clean up
    await User.find(User.email == test_email).delete()
