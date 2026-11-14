"""Regression tests for Dashboard learning counts and skill-progress sync."""

from datetime import datetime, timedelta
import uuid

import httpx
from bson import ObjectId

from app.main import app
from app.core.security import create_access_token, hash_password
from app.models.live_session import LiveSession
from app.models.skill_progress import SkillProgress
from app.models.user import User
from app.routes.live_sessions import _finalize_live_session
from tests.conftest import run


def _make_email(tag: str) -> str:
    return f"dashboard_{tag}_{uuid.uuid4().hex[:8]}@skillsphere.test"


async def _create_user(tag: str, learning: list[str] | None = None) -> User:
    user = User(
        first_name=tag,
        last_name="Tester",
        email=_make_email(tag),
        password_hash=hash_password("Test@1234"),
        email_verified=True,
        profile_complete=True,
        skills_learning=learning or [],
    )
    await user.insert()
    return user


async def _cleanup(user_ids: list[ObjectId], session_ids: list[ObjectId] | None = None):
    await SkillProgress.get_motor_collection().delete_many(
        {"user_id": {"$in": user_ids}}
    )
    if session_ids:
        await LiveSession.get_motor_collection().delete_many({"_id": {"$in": session_ids}})
    await User.get_motor_collection().delete_many({"_id": {"$in": user_ids}})


async def _get_stats(user: User) -> dict:
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/sessions/stats", headers=headers)
        assert response.status_code == 200, response.text
        return response.json()


def test_stats_learning_count_ignores_stale_progress_documents():
    async def _case():
        user = await _create_user("stale", ["Java", "Gen AI"])
        try:
            for skill_name, status in (
                ("Java", "in_progress"),
                ("Gen AI", "in_progress"),
                ("java programing", "in_progress"),
                ("Old Skill", "completed"),
                ("old skill", "completed"),
            ):
                await SkillProgress(
                    user_id=user.id,
                    skill_name=skill_name,
                    skill_key=skill_name.lower(),
                    status=status,
                    started_at=datetime.utcnow(),
                ).insert()

            stats = await _get_stats(user)
            assert stats["skills_in_progress_count"] == 2
            assert [s.lower() for s in stats["skills_in_progress"]] == ["gen ai", "java"]
            assert stats["skills_learned_count"] == 1
            assert [s.lower() for s in stats["skills_learned"]] == ["old skill"]
        finally:
            await _cleanup([user.id])

    run(_case())


def test_stats_learning_count_works_without_progress_documents():
    async def _case():
        user = await _create_user("legacy", ["Angular", "python"])
        try:
            stats = await _get_stats(user)
            assert stats["skills_in_progress_count"] == 2
            assert [s.lower() for s in stats["skills_in_progress"]] == ["angular", "python"]
        finally:
            await _cleanup([user.id])

    run(_case())


def test_finalize_reuses_learning_skill_spelling_for_alias():
    async def _case():
        student = await _create_user("student", ["Java"])
        teacher_id = ObjectId()
        session = LiveSession(
            teacher_id=teacher_id,
            student_id=student.id,
            skill="java programing",
            scheduled_time=datetime.utcnow() + timedelta(hours=1),
            duration_minutes=60,
            status="live",
            attendance=[],
        )
        await session.insert()
        try:
            await _finalize_live_session(session)

            progress = await SkillProgress.find(
                SkillProgress.user_id == student.id
            ).to_list()
            assert len(progress) == 1
            assert progress[0].skill_name == "Java"
            assert progress[0].sessions_completed_for_this_skill == 1
            assert progress[0].status == "in_progress"
        finally:
            await _cleanup([student.id], [session.id])

    run(_case())


def test_add_learning_skill_invalidates_recommendation_cache():
    async def _case():
        user = await _create_user("cache", ["Python"])
        user.cached_recommendations = {"learning_path": ["old"]}
        user.recommendations_updated_at = datetime.utcnow()
        await user.save()
        try:
            headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.post(
                    "/api/skills/learn",
                    headers=headers,
                    data={"skill_name": "Kubernetes"},
                )
                assert response.status_code == 201, response.text

            refreshed = await User.get(user.id)
            assert refreshed.cached_recommendations is None
            assert refreshed.recommendations_updated_at is None
            assert "Kubernetes" in refreshed.skills_learning
        finally:
            await _cleanup([user.id])

    run(_case())
