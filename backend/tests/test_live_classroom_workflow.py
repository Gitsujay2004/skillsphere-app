"""End-to-end tests for Live Classroom WebRTC/WS screen sharing state,
recording upload & Range streaming + learner permission control, screen-share
snapshot capture & retrieval, and rich PDF generation + download.
"""

from datetime import datetime, timedelta
import io
import uuid

import httpx
import pdfplumber
from bson import ObjectId
from PIL import Image

from app.main import app
from app.core.security import create_access_token, hash_password
from app.models.live_session import LiveSession
from app.models.user import TeachingSkill, User
import app.routes.live_sessions as live_sessions_route
from tests.conftest import run


class _FakeGridOut:
    def __init__(self, data: bytes, metadata: dict | None = None, filename: str = "file.bin"):
        self._data = data
        self._pos = 0
        self.length = len(data)
        self.metadata = metadata or {}
        self.filename = filename
        self.content_type = self.metadata.get("contentType")

    async def seek(self, pos: int):
        self._pos = max(0, min(pos, self.length))

    async def read(self, n: int = -1) -> bytes:
        if self._pos >= self.length:
            return b""
        if n is None or n < 0:
            chunk = self._data[self._pos:]
            self._pos = self.length
            return chunk
        chunk = self._data[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk

    def close(self):
        return None


class _FakeGridFSBucket:
    def __init__(self):
        self.files: dict[ObjectId, tuple[bytes, dict, str]] = {}

    async def upload_from_stream(self, filename: str, source, metadata: dict | None = None) -> ObjectId:
        oid = ObjectId()
        raw = source if isinstance(source, (bytes, bytearray)) else bytes(source)
        self.files[oid] = (bytes(raw), dict(metadata or {}), filename)
        return oid

    async def open_download_stream(self, file_id: ObjectId) -> _FakeGridOut:
        if file_id not in self.files:
            raise FileNotFoundError(f"Missing GridFS file {file_id}")
        raw, meta, fname = self.files[file_id]
        return _FakeGridOut(raw, metadata=meta, filename=fname)


def _make_png_bytes(color=(34, 139, 230), size=(320, 180)) -> bytes:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _extract_pdf_text_and_images(pdf_bytes: bytes) -> tuple[str, int]:
    assert pdf_bytes.startswith(b"%PDF-")
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        text = "\n".join((page.extract_text() or "") for page in pdf.pages)
        image_count = sum(len(page.images) for page in pdf.pages)
    return text, image_count


async def _create_user(first_name: str, last_name: str, teaching: list[str] | None = None) -> User:
    user = User(
        first_name=first_name,
        last_name=last_name,
        email=f"lc_test_{first_name.lower()}_{uuid.uuid4().hex[:8]}@skillsphere.test",
        password_hash=hash_password("Test@1234"),
        email_verified=True,
        profile_complete=True,
        skills_teaching=[TeachingSkill(skill_name=s) for s in (teaching or [])],
    )
    await user.insert()
    return user


async def _cleanup(user_ids: list[ObjectId], session_ids: list[ObjectId]):
    await LiveSession.get_motor_collection().delete_many({"_id": {"$in": session_ids}})
    await User.get_motor_collection().delete_many({"_id": {"$in": user_ids}})


class _FakeWebSocket:
    def __init__(self):
        self.accepted = False
        self.sent: list[dict] = []

    async def accept(self):
        self.accepted = True

    async def send_json(self, data: dict):
        self.sent.append(data)

    async def close(self, code: int = 1000, reason: str = ""):
        return None


def test_classroom_manager_screen_share_state_and_safe_reconnect_leave():
    async def _case():
        mgr = live_sessions_route.ClassroomManager()
        room = f"room_{uuid.uuid4().hex[:8]}"
        ws_teacher = _FakeWebSocket()
        ws_student_old = _FakeWebSocket()
        ws_student_new = _FakeWebSocket()

        await mgr.join(room, "teacher-1", ws_teacher)
        mgr.set_camera_stream(room, "teacher-1", "cam-stream-t")
        mgr.set_screen_share(room, "teacher-1", active=True, stream_id="scr-stream-t", track_id="scr-track-t")

        active_shares = mgr.get_active_screen_shares(room)
        assert len(active_shares) == 1
        assert active_shares[0]["stream_id"] == "scr-stream-t"
        assert active_shares[0]["track_id"] == "scr-track-t"
        assert mgr.get_camera_streams(room) == {"teacher-1": "cam-stream-t"}

        # Simulate reconnect overlap: new socket joins before old socket's disconnect fires
        await mgr.join(room, "student-1", ws_student_old)
        await mgr.join(room, "student-1", ws_student_new)
        left_stale, _ = mgr.leave(room, "student-1", ws=ws_student_old)
        assert not left_stale
        assert "student-1" in mgr.peers(room)

        # Teacher disconnects while sharing screen -> screen share cleaned cleanly
        left_teacher, was_sharing = mgr.leave(room, "teacher-1", ws=ws_teacher)
        assert left_teacher is True
        assert was_sharing is True
        assert mgr.get_active_screen_shares(room) == []

    run(_case())


def test_snapshots_recording_streaming_and_rich_pdf_download(monkeypatch):
    async def _case():
        monkeypatch.setattr(
            live_sessions_route.local_notes, "schedule_notes_job", lambda _sid: None
        )
        fake_gridfs = _FakeGridFSBucket()
        orig_bucket_fn = live_sessions_route.get_gridfs_bucket
        live_sessions_route.get_gridfs_bucket = lambda: fake_gridfs

        teacher = await _create_user("Ada", "Lovelace", teaching=["Python"])
        learner = await _create_user("Alan", "Turing")
        outsider = await _create_user("Grace", "Hopper")

        now = datetime.utcnow()
        ls = LiveSession(
            teacher_id=teacher.id,
            student_id=learner.id,
            skill="Python Asyncio",
            title="Mastering Asyncio Event Loops",
            description="Understand coroutines, tasks, and concurrency in Python.",
            scheduled_time=now - timedelta(minutes=30),
            ended_at=now - timedelta(minutes=5),
            duration_minutes=45,
            status="live",
            room_id=f"room_{uuid.uuid4().hex[:8]}",
            attendance=[
                {"user_id": str(teacher.id), "join_time": now - timedelta(minutes=30), "leave_time": now - timedelta(minutes=5), "duration_seconds": 1500},
                {"user_id": str(learner.id), "join_time": now - timedelta(minutes=29), "leave_time": now - timedelta(minutes=5), "duration_seconds": 1440},
            ],
            transcript=[
                {"user_id": str(teacher.id), "name": "Ada Lovelace", "message": "Let us compare asyncio.gather with TaskGroup.", "timestamp": (now - timedelta(minutes=25)).isoformat() + "Z"},
                {"user_id": str(learner.id), "name": "Alan Turing", "message": "How do cancelled tasks propagate exceptions?", "timestamp": (now - timedelta(minutes=20)).isoformat() + "Z"},
            ],
            chat_count=2,
            whiteboard_actions=6,
        )
        await ls.insert()

        teacher_token = create_access_token(str(teacher.id))
        learner_token = create_access_token(str(learner.id))
        outsider_token = create_access_token(str(outsider.id))

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                # 1. Auth checks & snapshot upload
                unauth_resp = await client.post(
                    f"/api/live-sessions/{ls.id}/snapshots",
                    files={"file": ("snap.png", _make_png_bytes(), "image/png")},
                )
                assert unauth_resp.status_code in (401, 403)

                learner_snap_resp = await client.post(
                    f"/api/live-sessions/{ls.id}/snapshots",
                    headers={"Authorization": f"Bearer {learner_token}"},
                    data={"source": "whiteboard", "type": "whiteboard"},
                    files={"file": ("snap.png", _make_png_bytes(), "image/png")},
                )
                assert learner_snap_resp.status_code == 403

                corrupt_resp = await client.post(
                    f"/api/live-sessions/{ls.id}/snapshots",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    files={"file": ("bad.png", b"not-an-image", "image/png")},
                )
                assert corrupt_resp.status_code == 400

                snap1_resp = await client.post(
                    f"/api/live-sessions/{ls.id}/snapshots",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    data={"label": "Event Loop Diagram", "source": "manual"},
                    files={"file": ("snap1.png", _make_png_bytes((20, 120, 210)), "image/png")},
                )
                assert snap1_resp.status_code == 200
                snap1 = snap1_resp.json()["snapshot"]
                assert snap1_resp.json()["snapshot_count"] == 1

                snap2_resp = await client.post(
                    f"/api/live-sessions/{ls.id}/snapshots",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    data={"label": "TaskGroup Code Demo", "source": "auto"},
                    files={"file": ("snap2.png", _make_png_bytes((220, 90, 60)), "image/png")},
                )
                assert snap2_resp.status_code == 200
                assert snap2_resp.json()["snapshot_count"] == 2

                # Learner can view snapshots; outsider cannot
                get_snap = await client.get(
                    f"/api/live-sessions/{ls.id}/snapshots/{snap1['id']}",
                    headers={"Authorization": f"Bearer {learner_token}"},
                )
                assert get_snap.status_code == 200
                assert get_snap.headers["content-type"].startswith("image/jpeg")

                outsider_snap = await client.get(
                    f"/api/live-sessions/{ls.id}/snapshots/{snap1['id']}",
                    headers={"Authorization": f"Bearer {outsider_token}"},
                )
                assert outsider_snap.status_code == 403

                # 2. Recording upload, Range streaming & learner access toggle
                fake_webm = b"\x1a\x45\xdf\xa3" + b"WEBM_MOCK_STREAM_DATA_" * 120
                up_resp = await client.post(
                    f"/api/live-sessions/{ls.id}/recording/upload",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    data={"duration_seconds": "1500", "share_with_student": "true"},
                    files={"file": ("classroom.webm", fake_webm, "video/webm")},
                )
                assert up_resp.status_code == 200
                up_data = up_resp.json()
                assert up_data["has_recording"] is True
                assert up_data["can_view_recording"] is True
                assert up_data["recording_duration_seconds"] == 1500

                # Full stream as learner
                full_rec = await client.get(
                    f"/api/live-sessions/{ls.id}/recording",
                    headers={"Authorization": f"Bearer {learner_token}"},
                )
                assert full_rec.status_code == 200
                assert full_rec.content == fake_webm

                # HTTP 206 Partial Content byte-range request
                range_rec = await client.get(
                    f"/api/live-sessions/{ls.id}/recording",
                    headers={"Authorization": f"Bearer {learner_token}", "Range": "bytes=4-35"},
                )
                assert range_rec.status_code == 206
                assert range_rec.headers["content-range"] == f"bytes 4-35/{len(fake_webm)}"
                assert range_rec.content == fake_webm[4:36]

                # Revoke learner permission -> learner gets 403; teacher still gets 200
                revoke_resp = await client.put(
                    f"/api/live-sessions/{ls.id}/recording/access",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    json={"shared_with_student": False},
                )
                assert revoke_resp.status_code == 200

                denied_learner_rec = await client.get(
                    f"/api/live-sessions/{ls.id}/recording",
                    headers={"Authorization": f"Bearer {learner_token}"},
                )
                assert denied_learner_rec.status_code == 403

                teacher_rec = await client.get(
                    f"/api/live-sessions/{ls.id}/recording",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                )
                assert teacher_rec.status_code == 200

                # Notes PDF is not available until the async job finishes
                learner_pdf_resp = await client.get(
                    f"/api/live-sessions/{ls.id}/notes/pdf",
                    headers={"Authorization": f"Bearer {learner_token}"},
                )
                assert learner_pdf_resp.status_code == 409

                # Re-grant permission and queue notes generation
                await client.put(
                    f"/api/live-sessions/{ls.id}/recording/access",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    json={"shared_with_student": True},
                )

                gen_resp = await client.post(
                    f"/api/live-sessions/{ls.id}/notes/generate",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                )
                assert gen_resp.status_code == 202
                gen_data = gen_resp.json()
                assert gen_data["status"] == "queued"
                assert gen_data["queued_now"] is True

                status_resp = await client.get(
                    f"/api/live-sessions/{ls.id}/notes/status",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                )
                assert status_resp.status_code == 200
                assert status_resp.json()["status"] == "queued"

                # While queued/processing, downloads must not generate a PDF on demand
                queued_pdf_resp = await client.get(
                    f"/api/live-sessions/{ls.id}/notes/pdf",
                    headers={"Authorization": f"Bearer {learner_token}"},
                )
                assert queued_pdf_resp.status_code == 409

                # Simulate the notes job completing and storing its PDF in GridFS
                import asyncio

                from app.services.notes_pdf import notes_pdf_filename, render_notes_pdf
                from app.services.session_notes import basic_session_notes, enrich_session_notes

                notes = await basic_session_notes(ls, 0)
                notes.update(
                    {
                        "summary": "Compared asyncio.gather with TaskGroup and cancellation semantics.",
                        "key_concepts": ["Event loops", "Task cancellation"],
                        "topics": [
                            {
                                "title": "TaskGroup",
                                "timestamp": "00:05:00",
                                "notes": ["asyncio.gather coerces awaitables"],
                                "code": ["asyncio.gather(*tasks)"],
                            }
                        ],
                        "formulas_or_code": ["async with asyncio.TaskGroup() as tg:"],
                        "hints": [{"question": "Why TaskGroup?", "hint": "Structured concurrency", "difficulty": "medium"}],
                        "common_mistakes": ["Forgetting to await a task"],
                        "revision_questions": [{"question": "How do cancellations propagate?", "hint": "ExceptionGroup"}],
                        "next_steps": ["Practice cancellation handling"],
                        "sources": {"snapshots": 2, "transcript": True},
                        "warnings": [],
                        "extracted_content": [
                            {
                                "title": "Event Loop Diagram",
                                "timestamp": "00:04:00",
                                "paragraphs": ["OCR: one event loop schedules many coroutines."],
                                "bullets": ["OCR: tasks yield control at await points"],
                            },
                            {
                                "title": "TaskGroup Code Demo",
                                "timestamp": "00:05:00",
                                "paragraphs": ["OCR: async with asyncio.TaskGroup() as tg:"],
                                "bullets": ["OCR: tg.create_task(worker())"],
                            },
                        ],
                    }
                )
                ls = await LiveSession.get(ls.id)
                notes = await enrich_session_notes(ls, notes, 0, viewer_is_teacher=False)
                pdf_bytes = await asyncio.to_thread(render_notes_pdf, notes, ls.skill)
                file_id = await fake_gridfs.upload_from_stream(
                    notes_pdf_filename(ls.skill, ls.ended_at),
                    pdf_bytes,
                    metadata={"contentType": "application/pdf", "session_id": str(ls.id)},
                )
                ls.notes_status = "done"
                ls.notes_pdf_gridfs_id = str(file_id)
                ls.notes_json = notes
                await ls.save()

                pdf_resp = await client.get(
                    f"/api/live-sessions/{ls.id}/notes/pdf",
                    headers={"Authorization": f"Bearer {learner_token}"},
                )
                assert pdf_resp.status_code == 200
                assert pdf_resp.headers["content-type"] == "application/pdf"
                disposition = pdf_resp.headers.get("content-disposition", "")
                assert "SkillSphere-Notes-Python-Asyncio-" in disposition
                assert "filename*=UTF-8''" in disposition
                assert pdf_resp.content.startswith(b"%PDF-")

                pdf_text, img_count = _extract_pdf_text_and_images(pdf_resp.content)
                assert img_count == 0
                assert "Supporting Source Details" in pdf_text
                assert "OCR: one event loop schedules many coroutines." in pdf_text
                assert "OCR: async with asyncio.TaskGroup() as tg:" in pdf_text
                assert "Mastering Asyncio Event Loops" in pdf_text
                assert "Ada Lovelace" in pdf_text
                assert "Alan Turing" in pdf_text
                assert "Event Loop Diagram" in pdf_text
                assert "TaskGroup Code Demo" in pdf_text
                assert "asyncio.gather" in pdf_text
                assert "Recording Information" in pdf_text
                compact_pdf_text = "".join(pdf_text.split())
                assert f"/api/live-sessions/{ls.id}/recording" in compact_pdf_text
        finally:
            live_sessions_route.get_gridfs_bucket = orig_bucket_fn
            await _cleanup([teacher.id, learner.id, outsider.id], [ls.id])

    run(_case())
