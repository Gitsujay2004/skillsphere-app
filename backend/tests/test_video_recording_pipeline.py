"""Tests for Video + Audio Recording Pipeline, Seekable Remux, HTTP Range Streaming, and Retention."""

from datetime import datetime, timedelta
import io
import uuid

import httpx
from bson import ObjectId
import pytest

from app.main import app
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.live_session import LiveSession
from app.models.user import TeachingSkill, User
import app.routes.live_sessions as live_sessions_route
from app.services import video_processing
from tests.conftest import run


@pytest.fixture(autouse=True)
def _cleanup_recording_test_data():
    yield
    run(_delete_recording_test_data())


async def _delete_recording_test_data():
    await LiveSession.get_motor_collection().delete_many(
        {"title": "WebRTC Live Classroom Video Recording"}
    )
    await User.get_motor_collection().delete_many({"email": {"$regex": "^rec_"}})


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
        chunk = self._data[self._pos : self._pos + n]
        self._pos += len(chunk)
        return chunk

    def seek(self, pos: int):
        self._pos = max(0, min(pos, self.length))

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
        metadata_query = {
            key[len("metadata.") :]: value
            for key, value in query.items()
            if key.startswith("metadata.")
        }
        for oid, (data, meta, _) in self.files.items():
            if all(meta.get(key) == value for key, value in metadata_query.items()):
                docs.append({
                    "_id": oid,
                    "length": len(data),
                    "metadata": dict(meta),
                    "uploadDate": datetime.utcnow(),
                })
        return _Cursor(docs)

    async def delete(self, file_id: ObjectId):
        self.files.pop(file_id, None)


async def _user(first_name: str) -> User:
    user = User(
        first_name=first_name,
        last_name="RecTester",
        email=f"rec_{first_name.lower()}_{uuid.uuid4().hex[:8]}@skillsphere.test",
        password_hash=hash_password("Pass@1234"),
        email_verified=True,
        profile_complete=True,
        skills_teaching=[TeachingSkill(skill_name="WebRTC")],
    )
    await user.insert()
    return user


async def _session(teacher: User, learner: User) -> LiveSession:
    now = datetime.utcnow()
    ls = LiveSession(
        teacher_id=teacher.id,
        student_id=learner.id,
        skill="WebRTC",
        title="WebRTC Live Classroom Video Recording",
        scheduled_time=now - timedelta(minutes=30),
        class_started_at=now - timedelta(minutes=25),
        duration_minutes=60,
        status="live",
        room_id=f"room_{uuid.uuid4().hex[:8]}",
    )
    await ls.insert()
    return ls


def test_probe_summary_extracts_video_and_audio_metadata():
    metadata = {
        "format": {
            "duration": "125.4",
            "size": "10485760",
        },
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "codec_name": "vp9",
                "width": 1280,
                "height": 720,
                "duration": "125.4",
            },
            {
                "index": 1,
                "codec_type": "audio",
                "codec_name": "opus",
                "duration": "125.35",
            },
        ],
    }
    summary = video_processing._probe_summary(metadata)
    assert summary["has_video"] is True
    assert summary["has_audio"] is True
    assert summary["width"] == 1280
    assert summary["height"] == 720
    assert summary["size_bytes"] == 10485760
    assert summary["duration_seconds"] == 125.4


def test_probe_summary_handles_legacy_audio_only():
    metadata = {
        "format": {"duration": "60.0", "size": "480000"},
        "streams": [
            {
                "index": 0,
                "codec_type": "audio",
                "codec_name": "opus",
                "duration": "60.0",
            }
        ],
    }
    summary = video_processing._probe_summary(metadata)
    assert summary["has_video"] is False
    assert summary["has_audio"] is True
    assert summary["width"] is None
    assert summary["height"] is None
    assert summary["size_bytes"] == 480000


def test_finalize_recording_stores_video_and_audio_metadata_with_remux_fallback(monkeypatch):
    async def _test():
        teacher = await _user("Teacher")
        learner = await _user("Learner")
        ls = await _session(teacher, learner)

        gridfs = _GridFS()
        upload_id = "test_upload_123"

        # Upload 2 chunks with EBML WebM header
        chunk0 = b"\x1a\x45\xdf\xa3" + b"\x00" * 4096
        chunk1 = b"\x00" * 8192
        await gridfs.upload_from_stream(
            "chunk_0.bin",
            chunk0,
            metadata={
                "kind": "recording_chunk",
                "session_id": str(ls.id),
                "upload_id": upload_id,
                "chunk_index": 0,
                "contentType": "video/webm",
            },
        )
        await gridfs.upload_from_stream(
            "chunk_1.bin",
            chunk1,
            metadata={
                "kind": "recording_chunk",
                "session_id": str(ls.id),
                "upload_id": upload_id,
                "chunk_index": 1,
                "contentType": "video/webm",
            },
        )

        # Mock probe to return valid video+audio probe summary
        async def _mock_probe(path):
            return {
                "has_video": True,
                "has_audio": True,
                "width": 1280,
                "height": 720,
                "size_bytes": len(chunk0) + len(chunk1),
                "duration_seconds": 20.0,
                "streams": [],
            }

        # Mock remux to simulate fallback when ffmpeg fails
        async def _mock_remux_fail(inp, outp):
            return False

        monkeypatch.setattr(video_processing, "_probe_recording_path", _mock_probe)
        monkeypatch.setattr(video_processing, "_remux_seekable", _mock_remux_fail)

        result = await video_processing.finalize_recording(
            str(ls.id),
            upload_id=upload_id,
            bucket=gridfs,
        )

        assert result["recording_file_id"] is not None
        assert result["recording_has_video"] is True
        assert result["recording_has_audio"] is True
        assert result["recording_width"] == 1280
        assert result["recording_height"] == 720
        assert result["recording_duration_seconds"] == 20
        assert result["recording_size_bytes"] == len(chunk0) + len(chunk1)

        refreshed = await LiveSession.get(ls.id)
        assert refreshed.recording_file_id == result["recording_file_id"]
        assert refreshed.recording_has_video is True
        assert refreshed.recording_has_audio is True
        assert refreshed.recording_width == 1280
        assert refreshed.recording_height == 720
        assert refreshed.recording_size_bytes == len(chunk0) + len(chunk1)

    run(_test())


def test_http_range_requests_return_206_partial_content(monkeypatch):
    async def _test():
        teacher = await _user("TeacherRange")
        learner = await _user("LearnerRange")
        ls = await _session(teacher, learner)

        gridfs = _GridFS()
        video_payload = b"HEADER_12345" + b"A" * 1000 + b"TAIL_98765"
        file_id = await gridfs.upload_from_stream(
            "final_recording.webm",
            video_payload,
            metadata={"contentType": "video/webm", "session_id": str(ls.id)},
        )
        ls.recording_file_id = str(file_id)
        ls.recording_has_video = True
        ls.recording_has_audio = True
        ls.recording_width = 1280
        ls.recording_height = 720
        ls.recording_size_bytes = len(video_payload)
        await ls.save()

        monkeypatch.setattr(live_sessions_route, "get_gridfs_bucket", lambda: gridfs)

        token = create_access_token(str(teacher.id))

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Range request for first 100 bytes via header
            res1 = await client.get(
                f"/api/live-sessions/{ls.id}/recording",
                headers={"Authorization": f"Bearer {token}", "Range": "bytes=0-99"},
            )
            assert res1.status_code == 206
            assert res1.headers.get("Accept-Ranges") == "bytes"
            assert res1.headers.get("Content-Range") == f"bytes 0-99/{len(video_payload)}"
            assert res1.headers.get("Content-Length") == "100"
            assert res1.content == video_payload[0:100]

            # 2. Range request via query token (for <video src="...">)
            res2 = await client.get(
                f"/api/live-sessions/{ls.id}/recording?token={token}",
                headers={"Range": "bytes=10-25"},
            )
            assert res2.status_code == 206
            assert res2.headers.get("Content-Range") == f"bytes 10-25/{len(video_payload)}"
            assert res2.headers.get("Content-Length") == "16"
            assert res2.content == video_payload[10:26]

            # 3. Download parameter returns Content-Disposition: attachment
            res3 = await client.get(
                f"/api/live-sessions/{ls.id}/recording?download=true&token={token}"
            )
            assert res3.status_code == 200
            assert "attachment" in res3.headers.get("Content-Disposition", "")
            assert f"SkillSphere_Recording_{ls.id}.webm" in res3.headers.get("Content-Disposition", "")
            assert len(res3.content) == len(video_payload)

    run(_test())


def test_chunk_upload_enforces_size_caps(monkeypatch):
    async def _test():
        teacher = await _user("TeacherCap")
        learner = await _user("LearnerCap")
        ls = await _session(teacher, learner)

        gridfs = _GridFS()
        monkeypatch.setattr(live_sessions_route, "get_gridfs_bucket", lambda: gridfs)

        token = create_access_token(str(teacher.id))
        transport = httpx.ASGITransport(app=app)

        # 1. Chunk exceeding max chunk bytes (mock setting to 1000 bytes)
        monkeypatch.setattr(settings, "recording_chunk_max_bytes", 1000)

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            big_chunk = b"\x1a\x45\xdf\xa3" + b"X" * 1500
            res = await client.post(
                f"/api/live-sessions/{ls.id}/recording/chunk",
                headers={"Authorization": f"Bearer {token}"},
                data={"upload_id": "cap_upload_1", "chunk_index": "0"},
                files={"file": ("chunk0.bin", big_chunk, "video/webm")},
            )
            assert res.status_code == 413
            assert "exceeds" in res.json()["detail"].lower()

        # 2. Total session size exceeding max_bytes (mock setting to 3000 bytes)
        monkeypatch.setattr(settings, "recording_chunk_max_bytes", 2000)
        monkeypatch.setattr(settings, "recording_max_bytes", 3000)

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Chunk 0: 1800 bytes -> ok
            chunk0 = b"\x1a\x45\xdf\xa3" + b"A" * 1796
            res0 = await client.post(
                f"/api/live-sessions/{ls.id}/recording/chunk",
                headers={"Authorization": f"Bearer {token}"},
                data={"upload_id": "cap_upload_2", "chunk_index": "0"},
                files={"file": ("chunk0.bin", chunk0, "video/webm")},
            )
            assert res0.status_code == 200

            # Chunk 1: 1800 bytes -> total would be 3600 > 3000 -> 413
            chunk1 = b"B" * 1800
            res1 = await client.post(
                f"/api/live-sessions/{ls.id}/recording/chunk",
                headers={"Authorization": f"Bearer {token}"},
                data={"upload_id": "cap_upload_2", "chunk_index": "1"},
                files={"file": ("chunk1.bin", chunk1, "video/webm")},
            )
            assert res1.status_code == 413
            assert "maximum allowed limit" in res1.json()["detail"].lower()

    run(_test())


def test_purge_expired_recordings_honors_retention():
    async def _test():
        teacher = await _user("TeacherRet")
        learner = await _user("LearnerRet")

        gridfs = _GridFS()

        # Session 1: ended 40 days ago (expired with retention=30)
        ls1 = await _session(teacher, learner)
        fid1 = await gridfs.upload_from_stream("rec1.webm", b"REC_EXPIRED", metadata={})
        ls1.recording_file_id = str(fid1)
        ls1.recording_size_bytes = 1000
        ls1.ended_at = datetime.utcnow() - timedelta(days=40)
        await ls1.save()

        # Session 2: ended 5 days ago (active with retention=30)
        ls2 = await _session(teacher, learner)
        fid2 = await gridfs.upload_from_stream("rec2.webm", b"REC_ACTIVE", metadata={})
        ls2.recording_file_id = str(fid2)
        ls2.recording_size_bytes = 2000
        ls2.ended_at = datetime.utcnow() - timedelta(days=5)
        await ls2.save()

        # Run purge with 30 days retention
        purged = await video_processing.purge_expired_recordings(retention_days=30, bucket=gridfs)
        assert purged >= 1

        refreshed1 = await LiveSession.get(ls1.id)
        assert refreshed1.recording_file_id is None
        assert ObjectId(fid1) not in gridfs.files

        refreshed2 = await LiveSession.get(ls2.id)
        assert refreshed2.recording_file_id == str(fid2)
        assert ObjectId(fid2) in gridfs.files

        # When retention_days=0, keep forever (purged == 0)
        purged_zero = await video_processing.purge_expired_recordings(retention_days=0, bucket=gridfs)
        assert purged_zero == 0

    run(_test())
