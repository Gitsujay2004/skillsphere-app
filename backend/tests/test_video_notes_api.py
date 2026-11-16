"""API tests for the stored Session Notes PDF aliases.

``GET/POST /api/live-sessions/{id}/video-notes/pdf`` are download-only aliases
for ``GET /api/live-sessions/{id}/notes/pdf``. No transcription, AI, FFmpeg or
on-request PDF rendering runs here: the PDF is streamed straight from GridFS.

Run from the backend directory:

    venv\\Scripts\\python.exe -m pytest tests/test_video_notes_api.py -v
"""
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from bson import ObjectId

from app.main import app
from app.core.security import get_current_user
from app.routes import live_sessions as live_routes

from .conftest import run

ENDPOINT = "/api/live-sessions/{session_id}/video-notes/pdf"
PDF_BYTES = b"%PDF-1.4\n" + (b"stored-pdf-body " * 40)


class _FakeGridOut:
    def __init__(self, data: bytes):
        self._data = data
        self._pos = 0
        self.length = len(data)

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
        self.file_id = ObjectId()
        self.files = {self.file_id: PDF_BYTES}

    async def open_download_stream(self, file_id: ObjectId) -> _FakeGridOut:
        if file_id not in self.files:
            raise FileNotFoundError(file_id)
        return _FakeGridOut(self.files[file_id])


@pytest.fixture(scope="session", autouse=True)
def database():
    """Override the shared DB fixture: these endpoint tests need no real MongoDB."""
    yield


def _fake_user(uid="user-teacher"):
    user = MagicMock()
    user.id = uid
    return user


def _fake_session(
    teacher_id="user-teacher",
    student_id="user-student",
    *,
    notes_status="done",
    notes_pdf_gridfs_id=None,
    notes_json=None,
):
    ls = MagicMock()
    ls.id = ObjectId("507f1f77bcf86cd799439011")
    ls.teacher_id = teacher_id
    ls.student_id = student_id
    ls.skill = "Algebra"
    ls.ended_at = datetime(2026, 11, 11, 9, 0, 0)
    ls.scheduled_time = None
    ls.notes_status = notes_status
    ls.notes_stage = None
    ls.notes_error = None
    ls.notes_json = notes_json
    ls.notes_pdf_gridfs_id = notes_pdf_gridfs_id
    ls.ai_notes = None
    return ls


def _login(user):
    app.dependency_overrides[get_current_user] = lambda: user


def _logout():
    app.dependency_overrides.pop(get_current_user, None)


async def _request(method: str, session_id="507f1f77bcf86cd799439011"):
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, ENDPOINT.format(session_id=session_id))


def test_get_alias_streams_stored_notes_pdf():
    user = _fake_user()
    bucket = _FakeGridFSBucket()
    ls = _fake_session(teacher_id=user.id, notes_pdf_gridfs_id=str(bucket.file_id))
    try:
        _login(user)
        with patch.object(live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)), \
             patch.object(live_routes, "get_gridfs_bucket", return_value=bucket):
            resp = run(_request("GET"))
    finally:
        _logout()

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content == PDF_BYTES
    disposition = resp.headers.get("content-disposition", "")
    assert "SkillSphere-Notes-Algebra-2026-11-11.pdf" in disposition
    assert "filename*=UTF-8''" in disposition


def test_post_alias_streams_the_same_stored_pdf():
    bucket = _FakeGridFSBucket()
    learner = _fake_user("user-student")
    learner.id = "user-student"
    ls = _fake_session(student_id=learner.id, notes_pdf_gridfs_id=str(bucket.file_id))
    try:
        _login(learner)
        with patch.object(live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)), \
             patch.object(live_routes, "get_gridfs_bucket", return_value=bucket):
            resp = run(_request("POST"))
    finally:
        _logout()

    assert resp.status_code == 200, resp.text
    assert resp.content == PDF_BYTES


def test_queued_notes_return_409_without_rendering():
    user = _fake_user()
    ls = _fake_session(notes_status="queued")
    try:
        _login(user)
        with patch.object(live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)):
            resp = run(_request("GET"))
    finally:
        _logout()

    assert resp.status_code == 409
    assert "still being generated" in resp.json()["detail"]


def test_failed_notes_return_500_with_reason():
    user = _fake_user()
    ls = _fake_session(notes_status="failed")
    ls.notes_error = "model unavailable"
    try:
        _login(user)
        with patch.object(live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)):
            resp = run(_request("GET"))
    finally:
        _logout()

    assert resp.status_code == 500
    assert "model unavailable" in resp.json()["detail"]


def test_missing_stored_pdf_returns_409():
    user = _fake_user()
    ls = _fake_session(notes_status="not_started")
    try:
        _login(user)
        with patch.object(live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)):
            resp = run(_request("GET"))
    finally:
        _logout()

    assert resp.status_code == 409
    assert "not available" in resp.json()["detail"]


def test_invalid_stored_pdf_reference_returns_500():
    user = _fake_user()
    ls = _fake_session(notes_pdf_gridfs_id=str(ObjectId()))
    bucket = _FakeGridFSBucket()
    try:
        _login(user)
        with patch.object(live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)), \
             patch.object(live_routes, "get_gridfs_bucket", return_value=bucket):
            resp = run(_request("GET"))
    finally:
        _logout()

    assert resp.status_code == 500
    assert "unavailable" in resp.json()["detail"]


def test_session_not_found_returns_404():
    user = _fake_user()
    try:
        _login(user)
        with patch.object(live_routes.LiveSession, "get", new=AsyncMock(return_value=None)):
            resp = run(_request("POST"))
    finally:
        _logout()

    assert resp.status_code == 404


def test_outsider_returns_403():
    user = _fake_user("user-outsider")
    ls = _fake_session(notes_pdf_gridfs_id=str(ObjectId()))
    try:
        _login(user)
        with patch.object(live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)):
            resp = run(_request("GET"))
    finally:
        _logout()

    assert resp.status_code == 403
