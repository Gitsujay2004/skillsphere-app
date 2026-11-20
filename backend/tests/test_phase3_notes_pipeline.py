"""Phase 3 automatic notes pipeline tests."""

import asyncio
from datetime import datetime, timedelta
import json
import uuid

import httpx

import pytest
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.live_session import LiveSession
from app.models.notification import Notification
from app.models.user import TeachingSkill, User
import app.routes.live_sessions as live_sessions_route
from app.services import local_notes
from tests.conftest import run


@pytest.fixture(autouse=True)
def _enable_audio_for_phase3_tests(monkeypatch):
    monkeypatch.setattr(settings, "notes_use_audio", True)


async def _user(first_name: str, teaching: list[str] | None = None) -> User:
    user = User(
        first_name=first_name,
        last_name="Notes",
        email=f"phase3_{first_name.lower()}_{uuid.uuid4().hex[:8]}@skillsphere.test",
        password_hash=hash_password("Test@1234"),
        email_verified=True,
        profile_complete=True,
        skills_teaching=[TeachingSkill(skill_name=s) for s in (teaching or [])],
    )
    await user.insert()
    return user


async def _session(teacher: User, learner: User, **kwargs) -> LiveSession:
    now = datetime.utcnow()
    values = dict(
        teacher_id=teacher.id,
        student_id=learner.id,
        skill="Python",
        scheduled_time=now - timedelta(minutes=20),
        class_started_at=now - timedelta(minutes=10),
        duration_minutes=60,
        status="completed",
        room_id=f"room_{uuid.uuid4().hex[:8]}",
    )
    values.update(kwargs)
    session = LiveSession(**values)
    await session.insert()
    return session


async def _cleanup(users: list[User], sessions: list[LiveSession]):
    await LiveSession.get_motor_collection().delete_many({"_id": {"$in": [s.id for s in sessions]}})
    await Notification.get_motor_collection().delete_many({"user_id": {"$in": [u.id for u in users]}})
    await User.get_motor_collection().delete_many({"_id": {"$in": [u.id for u in users]}})


def test_enqueue_notes_job_is_idempotent_including_legacy_docs():
    async def _case():
        teacher = await _user("QueueTeacher", ["Python"])
        learner = await _user("QueueLearner")
        session = await _session(teacher, learner)
        legacy = await _session(teacher, learner)
        await LiveSession.get_motor_collection().update_one(
            {"_id": legacy.id}, {"$unset": {"notes_status": ""}}
        )

        try:
            first, second = await asyncio.gather(
                local_notes.enqueue_notes_job(session.id, schedule=False),
                local_notes.enqueue_notes_job(session.id, schedule=False),
            )
            assert sorted([first[0], second[0]]) == [False, True]
            assert {first[1], second[1]} == {"queued"}

            queued, status = await asyncio.gather(
                local_notes.enqueue_notes_job(session.id, schedule=False),
                local_notes.enqueue_notes_job(session.id, schedule=False),
            )
            assert queued == (False, "queued") and status == (False, "queued")

            legacy_queued, legacy_status = await local_notes.enqueue_notes_job(
                legacy.id, schedule=False
            )
            assert legacy_queued is True and legacy_status == "queued"
            stored = await LiveSession.get_motor_collection().find_one({"_id": legacy.id})
            assert stored["notes_status"] == "queued"
        finally:
            await _cleanup([teacher, learner], [session, legacy])

    run(_case())


def test_end_session_enqueues_single_job_from_shared_helper(monkeypatch):
    async def _case():
        teacher = await _user("EndTeacher", ["Python"])
        learner = await _user("EndLearner")
        session = await _session(teacher, learner, status="live", ended_at=None)

        async def fake_finalize(ls):
            ls.status = "completed"
            ls.ended_at = datetime.utcnow()
            await ls.save()

        monkeypatch.setattr(live_sessions_route, "_finalize_live_session", fake_finalize)
        monkeypatch.setattr(local_notes, "schedule_notes_job", lambda _sid: None)

        try:
            await live_sessions_route.end_session(str(session.id), "teacher_ended")
            await live_sessions_route.end_session(str(session.id), "teacher_disconnect_timeout")

            stored = await LiveSession.get(session.id)
            assert stored.status == "completed"
            assert stored.notes_status == "queued"
            assert sum(1 for e in stored.events if e.get("type") == "class_ended") == 1
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


def test_notes_status_and_notes_endpoints(monkeypatch):
    async def _case():
        teacher = await _user("ApiTeacher", ["Python"])
        learner = await _user("ApiLearner")
        outsider = await _user("ApiOutsider")
        processing = await _session(teacher, learner, notes_status="queued")
        done = await _session(teacher, learner, notes_status="done")
        failed = await _session(
            teacher, learner, notes_status="failed", notes_error="Ollama unavailable"
        )
        notes_payload = {
            "summary": "We practised Python loops.",
            "key_concepts": ["for loops", "range"],
            "topics": [
                {
                    "title": "Loops",
                    "timestamp": "00:10",
                    "notes": ["Repeat work with a for loop."],
                    "code": ["for i in range(3): print(i)"],
                }
            ],
            "formulas_or_code": ["for i in range(3): print(i)"],
            "hints": [{"question": "What does range do?", "hint": "Count the values.", "difficulty": "easy"}],
            "common_mistakes": ["Forgetting the colon."],
            "revision_questions": [{"question": "Why do loops help?", "hint": "Think about repetition."}],
            "next_steps": ["Try a nested loop."],
        }
        await LiveSession.get_motor_collection().update_one(
            {"_id": done.id}, {"$set": {"notes_json": notes_payload, "ai_notes": json.dumps(notes_payload)}}
        )
        teacher_token = create_access_token(str(teacher.id))
        learner_token = create_access_token(str(learner.id))
        outsider_token = create_access_token(str(outsider.id))

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                headers = {"Authorization": f"Bearer {teacher_token}"}
                learner_headers = {"Authorization": f"Bearer {learner_token}"}
                outsider_headers = {"Authorization": f"Bearer {outsider_token}"}

                status_resp = await client.get(
                    f"/api/live-sessions/{processing.id}/notes/status", headers=headers
                )
                assert status_resp.status_code == 200
                assert status_resp.json()["status"] == "queued"

                pending = await client.get(
                    f"/api/live-sessions/{processing.id}/notes", headers=headers
                )
                assert pending.status_code == 409
                assert "still being generated" in pending.json()["detail"]

                failed_resp = await client.get(
                    f"/api/live-sessions/{failed.id}/notes", headers=learner_headers
                )
                assert failed_resp.status_code == 500
                assert "Ollama unavailable" in failed_resp.json()["detail"]

                done_resp = await client.get(f"/api/live-sessions/{done.id}/notes", headers=headers)
                assert done_resp.status_code == 200
                body = done_resp.json()
                assert body["notes"]["summary"] == notes_payload["summary"]
                assert body["notes"]["topics"][0]["title"] == "Loops"
                assert body["notes"]["topic_summary"] == notes_payload["summary"]

                forbidden = await client.get(
                    f"/api/live-sessions/{done.id}/notes", headers=outsider_headers
                )
                assert forbidden.status_code == 403
        finally:
            await _cleanup([teacher, learner, outsider], [processing, done, failed])

    run(_case())


def test_generate_endpoint_is_202_and_idempotent(monkeypatch):
    async def _case():
        teacher = await _user("GenerateTeacher", ["Python"])
        learner = await _user("GenerateLearner")
        session = await _session(teacher, learner)
        token = create_access_token(str(teacher.id))
        monkeypatch.setattr(local_notes, "schedule_notes_job", lambda _sid: None)

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                headers = {"Authorization": f"Bearer {token}"}
                first = await client.post(
                    f"/api/live-sessions/{session.id}/notes/generate", headers=headers
                )
                assert first.status_code == 202
                assert first.json()["status"] == "queued"
                assert first.json()["queued_now"] is True

                second = await client.post(
                    f"/api/live-sessions/{session.id}/notes/generate", headers=headers
                )
                assert second.status_code == 202
                assert second.json()["queued_now"] is False

                await LiveSession.get_motor_collection().update_one(
                    {"_id": session.id}, {"$set": {"notes_status": "processing"}}
                )
                processing = await client.post(
                    f"/api/live-sessions/{session.id}/notes/generate", headers=headers
                )
                assert processing.status_code == 202
                assert processing.json()["status"] == "processing"
                assert processing.json()["queued_now"] is False

                await LiveSession.get_motor_collection().update_one(
                    {"_id": session.id}, {"$set": {"notes_status": "failed", "notes_error": "boom"}}
                )
                retry = await client.post(
                    f"/api/live-sessions/{session.id}/notes/generate", headers=headers
                )
                assert retry.status_code == 202
                assert retry.json()["status"] == "queued"
                assert retry.json()["queued_now"] is True
                assert retry.json()["error"] is None
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


def test_summarize_falls_back_without_llm_and_repairs_json(monkeypatch):
    async def _case():
        timeline = [
            {"t_ms": 0, "source": "audio", "text": "Today we learn Python for loops."},
            {"t_ms": 12000, "source": "screen", "text": "for i in range(3): print(i)"},
        ]

        monkeypatch.setattr(settings, "notes_map_chunk_chars", 100000)
        monkeypatch.setattr(local_notes, "_resolve_llm_providers", lambda: ["ollama"])

        async def no_ollama(prompt, *, json_mode=False):
            return None

        monkeypatch.setattr(local_notes, "_call_ollama", no_ollama)
        fallback = await local_notes.summarize_timeline(
            skill="Python", title="Loops", timeline=timeline
        )
        assert fallback["generated_by"] == "fallback"
        assert fallback["summary"]
        assert isinstance(fallback["topics"], list)
        assert local_notes.validate_notes_payload(fallback) is not None

        valid = {
            "summary": "For loops repeat work.",
            "key_concepts": ["for loop", "range"],
            "topics": [{"title": "Loops", "timestamp": "00:00", "notes": ["range(3)"], "code": []}],
            "formulas_or_code": [],
            "hints": [{"question": "What repeats?", "hint": "Look at the body.", "difficulty": "easy"}],
            "common_mistakes": [],
            "revision_questions": [{"question": "When to loop?", "hint": "Repeated work."}],
            "next_steps": [],
        }
        calls = {"gemini": 0, "repair": 0}

        async def repaired_gemini(prompt, *, temperature=0.2):
            calls["gemini"] += 1
            if calls["gemini"] == 1:
                return "this is not json"
            calls["repair"] += 1
            return json.dumps(valid)

        monkeypatch.setattr(local_notes, "_resolve_llm_providers", lambda: ["gemini"])
        monkeypatch.setattr(local_notes, "_call_gemini", repaired_gemini)
        repaired = await local_notes.summarize_timeline(
            skill="Python", title="Loops", timeline=timeline
        )
        assert calls["repair"] == 1
        assert repaired["generated_by"] == "gemini"
        assert repaired["summary"] == valid["summary"]

    run(_case())


def test_empty_class_still_builds_schema_notes(monkeypatch):
    async def _case():
        teacher = await _user("EmptyTeacher", ["Python"])
        learner = await _user("EmptyLearner")
        session = await _session(teacher, learner, transcript=[])

        async def no_audio(_ls):
            return [], "No class audio was available for notes."

        async def no_images(_ls):
            return []

        monkeypatch.setattr(local_notes, "transcribe_session_recording", no_audio)
        monkeypatch.setattr(local_notes, "load_snapshot_images_for_notes", no_images)
        monkeypatch.setattr(local_notes, "_resolve_llm_providers", lambda: [])

        try:
            notes, sources, warnings = await local_notes.build_notes_for_session(session)
            assert notes["summary"]
            assert isinstance(notes["key_concepts"], list)
            assert isinstance(notes["topics"], list)
            assert sources == {"audio": False, "screen": False, "whiteboard": False, "chat": False}
            assert any("audio" in warning.lower() for warning in warnings)
            assert local_notes.validate_notes_payload(notes) is not None
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


def test_legacy_notes_are_preserved_and_mapped():
    legacy = {
        "title": "Python Basics",
        "description": "Variables and types.",
        "topic_summary": "We covered variables.",
        "screen_share_content": ["x = 1", "name = 'Ada'"],
        "whiteboard_content": "Types: int, str",
        "important_points": ["Variables store values", "Strings use quotes"],
    }

    mapped = local_notes.ensure_notes_schema(legacy)
    assert mapped["topic_summary"] == "We covered variables."
    assert mapped["screen_share_content"] == ["x = 1", "name = 'Ada'"]
    assert mapped["whiteboard_content"] == "Types: int, str"
    assert mapped["summary"] == "We covered variables."
    assert "Variables store values" in mapped["key_concepts"]
    assert mapped["topics"][0]["notes"]


def test_stuck_notes_jobs_are_recovered():
    async def _case():
        teacher = await _user("StuckTeacher", ["Python"])
        learner = await _user("StuckLearner")
        stale = await _session(teacher, learner, notes_status="processing")
        fresh = await _session(teacher, learner, notes_status="queued")
        old = datetime.utcnow() - timedelta(minutes=10)
        await LiveSession.get_motor_collection().update_one(
            {"_id": stale.id},
            {"$set": {"notes_started_at": old, "updated_at": old, "notes_stage": "summarizing"}},
        )

        try:
            recovered = await local_notes.recover_stuck_notes_jobs(1)
            assert recovered >= 1
            stored = await LiveSession.get(stale.id)
            assert stored.notes_status == "failed"
            assert "stalled" in (stored.notes_error or "").lower()
            assert (await LiveSession.get(fresh.id)).notes_status == "queued"
        finally:
            await _cleanup([teacher, learner], [stale, fresh])

    run(_case())


def test_stale_live_reconcile_skips_connected_teacher(monkeypatch):
    async def _case():
        await LiveSession.get_motor_collection().delete_many(
            {
                "status": "live",
                "class_started_at": {"$lt": datetime.utcnow() - timedelta(minutes=2)},
            }
        )
        teacher = await _user("StaleTeacher", ["Python"])
        learner = await _user("StaleLearner")
        old = datetime.utcnow() - timedelta(minutes=30)
        stale = await _session(
            teacher, learner, status="live", ended_at=None, class_started_at=old
        )
        fresh = await _session(
            teacher, learner, status="live", ended_at=None, class_started_at=datetime.utcnow()
        )
        connected = await _session(
            teacher, learner, status="live", ended_at=None, class_started_at=old
        )
        ended_calls = []

        async def fake_end_session(session_id, reason, **kwargs):
            ended_calls.append((str(session_id), reason))

        monkeypatch.setattr(live_sessions_route, "end_session", fake_end_session)
        live_sessions_route.classroom_manager.rooms[str(connected.room_id)] = {
            str(teacher.id): object()
        }

        try:
            reconciled = await local_notes.reconcile_stale_live_sessions(1)
            assert reconciled == 1
            assert ended_calls == [(str(stale.id), "stale_live_reconcile")]
        finally:
            live_sessions_route.classroom_manager.rooms.pop(str(connected.room_id), None)
            await _cleanup([teacher, learner], [stale, fresh, connected])

    run(_case())


def test_notes_ready_notification_is_sent_once():
    async def _case():
        teacher = await _user("NotifyTeacher", ["Python"])
        learner = await _user("NotifyLearner")
        session = await _session(teacher, learner, notes_status="done")

        try:
            notes = {"summary": "Done"}
            sources = {"audio": True, "screen": False, "whiteboard": False, "chat": False}
            await local_notes._notify_notes_ready(session.id, notes, sources)
            await local_notes._notify_notes_ready(session.id, notes, sources)

            count = await Notification.get_motor_collection().count_documents(
                {"user_id": learner.id, "type": "system"}
            )
            assert count == 1
            stored = await LiveSession.get(session.id)
            assert stored.notes_notified is True
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())
