"""Regression tests for the Start Class -> Join flow.

A teacher can start a classroom from the UI outside the scheduled time window.
The stored status must then drive ``effective_status``; otherwise the session
still reports "upcoming"/"expired" and the student's Join button never appears.
"""

from datetime import datetime, timedelta
import uuid

import httpx
from bson import ObjectId

from app.main import app
from app.core.security import create_access_token, hash_password
from app.models.live_session import LiveSession
from app.models.notification import Notification
from app.models.user import TeachingSkill, User
from app.routes.live_sessions import _compute_effective_status
from tests.conftest import run


def _session(status: str, scheduled_time: datetime, attendance=None) -> LiveSession:
    return LiveSession(
        teacher_id=ObjectId(),
        student_id=ObjectId(),
        skill="Python",
        scheduled_time=scheduled_time,
        duration_minutes=60,
        status=status,
        attendance=attendance or [],
    )


def test_teacher_started_session_is_live_before_scheduled_time():
    future = datetime.utcnow() + timedelta(hours=3)
    assert _compute_effective_status(_session("live", future)) == "live"


def test_teacher_started_session_stays_live_past_scheduled_window():
    past = datetime.utcnow() - timedelta(hours=5)
    assert _compute_effective_status(_session("live", past)) == "live"


def test_scheduled_session_before_window_is_upcoming():
    future = datetime.utcnow() + timedelta(hours=1)
    assert _compute_effective_status(_session("scheduled", future)) == "upcoming"


def test_ended_statuses_are_never_overridden_by_time():
    future = datetime.utcnow() + timedelta(hours=1)
    for status in ("completed", "cancelled", "expired"):
        assert _compute_effective_status(_session(status, future)) == status


def _make_email(tag: str) -> str:
    return f"start_test_{tag}_{uuid.uuid4().hex[:8]}@skillsphere.test"


async def _create_user(first_name: str, teaching: list[str] | None = None) -> User:
    user = User(
        first_name=first_name,
        last_name="Tester",
        email=_make_email(first_name.lower()),
        password_hash=hash_password("Test@1234"),
        email_verified=True,
        profile_complete=True,
        skills_teaching=[TeachingSkill(skill_name=s) for s in (teaching or [])],
    )
    await user.insert()
    return user


async def _cleanup(user_ids: list[ObjectId], session_ids: list[ObjectId]):
    await LiveSession.get_motor_collection().delete_many({"_id": {"$in": session_ids}})
    await Notification.get_motor_collection().delete_many(
        {"user_id": {"$in": [str(uid) for uid in user_ids] + user_ids}}
    )
    await User.get_motor_collection().delete_many({"_id": {"$in": user_ids}})


def test_early_start_makes_session_joinable_for_student():
    """PUT /status with "live" must expose effective_status "live" on both lists."""

    async def _case():
        teacher = await _create_user("Teacher", teaching=["Python"])
        student = await _create_user("Student")
        session = LiveSession(
            teacher_id=teacher.id,
            student_id=student.id,
            skill="Python",
            scheduled_time=datetime.utcnow() + timedelta(hours=4),
            duration_minutes=60,
        )
        await session.insert()
        user_ids = [teacher.id, student.id]
        session_ids = [session.id]
        try:
            t_headers = {"Authorization": f"Bearer {create_access_token(str(teacher.id))}"}
            s_headers = {"Authorization": f"Bearer {create_access_token(str(student.id))}"}
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                start_res = await client.put(
                    f"/api/live-sessions/{session.id}/status",
                    headers=t_headers,
                    json={"status": "live"},
                )
                assert start_res.status_code == 200, start_res.text
                started = start_res.json()
                assert started["status"] == "live"
                assert started["effective_status"] == "live"
                assert started["class_started_at"] is not None

                for headers in (t_headers, s_headers):
                    list_res = await client.get("/api/live-sessions", headers=headers)
                    assert list_res.status_code == 200, list_res.text
                    entry = next(
                        ls for ls in list_res.json()["live_sessions"] if ls["id"] == str(session.id)
                    )
                    assert entry["effective_status"] == "live"

                    upcoming_res = await client.get("/api/live-sessions/upcoming", headers=headers)
                    assert upcoming_res.status_code == 200, upcoming_res.text
                    assert any(
                        ls["id"] == str(session.id) for ls in upcoming_res.json()["live_sessions"]
                    )
        finally:
            await _cleanup(user_ids, session_ids)

    run(_case())
