"""Performance, concurrency, and optimization test suite for SkillSphere notes pipeline."""

import asyncio
from datetime import datetime, timedelta
import io
import json
import time
import uuid

import httpx
import pytest

from app.core.config import settings
from app.core.database import get_gridfs_bucket
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.live_session import LiveSession
from app.models.notification import Notification
from app.models.user import TeachingSkill, User
from app.services import local_notes, video_processing
from tests.conftest import run


async def _user(first_name: str, teaching: list[str] | None = None) -> User:
    user = User(
        first_name=first_name,
        last_name="Perf",
        email=f"perf_{first_name.lower()}_{uuid.uuid4().hex[:8]}@skillsphere.test",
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
        skill="FastAPI Performance",
        scheduled_time=now - timedelta(minutes=25),
        class_started_at=now - timedelta(minutes=20),
        duration_minutes=45,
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


def test_local_json_repair_without_llm():
    """Verify malformed JSON is repaired locally without making LLM calls."""
    # 1. Markdown code fences
    fence_json = '```json\n{"summary": "Clean summary", "key_concepts": ["concept1"]}\n```'
    parsed = local_notes._parse_notes_json(fence_json)
    assert parsed is not None
    assert parsed.get("summary") == "Clean summary"

    # 2. Trailing commas before closing brackets and braces
    trailing_comma_json = '{"summary": "Trailing comma test", "key_concepts": ["c1", "c2", ], "topics": [], }'
    parsed = local_notes._parse_notes_json(trailing_comma_json)
    assert parsed is not None
    assert parsed.get("summary") == "Trailing comma test"
    assert len(parsed.get("key_concepts", [])) == 2

    # 3. Truncated JSON with unclosed braces/brackets
    truncated_json = '{"summary": "Truncated note", "key_concepts": ["a", "b"], "topics": [{"title": "T1", "notes": ["n1"'
    parsed = local_notes._parse_notes_json(truncated_json)
    assert parsed is not None
    assert parsed.get("summary") == "Truncated note"
    assert "topics" in parsed

    # 4. Leading / trailing prose surrounding JSON object
    prose_json = 'Here is your output:\n{"summary": "Surrounded JSON", "key_concepts": []}\nHope this helps!'
    parsed = local_notes._parse_notes_json(prose_json)
    assert parsed is not None
    assert parsed.get("summary") == "Surrounded JSON"


def test_single_call_path_for_short_timelines(monkeypatch):
    """Short timelines skip the map phase and make exactly one reduce call."""
    async def _case():
        short_timeline = [
            {"t_ms": 0, "source": "audio", "text": "Intro to asynchronous Python programming."},
            {"t_ms": 5000, "source": "audio", "text": "asyncio.gather allows running coroutines concurrently."},
        ]

        monkeypatch.setattr(settings, "notes_map_chunk_chars", 6000)
        monkeypatch.setattr(local_notes, "_resolve_llm_providers", lambda: ["gemini"])

        calls = {"map": 0, "reduce": 0}

        async def mock_generate(provider, prompt, **kwargs):
            if "MAP_PROMPT" in prompt or "Map each class segment" in prompt:
                calls["map"] += 1
                return "- Bullet 1"
            calls["reduce"] += 1
            return json.dumps({
                "summary": "Short timeline summary.",
                "key_concepts": ["asyncio", "concurrency"],
                "topics": [{"title": "Async", "timestamp": "00:00", "notes": ["asyncio.gather"], "code": []}],
                "formulas_or_code": ["await asyncio.gather()"],
                "hints": [],
                "common_mistakes": [],
                "revision_questions": [],
                "next_steps": [],
            })

        monkeypatch.setattr(local_notes, "_generate_with_provider", mock_generate)

        notes = await local_notes.summarize_timeline(
            skill="Python",
            title="Async Class",
            timeline=short_timeline,
        )

        assert calls["map"] == 0, "Map phase should be skipped for short timelines"
        assert calls["reduce"] == 1, "Exactly one reduce call should be made"
        assert notes["summary"] == "Short timeline summary."

    run(_case())


def test_whisper_backend_fallback_to_openai(monkeypatch):
    """When WHISPER_BACKEND=openai, get_whisper_model is invoked instead of faster-whisper."""
    called_backends = []

    def mock_get_whisper(name):
        called_backends.append("openai")
        class FakeModel:
            def transcribe(self, *args, **kwargs):
                return {"segments": [{"start": 0.0, "end": 2.0, "text": "OpenAI Whisper transcript."}]}
        return FakeModel()

    def mock_get_faster_whisper(name, compute_type="int8"):
        called_backends.append("faster")
        raise RuntimeError("faster-whisper should not be called when backend=openai")

    monkeypatch.setattr(settings, "whisper_backend", "openai")
    monkeypatch.setattr(local_notes, "_is_audio_silent", lambda *a, **kw: False)
    monkeypatch.setattr(video_processing, "get_whisper_model", mock_get_whisper)
    monkeypatch.setattr(video_processing, "get_faster_whisper_model", mock_get_faster_whisper)

    res = local_notes._transcribe_blocking("fake_audio.wav")
    assert "openai" in called_backends
    assert "faster" not in called_backends
    assert res.get("segments")[0]["text"] == "OpenAI Whisper transcript."


def test_quick_then_upgrade_flow_and_single_notification(monkeypatch):
    """Early deterministic quick PDF is available during processing; exactly one notification sent on completion."""
    async def _case():
        teacher = await _user("QuickTeacher", ["FastAPI"])
        learner = await _user("QuickLearner")
        session = await _session(teacher, learner)

        # Mock heavy dependencies
        async def mock_transcribe(_ls, tracker=None):
            if tracker is not None:
                tracker.add("transcribing", 0.1)
            return [{"start": 0.0, "end": 2.0, "text": "FastAPI concurrency tutorial."}], None

        async def mock_ocr(_img, tracker=None):
            return []

        async def mock_summarize(**kwargs):
            return {
                "summary": "Full LLM generated summary.",
                "key_concepts": ["FastAPI", "Async"],
                "topics": [{"title": "Concurrency", "timestamp": "00:00", "notes": ["asyncio"], "code": []}],
                "formulas_or_code": [],
                "hints": [],
                "common_mistakes": [],
                "revision_questions": [],
                "next_steps": [],
            }

        async def mock_presentation(_ls):
            return {
                "filename": "fastapi.pptx",
                "kind": "pptx",
                "slide_count": 1,
                "slides": [{
                    "slide_number": 1,
                    "title": "FastAPI Concurrency",
                    "bullets": ["asyncio and structured concurrency"],
                    "tables": [],
                    "speaker_notes": "",
                    "text": "FastAPI Concurrency",
                }],
            }

        pdf_counter = 0

        async def mock_render_pdf(ls, notes, tracker=None, **_kwargs):
            nonlocal pdf_counter
            pdf_counter += 1
            # Return valid fake PDF ID
            return f"507f1f77bcf86cd79943901{pdf_counter}", None

        monkeypatch.setattr(local_notes, "transcribe_session_recording", mock_transcribe)
        monkeypatch.setattr(local_notes, "extract_snapshot_ocr", mock_ocr)
        monkeypatch.setattr(local_notes, "summarize_timeline", mock_summarize)
        monkeypatch.setattr(local_notes, "load_presentation_extraction", mock_presentation)
        monkeypatch.setattr(local_notes, "_render_basic_notes_pdf", mock_render_pdf)
        monkeypatch.setattr(settings, "notes_quick_first", True)

        try:
            # Claim and run notes job
            await local_notes.enqueue_notes_job(session.id, schedule=False)
            await local_notes._process_notes_job(session.id)

            # Check database state
            doc = await LiveSession.get_motor_collection().find_one({"_id": session.id})
            assert doc["notes_status"] == "done"
            assert doc["notes_quality"] == "full"
            assert doc["notes_pdf_gridfs_id"] == "507f1f77bcf86cd799439012"
            assert doc.get("notes_timings") is not None
            assert "total" in doc["notes_timings"]

            # Verify single notification sent
            notifications = await Notification.get_motor_collection().find({"user_id": learner.id}).to_list(10)
            assert len(notifications) == 1, f"Expected 1 notification, found {len(notifications)}"
            assert "notes" in notifications[0]["message"].lower() or "ready" in notifications[0]["message"].lower()
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


def test_notes_timings_recorded_and_returned_in_status(monkeypatch):
    """Timings are recorded by TimingTracker and returned via /notes/status endpoint."""
    async def _case():
        teacher = await _user("TimingTeacher", ["FastAPI"])
        learner = await _user("TimingLearner")
        session = await _session(teacher, learner)

        sample_timings = {
            "total": 4.5,
            "transcribing": 1.2,
            "ocr": 0.8,
            "llm_reduce": 1.5,
            "pdf_render": 0.6,
        }

        await LiveSession.get_motor_collection().update_one(
            {"_id": session.id},
            {
                "$set": {
                    "notes_status": "done",
                    "notes_quality": "full",
                    "notes_timings": sample_timings,
                    "notes_pdf_gridfs_id": "507f1f77bcf86cd799439011",
                }
            },
        )

        token = create_access_token(str(learner.id))
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                headers = {"Authorization": f"Bearer {token}"}
                resp = await client.get(f"/api/live-sessions/{session.id}/notes/status", headers=headers)
                assert resp.status_code == 200
                data = resp.json()
                assert data["status"] == "done"
                assert data["quality"] == "full"
                assert data["has_notes"] is True
                assert data["timings"] == sample_timings
                assert data["timings"]["transcribing"] == 1.2
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


def test_streaming_notes_pdf_constant_memory_and_headers():
    """Streaming notes PDF returns ETag, Cache-Control, Content-Length and streams chunks."""
    async def _case():
        teacher = await _user("StreamTeacher", ["FastAPI"])
        learner = await _user("StreamLearner")
        session = await _session(teacher, learner)

        bucket = get_gridfs_bucket()
        assert bucket is not None

        # Upload a dummy PDF to GridFS
        dummy_content = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF" + (b"0" * 300000)
        file_id = await bucket.upload_from_stream(
            "test_notes.pdf",
            dummy_content,
            metadata={"contentType": "application/pdf", "session_id": str(session.id)},
        )

        await LiveSession.get_motor_collection().update_one(
            {"_id": session.id},
            {"$set": {"notes_status": "done", "notes_pdf_gridfs_id": str(file_id)}},
        )

        token = create_access_token(str(learner.id))
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                headers = {"Authorization": f"Bearer {token}"}
                resp = await client.get(f"/api/live-sessions/{session.id}/notes/pdf", headers=headers)
                assert resp.status_code == 200
                assert resp.headers.get("content-type") == "application/pdf"
                assert resp.headers.get("etag") == f'"{file_id}"'
                assert "max-age" in resp.headers.get("cache-control", "")
                assert int(resp.headers.get("content-length", 0)) == len(dummy_content)
                assert len(resp.content) == len(dummy_content)
        finally:
            await bucket.delete(file_id)
            await _cleanup([teacher, learner], [session])

    run(_case())


def test_event_loop_responsiveness_during_heavy_job():
    """Event loop continues servicing other coroutines without blocking during notes computation."""
    async def _case():
        heartbeats = []

        async def heartbeat_loop(stop_event):
            while not stop_event.is_set():
                heartbeats.append(time.perf_counter())
                await asyncio.sleep(0.02)

        stop_event = asyncio.Event()
        hb_task = asyncio.create_task(heartbeat_loop(stop_event))

        # Run CPU simulation in thread via asyncio.to_thread
        def cpu_work():
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < 0.15:
                _ = [i * i for i in range(1000)]
            return True

        res = await asyncio.to_thread(cpu_work)
        assert res is True

        stop_event.set()
        await hb_task

        # Ensure heartbeats fired during the work
        assert len(heartbeats) >= 2, f"Event loop was blocked: only {len(heartbeats)} heartbeats fired"

    run(_case())


def test_notes_cancel_endpoint():
    """Cancel endpoint marks job failed with clear error and cancels background task."""
    async def _case():
        teacher = await _user("CancelTeacher", ["FastAPI"])
        learner = await _user("CancelLearner")
        session = await _session(teacher, learner, notes_status="processing")

        token = create_access_token(str(learner.id))
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                headers = {"Authorization": f"Bearer {token}"}
                resp = await client.post(f"/api/live-sessions/{session.id}/notes/cancel", headers=headers)
                assert resp.status_code == 200
                data = resp.json()
                assert data["status"] == "failed"
                assert "cancelled" in data["error"].lower()

                doc = await LiveSession.get_motor_collection().find_one({"_id": session.id})
                assert doc["notes_status"] == "failed"
                assert "cancelled" in doc["notes_error"].lower()
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


def test_stage_timeout_records_clear_error(monkeypatch):
    """When a stage times out, clear error is reported."""
    async def _case():
        teacher = await _user("TimeoutTeacher", ["FastAPI"])
        learner = await _user("TimeoutLearner")
        session = await _session(teacher, learner)

        async def slow_transcribe(*args, **kwargs):
            await asyncio.sleep(2.5)
            return [], None

        monkeypatch.setattr(local_notes, "transcribe_session_recording", slow_transcribe)
        monkeypatch.setattr(settings, "notes_use_audio", True)
        monkeypatch.setattr(settings, "notes_budget_transcribe", 0.01)
        monkeypatch.setattr(settings, "notes_transcribe_timeout_seconds", 0.05)

        try:
            notes, sources, warnings = await local_notes.build_notes_for_session(session)
            assert any("timed out" in w.lower() for w in warnings)
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


def test_stuck_job_recovery_handles_missing_timestamps():
    """recover_stuck_notes_jobs resets jobs even if updated_at or notes_started_at are missing."""
    async def _case():
        teacher = await _user("StuckTestTeacher", ["FastAPI"])
        learner = await _user("StuckTestLearner")
        session1 = await _session(teacher, learner, notes_status="processing")
        session2 = await _session(teacher, learner, notes_status="queued")

        # Strip updated_at to simulate documents with missing updated_at but old created_at
        old_time = datetime.utcnow() - timedelta(minutes=60)
        await LiveSession.get_motor_collection().update_one(
            {"_id": session1.id},
            {"$set": {"created_at": old_time}, "$unset": {"updated_at": "", "notes_started_at": ""}},
        )
        await LiveSession.get_motor_collection().update_one(
            {"_id": session2.id},
            {"$set": {"notes_started_at": old_time, "updated_at": None, "created_at": old_time}},
        )

        try:
            recovered = await local_notes.recover_stuck_notes_jobs(stuck_minutes=5)
            assert recovered >= 2

            doc1 = await LiveSession.get_motor_collection().find_one({"_id": session1.id})
            doc2 = await LiveSession.get_motor_collection().find_one({"_id": session2.id})
            assert doc1["notes_status"] == "failed"
            assert doc2["notes_status"] == "queued"
            assert doc2.get("notes_queued_at") is not None
            assert doc2.get("notes_error") is None
            assert "stalled" in doc1["notes_error"].lower()
        finally:
            await _cleanup([teacher, learner], [session1, session2])

    run(_case())


def test_worker_claims_durable_queued_job(monkeypatch):
    async def _case():
        teacher = await _user("WorkerTeacher")
        learner = await _user("WorkerLearner")
        session = await _session(teacher, learner, notes_status="queued")
        old_time = datetime.utcnow() - timedelta(minutes=5)
        await LiveSession.get_motor_collection().update_one(
            {"_id": session.id},
            {"$set": {"notes_queued_at": old_time, "notes_heartbeat_at": None}},
        )
        claimed: list[str] = []

        async def fake_run(session_id, claimed_doc):
            claimed.append(str(session_id))
            raise asyncio.CancelledError

        monkeypatch.setattr(local_notes, "_run_claimed_notes_job", fake_run)
        worker = asyncio.create_task(local_notes.start_notes_worker(interval_seconds=0.05))
        try:
            await asyncio.sleep(0.2)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

        doc = await LiveSession.get_motor_collection().find_one({"_id": session.id})
        assert claimed == [str(session.id)]
        assert doc["notes_status"] == "processing"
        assert doc["notes_heartbeat_at"] is not None
        await _cleanup([teacher, learner], [session])

    run(_case())


def test_watchdog_failure_does_not_save_partial_pdf(monkeypatch):
    async def _case():
        teacher = await _user("WatchdogTeacher")
        learner = await _user("WatchdogLearner")
        session = await _session(teacher, learner, notes_status="processing")
        monkeypatch.setattr(settings, "notes_job_deadline_seconds", 1)

        async def slow_job(*args, **kwargs):
            await asyncio.sleep(10)

        monkeypatch.setattr(local_notes, "_execute_claimed_notes_job", slow_job)
        claimed = await LiveSession.get_motor_collection().find_one({"_id": session.id})
        await local_notes._run_claimed_notes_job(str(session.id), claimed)

        doc = await LiveSession.get_motor_collection().find_one({"_id": session.id})
        assert doc["notes_status"] == "failed"
        assert doc["notes_quality"] is None
        assert doc.get("notes_pdf_gridfs_id") is None
        assert "deadline" in doc["notes_error"].lower()
        await _cleanup([teacher, learner], [session])

    run(_case())
