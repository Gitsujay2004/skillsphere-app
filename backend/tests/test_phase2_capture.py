"""Phase 2 capture pipeline tests: snapshot hardening and recording finalize."""

from datetime import datetime, timedelta
import io
import uuid

import httpx
from bson import ObjectId
from PIL import Image

from app.main import app
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.live_session import LiveSession
from app.models.user import TeachingSkill, User
import app.routes.live_sessions as live_sessions_route
from app.services import video_processing
from tests.conftest import run


class _GridOut:
    def __init__(self, data: bytes, metadata: dict, filename: str):
        self._data = data
        self._pos = 0
        self.length = len(data)
        self.metadata = metadata
        self.filename = filename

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


class _GridIn:
    def __init__(self, bucket, filename: str, metadata: dict):
        self._bucket = bucket
        self._id = ObjectId()
        self._filename = filename
        self._metadata = metadata
        self._buffer = bytearray()

    async def write(self, data: bytes):
        self._buffer.extend(data)

    async def close(self):
        self._bucket.files[self._id] = (bytes(self._buffer), dict(self._metadata), self._filename)

    async def abort(self):
        self._buffer.clear()


class _Cursor:
    def __init__(self, docs):
        self._docs = docs

    async def to_list(self, length=None):
        return list(self._docs)


class _GridFS:
    def __init__(self):
        self.files: dict[ObjectId, tuple[bytes, dict, str]] = {}

    async def upload_from_stream(self, filename: str, source, metadata: dict | None = None) -> ObjectId:
        oid = ObjectId()
        raw = source if isinstance(source, (bytes, bytearray)) else bytes(source)
        self.files[oid] = (bytes(raw), dict(metadata or {}), filename)
        return oid

    async def open_download_stream(self, file_id: ObjectId) -> _GridOut:
        raw, meta, filename = self.files[file_id]
        return _GridOut(raw, meta, filename)

    async def open_upload_stream(self, filename: str, metadata: dict | None = None) -> _GridIn:
        return _GridIn(self, filename, dict(metadata or {}))

    def find(self, query: dict):
        docs = []
        metadata_query = {key[len("metadata."):]: value for key, value in query.items() if key.startswith("metadata.")}
        for oid, (_, meta, _) in self.files.items():
            if all(meta.get(key) == value for key, value in metadata_query.items()):
                docs.append({"_id": oid, "metadata": dict(meta), "uploadDate": datetime.utcnow()})
        return _Cursor(docs)

    async def delete(self, file_id: ObjectId):
        self.files.pop(file_id, None)


def _png_bytes(color=(30, 120, 200), size=(160, 90)) -> bytes:
    image = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


async def _user(first_name: str, teaching: list[str] | None = None) -> User:
    user = User(
        first_name=first_name,
        last_name="Capture",
        email=f"phase2_{first_name.lower()}_{uuid.uuid4().hex[:8]}@skillsphere.test",
        password_hash=hash_password("Test@1234"),
        email_verified=True,
        profile_complete=True,
        skills_teaching=[TeachingSkill(skill_name=s) for s in (teaching or [])],
    )
    await user.insert()
    return user


async def _session(teacher: User, learner: User, status: str = "live") -> LiveSession:
    now = datetime.utcnow()
    session = LiveSession(
        teacher_id=teacher.id,
        student_id=learner.id,
        skill="Python",
        scheduled_time=now - timedelta(minutes=20),
        class_started_at=now - timedelta(minutes=10),
        duration_minutes=60,
        status=status,
        room_id=f"room_{uuid.uuid4().hex[:8]}",
    )
    await session.insert()
    return session


async def _cleanup(users: list[User], sessions: list[LiveSession]):
    await LiveSession.get_motor_collection().delete_many({"_id": {"$in": [s.id for s in sessions]}})
    await User.get_motor_collection().delete_many({"_id": {"$in": [u.id for u in users]}})


def test_snapshot_validation_and_metadata(monkeypatch):
    async def _case():
        fake_gridfs = _GridFS()
        monkeypatch.setattr(live_sessions_route, "get_gridfs_bucket", lambda: fake_gridfs)
        monkeypatch.setattr(settings, "max_snapshots_per_session", 1)
        monkeypatch.setattr(settings, "max_snapshot_file_bytes", 5 * 1024 * 1024)

        teacher = await _user("Teacher", ["Python"])
        learner = await _user("Learner")
        outsider = await _user("Outsider")
        live = await _session(teacher, learner, status="live")
        ended = await _session(teacher, learner, status="completed")
        teacher_token = create_access_token(str(teacher.id))
        learner_token = create_access_token(str(learner.id))
        outsider_token = create_access_token(str(outsider.id))

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                ended_resp = await client.post(
                    f"/api/live-sessions/{ended.id}/snapshots",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    files={"file": ("snap.png", _png_bytes(), "image/png")},
                )
                assert ended_resp.status_code == 409

                learner_resp = await client.post(
                    f"/api/live-sessions/{live.id}/snapshots",
                    headers={"Authorization": f"Bearer {learner_token}"},
                    data={"source": "whiteboard", "type": "whiteboard"},
                    files={"file": ("snap.png", _png_bytes(), "image/png")},
                )
                assert learner_resp.status_code == 403

                outsider_resp = await client.post(
                    f"/api/live-sessions/{live.id}/snapshots",
                    headers={"Authorization": f"Bearer {outsider_token}"},
                    files={"file": ("snap.png", _png_bytes(), "image/png")},
                )
                assert outsider_resp.status_code == 403

                bad_resp = await client.post(
                    f"/api/live-sessions/{live.id}/snapshots",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    files={"file": ("snap.txt", b"not-an-image", "text/plain")},
                )
                assert bad_resp.status_code == 400

                monkeypatch.setattr(settings, "max_snapshot_file_bytes", 8)
                too_big_resp = await client.post(
                    f"/api/live-sessions/{live.id}/snapshots",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    files={"file": ("snap.png", _png_bytes(), "image/png")},
                )
                assert too_big_resp.status_code == 400
                monkeypatch.setattr(settings, "max_snapshot_file_bytes", 5 * 1024 * 1024)

                ok_resp = await client.post(
                    f"/api/live-sessions/{live.id}/snapshots",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    data={
                        "source": "whiteboard",
                        "capture_source": "auto",
                        "type": "whiteboard",
                        "t_offset_ms": "1234",
                        "label": "Derived diagram",
                    },
                    files={"file": ("whiteboard-board.png", _png_bytes(), "image/png")},
                )
                assert ok_resp.status_code == 200
                snapshot = ok_resp.json()["snapshot"]
                assert snapshot["source"] == "whiteboard"
                assert snapshot["capture_source"] == "auto"
                assert snapshot["t_offset_ms"] == 1234
                assert snapshot["filename"] == "whiteboard-board.png"
                assert snapshot["type"] == "whiteboard"

                cap_resp = await client.post(
                    f"/api/live-sessions/{live.id}/snapshots",
                    headers={"Authorization": f"Bearer {teacher_token}"},
                    files={"file": ("snap.png", _png_bytes(), "image/png")},
                )
                assert cap_resp.status_code == 409

                stored = await LiveSession.get(live.id)
                assert stored.screen_snapshots[0]["source"] == "whiteboard"
                assert stored.screen_snapshots[0]["t_offset_ms"] == 1234
                stored_file_id = ObjectId(stored.screen_snapshots[0]["file_id"])
                stored_meta = fake_gridfs.files[stored_file_id][1]
                assert stored_meta["session_id"] == str(live.id)
                assert stored_meta["kind"] == "snapshot"
                assert stored_meta["type"] == "whiteboard"
                assert stored_meta["t_offset_ms"] == 1234
        finally:
            await _cleanup([teacher, learner, outsider], [live, ended])

    run(_case())


def test_chunked_recording_finalize_probes_and_marks_partial(monkeypatch):
    async def _case():
        fake_gridfs = _GridFS()
        monkeypatch.setattr(live_sessions_route, "get_gridfs_bucket", lambda: fake_gridfs)
        monkeypatch.setattr(video_processing, "get_gridfs_bucket", lambda: fake_gridfs)

        async def fake_ffprobe(path: str):
            return {
                "format": {"duration": "12.3"},
                "streams": [
                    {"index": 0, "codec_type": "audio", "codec_name": "opus", "duration": "12.3"},
                ],
            }

        monkeypatch.setattr(video_processing, "_run_ffprobe", fake_ffprobe)

        teacher = await _user("Recorder", ["Python"])
        learner = await _user("Listener")
        session = await _session(teacher, learner, status="live")
        teacher_token = create_access_token(str(teacher.id))

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                headers = {"Authorization": f"Bearer {teacher_token}"}
                upload_id = "upload_test_123"
                for index, data in ((1, b"def"), (0, b"abc")):
                    resp = await client.post(
                        f"/api/live-sessions/{session.id}/recording/chunk",
                        headers=headers,
                        data={
                            "upload_id": upload_id,
                            "chunk_index": str(index),
                            "duration_seconds": "12",
                            "content_type": "audio/webm;codecs=opus",
                        },
                        files={"file": (f"chunk_{index}.webm", data, "audio/webm;codecs=opus")},
                    )
                    assert resp.status_code == 200

                fin_resp = await client.post(
                    f"/api/live-sessions/{session.id}/recording/finalize",
                    headers=headers,
                    data={
                        "upload_id": upload_id,
                        "duration_seconds": "12",
                        "share_with_student": "true",
                        "partial": "false",
                    },
                )
                assert fin_resp.status_code == 200
                data = fin_resp.json()
                assert data["has_recording"] is True
                assert data["recording_has_audio"] is True
                assert data["recording_duration_seconds"] == 12
                assert data["recording_is_partial"] is False
                assert data["recording_status"] == "idle"

                stored = await LiveSession.get(session.id)
                final_file = fake_gridfs.files[ObjectId(stored.recording_file_id)]
                assert final_file[0] == b"abcdef"
                assert not any(meta.get("kind") == "recording_chunk" for _, meta, _ in fake_gridfs.files.values())

                for index, data in ((0, b"partial"),):
                    chunk_resp = await client.post(
                        f"/api/live-sessions/{session.id}/recording/chunk",
                        headers=headers,
                        data={
                            "upload_id": "upload_partial_456",
                            "chunk_index": str(index),
                            "content_type": "audio/webm",
                        },
                        files={"file": (f"chunk_{index}.webm", data, "audio/webm")},
                    )
                    assert chunk_resp.status_code == 200

                partial_resp = await client.post(
                    f"/api/live-sessions/{session.id}/recording/finalize",
                    headers=headers,
                    data={"upload_id": "upload_partial_456", "partial": "true"},
                )
                assert partial_resp.status_code == 200
                partial_data = partial_resp.json()
                assert partial_data["recording_is_partial"] is True
                assert partial_data["recording_status"] == "partial"
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())
