"""Integration & validation tests for live session scheduling (POST /api/live-sessions)
and unified teacher-student connection resolution.

Covers all 10 scheduling scenarios cleanly without modifying or deleting existing
production/seed records.
"""

from datetime import datetime, timedelta
import uuid

import httpx
from bson import ObjectId

from app.main import app
from app.core.security import create_access_token, hash_password
from app.models.live_session import LiveSession
from app.models.match_request import MatchRequest
from app.models.notification import Notification
from app.models.session import Session
from app.models.user import TeachingSkill, User
from app.routes.skills import _skills_match
from tests.conftest import run


def _make_email(tag: str) -> str:
    return f"sched_test_{tag}_{uuid.uuid4().hex[:8]}@skillsphere.test"


async def _create_user(first_name: str, last_name: str, teaching: list[str] = None, learning: list[str] = None) -> User:
    user = User(
        first_name=first_name,
        last_name=last_name,
        email=_make_email(first_name.lower()),
        password_hash=hash_password("Test@1234"),
        email_verified=True,
        profile_complete=True,
        skills_teaching=[TeachingSkill(skill_name=s) for s in (teaching or [])],
        skills_learning=learning or [],
    )
    await user.insert()
    return user


async def _cleanup(user_ids: list[ObjectId]):
    str_ids = [str(uid) for uid in user_ids]
    all_ids = list(user_ids) + str_ids
    await LiveSession.get_motor_collection().delete_many({
        "$or": [{"teacher_id": {"$in": all_ids}}, {"student_id": {"$in": all_ids}}]
    })
    await Session.get_motor_collection().delete_many({
        "$or": [{"teacher_id": {"$in": all_ids}}, {"learner_id": {"$in": all_ids}}]
    })
    await MatchRequest.get_motor_collection().delete_many({
        "$or": [{"to_user_id": {"$in": all_ids}}, {"from_user_id": {"$in": all_ids}}]
    })
    await Notification.get_motor_collection().delete_many({
        "user_id": {"$in": all_ids}
    })
    await User.get_motor_collection().delete_many({"_id": {"$in": user_ids}})


def _future_iso(hours: int = 24) -> str:
    return (datetime.utcnow() + timedelta(hours=hours)).replace(microsecond=0).isoformat() + "Z"


def _past_iso(hours: int = 2) -> str:
    return (datetime.utcnow() - timedelta(hours=hours)).replace(microsecond=0).isoformat() + "Z"


def test_skills_match_variants():
    assert _skills_match("python", "Python")
    assert _skills_match("GenAI", "Gen AI")
    assert _skills_match("Node.js", "NodeJS")
    assert _skills_match("AI", "Gen AI")
    assert _skills_match("Go", "Go Programming")
    assert _skills_match("C++", "C++ Basics")
    assert _skills_match("Web Dev", "Web Development")
    assert not _skills_match("Java", "JavaScript")
    assert not _skills_match("C", "C++")
    assert not _skills_match("Python", "Java")


def test_schedule_connected_student_via_match_request_and_visibility():
    """Scenario 1 & 10: Connected student + correct skill succeeds and is visible to both teacher and student."""
    async def _case():
        teacher = await _create_user("Teacher", "One", teaching=["Python", "Java"])
        student = await _create_user("santhosh", "m", learning=["python"])
        created_ids = [teacher.id, student.id]
        try:
            # Store string-encoded IDs to verify ObjectId/string tolerance
            await MatchRequest.get_motor_collection().insert_one({
                "from_user_id": str(student.id),
                "to_user_id": str(teacher.id),
                "skill": "python",
                "status": "accepted",
                "created_at": datetime.utcnow(),
                "updated_at": datetime.utcnow(),
            })

            t_headers = {"Authorization": f"Bearer {create_access_token(str(teacher.id))}"}
            s_headers = {"Authorization": f"Bearer {create_access_token(str(student.id))}"}
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Requests endpoint returns string-stored request
                reqs_res = await client.get("/api/match/requests?status=all", headers=t_headers)
                assert reqs_res.status_code == 200
                assert any(
                    r["from_user_id"] == str(student.id) and r["status"] == "accepted"
                    for r in reqs_res.json()["requests"]
                )

                # Schedule live session
                res = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(student.id),
                        "skill": "Python",
                        "title": "Python Basics",
                        "description": "Functions and loops",
                        "scheduled_time": _future_iso(24),
                        "duration_minutes": 60,
                    },
                )
                assert res.status_code == 201, res.text
                body = res.json()
                assert body["skill"] == "Python"
                assert body["title"] == "Python Basics"
                assert body["description"] == "Functions and loops"
                assert body["student_id"] == str(student.id)
                assert body["teacher_id"] == str(teacher.id)

                # Visible in both teacher and student session lists
                for headers in (t_headers, s_headers):
                    list_res = await client.get("/api/live-sessions", headers=headers)
                    assert list_res.status_code == 200
                    assert any(ls["id"] == body["id"] for ls in list_res.json()["live_sessions"])

                    up_res = await client.get("/api/live-sessions/upcoming", headers=headers)
                    assert up_res.status_code == 200
                    assert any(ls["id"] == body["id"] for ls in up_res.json()["live_sessions"])
        finally:
            await _cleanup(created_ids)

    run(_case())


def test_schedule_connected_student_via_existing_past_live_session():
    """Scenario 1 (Hub parity): Student with past live session (no MatchRequest) can be scheduled."""
    async def _case():
        teacher = await _create_user("Teacher", "Hub", teaching=["Python"])
        student = await _create_user("Gobi", "V", learning=["python"])
        created_ids = [teacher.id, student.id]
        try:
            past_ls = LiveSession(
                teacher_id=teacher.id,
                student_id=student.id,
                skill="python",
                scheduled_time=datetime.utcnow() - timedelta(days=2),
                duration_minutes=60,
                status="completed",
            )
            await past_ls.insert()

            t_headers = {"Authorization": f"Bearer {create_access_token(str(teacher.id))}"}
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                res = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(student.id),
                        "skill": "Python",
                        "scheduled_time": _future_iso(48),
                        "duration_minutes": 60,
                    },
                )
                assert res.status_code == 201, res.text
        finally:
            await _cleanup(created_ids)

    run(_case())


def test_schedule_rejects_unrelated_skill_and_unconnected_student():
    """Scenarios 2 & 3: Connected student + unrelated skill and unconnected student are rejected."""
    async def _case():
        teacher = await _create_user("Teacher", "Two", teaching=["Python", "Java"])
        connected_student = await _create_user("Connected", "Student", learning=["Python"])
        stranger_student = await _create_user("Stranger", "Student", learning=["Python"])
        created_ids = [teacher.id, connected_student.id, stranger_student.id]
        try:
            await MatchRequest(
                from_user_id=connected_student.id,
                to_user_id=teacher.id,
                skill="Python",
                status="accepted",
            ).insert()

            t_headers = {"Authorization": f"Bearer {create_access_token(str(teacher.id))}"}
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Scenario 2: Connected student + unrelated skill ("Java")
                res_unrelated = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(connected_student.id),
                        "skill": "Java",
                        "scheduled_time": _future_iso(12),
                        "duration_minutes": 60,
                    },
                )
                assert res_unrelated.status_code == 400

                # Scenario 3: Unconnected student
                res_unconnected = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(stranger_student.id),
                        "skill": "Python",
                        "scheduled_time": _future_iso(12),
                        "duration_minutes": 60,
                    },
                )
                assert res_unconnected.status_code == 400
        finally:
            await _cleanup(created_ids)

    run(_case())


def test_schedule_invalid_student_and_skill_and_auth_and_past_and_conflict():
    """Scenarios 4, 5, 6, 7, 8, and 9."""
    async def _case():
        teacher = await _create_user("Teacher", "Auth", teaching=["Python"])
        student = await _create_user("Student", "Auth", learning=["Python"])
        learner_only = await _create_user("Learner", "Only", learning=["Python"])
        created_ids = [teacher.id, student.id, learner_only.id]
        try:
            await MatchRequest(
                from_user_id=student.id,
                to_user_id=teacher.id,
                skill="Python",
                status="accepted",
            ).insert()

            t_headers = {"Authorization": f"Bearer {create_access_token(str(teacher.id))}"}
            l_headers = {"Authorization": f"Bearer {create_access_token(str(learner_only.id))}"}
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Scenario 6: Unauthenticated user -> 401
                res_unauth = await client.post(
                    "/api/live-sessions",
                    json={
                        "student_id": str(student.id),
                        "skill": "Python",
                        "scheduled_time": _future_iso(12),
                    },
                )
                assert res_unauth.status_code == 401

                # Scenario 7: Unauthorized user (learner-only account) -> 403
                res_no_teach = await client.post(
                    "/api/live-sessions",
                    headers=l_headers,
                    json={
                        "student_id": str(teacher.id),
                        "skill": "Python",
                        "scheduled_time": _future_iso(12),
                    },
                )
                assert res_no_teach.status_code == 403

                # Scenario 7b: Student who also teaches something else trying to schedule against their teacher -> 403
                student_who_teaches = await _create_user("Student", "AlsoTeaches", teaching=["Python"])
                created_ids.append(student_who_teaches.id)
                await MatchRequest(
                    from_user_id=student_who_teaches.id,
                    to_user_id=teacher.id,
                    skill="Python",
                    status="accepted",
                ).insert()
                swt_headers = {"Authorization": f"Bearer {create_access_token(str(student_who_teaches.id))}"}
                res_role_rev = await client.post(
                    "/api/live-sessions",
                    headers=swt_headers,
                    json={
                        "student_id": str(teacher.id),
                        "skill": "Python",
                        "scheduled_time": _future_iso(12),
                    },
                )
                assert res_role_rev.status_code == 403

                linked = Session(
                    match_request_id=ObjectId(),
                    teacher_id=teacher.id,
                    learner_id=student_who_teaches.id,
                    skill="Python",
                )
                await linked.insert()
                res_session_403 = await client.post(
                    "/api/live-sessions",
                    headers=swt_headers,
                    json={
                        "student_id": str(teacher.id),
                        "skill": "Python",
                        "session_id": str(linked.id),
                        "scheduled_time": _future_iso(12),
                    },
                )
                assert res_session_403.status_code == 403

                # Scenario 4: Invalid student ID (malformed -> 400, missing -> 404)
                res_bad_id = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": "not-a-valid-id",
                        "skill": "Python",
                        "scheduled_time": _future_iso(12),
                    },
                )
                assert res_bad_id.status_code == 400

                res_missing_id = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(ObjectId()),
                        "skill": "Python",
                        "scheduled_time": _future_iso(12),
                    },
                )
                assert res_missing_id.status_code == 404

                # Scenario 5: Invalid skill (empty or untaught)
                res_empty_skill = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(student.id),
                        "skill": "   ",
                        "scheduled_time": _future_iso(12),
                    },
                )
                assert res_empty_skill.status_code == 400

                res_untaught_skill = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(student.id),
                        "skill": "Rust",
                        "scheduled_time": _future_iso(12),
                    },
                )
                assert res_untaught_skill.status_code == 400

                # Scenario 8: Past date/time -> 400
                res_past = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(student.id),
                        "skill": "Python",
                        "scheduled_time": _past_iso(2),
                    },
                )
                assert res_past.status_code == 400

                # Scenario 9: Duplicate / overlapping session -> 409
                slot = _future_iso(30)
                res_first = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(student.id),
                        "skill": "Python",
                        "scheduled_time": slot,
                        "duration_minutes": 60,
                    },
                )
                assert res_first.status_code == 201

                res_dup = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(student.id),
                        "skill": "Python",
                        "scheduled_time": slot,
                        "duration_minutes": 60,
                    },
                )
                assert res_dup.status_code == 409

                # Overlapping 30 mins into first session
                overlap_slot = (datetime.fromisoformat(slot.replace("Z", "+00:00")) + timedelta(minutes=30)).isoformat()
                res_overlap = await client.post(
                    "/api/live-sessions",
                    headers=t_headers,
                    json={
                        "student_id": str(student.id),
                        "skill": "Python",
                        "scheduled_time": overlap_slot,
                        "duration_minutes": 60,
                    },
                )
                assert res_overlap.status_code == 409
        finally:
            await _cleanup(created_ids)

    run(_case())
