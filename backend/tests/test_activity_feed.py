import pytest
from datetime import datetime
from beanie import init_beanie
from motor.motor_asyncio import AsyncIOMotorClient

from app.models.user import User
from app.models.session import Session
from app.models.match_request import MatchRequest
from app.models.chat import Chat, Message
from app.models.live_session import LiveSession
from app.routes.activity import recent_activity

@pytest.mark.asyncio
async def test_recent_activity_chronological_and_accurate():
    client = AsyncIOMotorClient("mongodb://localhost:27017")
    await init_beanie(
        database=client["skillsphere"],
        document_models=[User, Session, MatchRequest, Chat, Message, LiveSession],
    )
    user = await User.find_one(User.email == "sujaykumar26773@gmail.com")
    if not user:
        pytest.skip("Test user not found in local db")

    res = await recent_activity(limit=20, user=user)
    assert "activity" in res
    items = res["activity"]
    assert len(items) > 0

    # Ensure items are ordered by created_at descending
    for i in range(len(items) - 1):
        t1 = items[i]["created_at"]
        t2 = items[i + 1]["created_at"]
        assert t1 >= t2, f"Activity not chronological: {t1} should be >= {t2}"

    # Ensure no live session has an invalid title like "Scheduled" when it was completed
    for item in items:
        if item["type"] == "live_session_completed":
            assert "Completed" in item["title"]
        if item["type"] == "request_sent":
            assert item["engagement_score"] is None
        if item["type"] == "message_sent":
            assert item["engagement_score"] is None
