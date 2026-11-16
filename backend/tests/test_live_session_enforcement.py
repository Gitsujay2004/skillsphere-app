"""Phase 1 enforcement: strict transitions, join gating, and teacher grace."""

from datetime import datetime, timedelta
import uuid

import httpx
from bson import ObjectId

from app.main import app
from app.core.security import create_access_token, hash_password
from app.models.live_session import LiveSession
from app.models.notification import Notification
from app.models.skill_progress import SkillProgress
from app.models.user import TeachingSkill, User
from app.routes.live_sessions import (
    _classroom_join_rejection,
    _end_session_after_teacher_disconnect,
    classroom_manager,
)
from tests.conftest import run


def _make_email(tag: str) -> str:
    return f"enforce_{tag}_{uuid.uuid4().hex[:8]}@skillsphere.test"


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


def _new_session(teacher: User, student: User, status: str = "scheduled") -> LiveSession:
    return LiveSession(
        teacher_id=teacher.id,
        student_id=student.id,
        skill="Python",
        scheduled_time=datetime.utcnow() + timedelta(hours=1),
        duration_minutes=60,
        status=status,
        room_id=str(uuid.uuid4()),
        attendance=[],
    )


async def _cleanup(user_ids: list[ObjectId], session_ids: list[ObjectId]):
    await SkillProgress.get_motor_collection().delete_many(
        {"user_id": {"$in": user_ids}}
    )
    await LiveSession.get_motor_collection().delete_many(
        {"_id": {"$in": session_ids}}
    )
    await Notification.get_motor_collection().delete_many(
        {"user_id": {"$in": [str(uid) for uid in user_ids] + user_ids}}
    )
    await User.get_motor_collection().delete_many({"_id": {"$in": user_ids}})


def test_classroom_gate_rejects_before_start_and_non_members():
    teacher_id = ObjectId()
    student_id = ObjectId()
    session = LiveSession(
        teacher_id=teacher_id,
        student_id=student_id,
        skill="Python",
        scheduled_time=datetime.utcnow() + timedelta(hours=1),
        duration_minutes=60,
        status="scheduled",
        attendance=[],
    )

    assert _classroom_join_rejection(session, str(student_id)) == (
        4409,
        "Class has not started",
    )
    assert _classroom_join_rejection(session, str(teacher_id)) == (
        4409,
        "Class has not started",
    )
    assert _classroom_join_rejection(session, str(ObjectId())) == (
        4003,
        "Not authorized",
    )

    session.status = "completed"
    assert _classroom_join_rejection(session, str(student_id)) == (
        4004,
        "This session has already ended",
    )

    session.status = "live"
    assert _classroom_join_rejection(session, str(student_id)) is None


def test_status_transition_matrix_is_enforced():
    async def _case():
        teacher = await _create_user("Teacher", teaching=["Python"])
        student = await _create_user("Student")
        outsider = await _create_user("Outsider")
        scheduled = _new_session(teacher, student, status="scheduled")
        completed = _new_session(teacher, student, status="completed")
        live = _new_session(teacher, student, status="live")
        for session in (scheduled, completed, live):
            await session.insert()

        user_ids = [teacher.id, student.id, outsider.id]
        session_ids = [scheduled.id, completed.id, live.id]
        headers = {"Authorization": f"Bearer {create_access_token(str(teacher.id))}"}
        outsider_headers = {"Authorization": f"Bearer {create_access_token(str(outsider.id))}"}

        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                async def put(session, status):
                    return await client.put(
                        f"/api/live-sessions/{session.id}/status",
                        headers=headers,
                        json={"status": status},
                    )

                res = await client.put(
                    f"/api/live-sessions/{scheduled.id}/status",
                    headers=outsider_headers,
                    json={"status": "live"},
                )
                assert res.status_code == 403, res.text

                res = await put(scheduled, "completed")
                assert res.status_code == 409, res.text
                assert res.json()["detail"] == "Class has not started yet"

                res = await put(completed, "live")
                assert res.status_code == 409, res.text
                assert "already ended" in res.json()["detail"]

                res = await put(live, "cancelled")
                assert res.status_code == 409, res.text
                assert "already live" in res.json()["detail"]

                res = await put(scheduled, "live")
                assert res.status_code == 200, res.text
                assert res.json()["status"] == "live"

                res = await put(scheduled, "live")
                assert res.status_code == 409, res.text
                assert res.json()["detail"] == "Class has already started"
        finally:
            await _cleanup(user_ids, session_ids)

    run(_case())


def test_teacher_disconnect_grace_ends_live_session():
    async def _case():
        teacher = await _create_user("Teacher", teaching=["Python"])
        student = await _create_user("Student")
        session = _new_session(teacher, student, status="live")
        await session.insert()

        user_ids = [teacher.id, student.id]
        session_ids = [session.id]
        room_id = session.room_id
        try:
            await _end_session_after_teacher_disconnect(
                str(session.id),
                room_id,
                teacher.id,
                grace_seconds=0,
            )
            refreshed = await LiveSession.get(session.id)
            assert refreshed.status == "completed"
            assert refreshed.ended_at is not None
            assert any(
                event.get("type") == "teacher_disconnect_timeout"
                for event in refreshed.events
            )
        finally:
            classroom_manager.rooms.pop(room_id, None)
            await _cleanup(user_ids, session_ids)

    run(_case())


def test_teacher_disconnect_grace_keeps_session_when_teacher_returns():
    async def _case():
        teacher = await _create_user("Teacher", teaching=["Python"])
        student = await _create_user("Student")
        session = _new_session(teacher, student, status="live")
        await session.insert()

        user_ids = [teacher.id, student.id]
        session_ids = [session.id]
        room_id = session.room_id
        try:
            classroom_manager.rooms[room_id] = {str(teacher.id): object()}
            await _end_session_after_teacher_disconnect(
                str(session.id),
                room_id,
                teacher.id,
                grace_seconds=0,
            )
            refreshed = await LiveSession.get(session.id)
            assert refreshed.status == "live"
        finally:
            classroom_manager.rooms.pop(room_id, None)
            await _cleanup(user_ids, session_ids)

    run(_case())
