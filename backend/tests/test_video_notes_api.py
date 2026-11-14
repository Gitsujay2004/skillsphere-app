"""API tests for the Stage 6 Video-to-PDF endpoint.

The endpoint orchestrates the existing pipeline
(GridFS download -> FFmpeg extraction -> Whisper transcription -> Gemini notes
-> PDF generation). Every pipeline stage is mocked here: no Whisper model,
FFmpeg process, MongoDB GridFS operation, or Gemini request runs.

Run from the backend directory:

    venv\\Scripts\\python.exe -m pytest tests/test_video_notes_api.py -v
"""
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.main import app
from app.core.security import get_current_user
from app.routes import live_sessions as live_routes
from app.services import video_processing

from .conftest import run

ENDPOINT = "/api/live-sessions/{session_id}/video-notes/pdf"
NOTES = {
    "title": "Intro to Algebra",
    "summary": "We solved linear equations.",
    "key_topics": ["linear equations"],
    "important_explanations": ["Balance both sides."],
    "examples": ["x + 2 = 5"],
    "key_takeaways": ["Isolate the variable."],
    "questions": [],
}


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
    recording_file_id="507f1f77bcf86cd799439011",
    skill="Algebra",
):
    ls = MagicMock()
    ls.teacher_id = teacher_id
    ls.student_id = student_id
    ls.recording_file_id = recording_file_id
    ls.skill = skill
    return ls


def _login(user):
    app.dependency_overrides[get_current_user] = lambda: user


def _logout():
    app.dependency_overrides.pop(get_current_user, None)


def _temp_file(suffix, content=b"data"):
    fd, path = tempfile.mkstemp(suffix=suffix, prefix="test_video_notes_")
    with os.fdopen(fd, "wb") as f:
        f.write(content)
    return path


async def _post(session_id="sess-1"):
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.post(ENDPOINT.format(session_id=session_id))


# ──────────────────────────────────────────────────────────────────────
# Success — content type, filename, body, and cleanup
# ──────────────────────────────────────────────────────────────────────
def test_successful_video_notes_pdf_download():
    user = _fake_user()
    ls = _fake_session(teacher_id=user.id)
    video_path = _temp_file(".webm", b"video")
    audio_path = _temp_file(".wav", b"audio")
    pdf_path = _temp_file(".pdf", b"%PDF-1.4 test pdf body")
    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)
        ), patch.object(
            video_processing, "download_recording_to_temp",
            new=AsyncMock(return_value=video_path),
        ), patch.object(
            video_processing, "extract_audio_from_video",
            new=AsyncMock(return_value=audio_path),
        ), patch.object(
            video_processing, "transcribe_audio",
            new=AsyncMock(return_value="Teacher: x plus two equals five."),
        ), patch.object(
            video_processing, "generate_video_notes",
            new=AsyncMock(return_value=NOTES),
        ), patch.object(
            video_processing, "create_video_notes_pdf",
            new=AsyncMock(return_value=pdf_path),
        ):
            resp = run(_post())
    finally:
        _logout()

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/pdf")
    assert "Algebra_video_notes.pdf" in resp.headers.get("content-disposition", "")
    assert resp.content.startswith(b"%PDF")

    # Temporary WebM/WAV removed immediately; PDF removed after the response.
    assert not os.path.exists(video_path)
    assert not os.path.exists(audio_path)
    assert not os.path.exists(pdf_path)


# ──────────────────────────────────────────────────────────────────────
# Nonexistent session
# ──────────────────────────────────────────────────────────────────────
def test_nonexistent_session_returns_404():
    user = _fake_user()
    download = AsyncMock()
    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=None)
        ), patch.object(
            video_processing, "download_recording_to_temp", new=download
        ):
            resp = run(_post())
    finally:
        _logout()

    assert resp.status_code == 404
    download.assert_not_awaited()


# ──────────────────────────────────────────────────────────────────────
# Session without a recording
# ──────────────────────────────────────────────────────────────────────
def test_session_without_recording_returns_404():
    user = _fake_user()
    ls = _fake_session(teacher_id=user.id, recording_file_id=None)
    download = AsyncMock()
    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)
        ), patch.object(
            video_processing, "download_recording_to_temp", new=download
        ):
            resp = run(_post())
    finally:
        _logout()

    assert resp.status_code == 404
    assert "recording" in resp.json()["detail"].lower()
    download.assert_not_awaited()


# ──────────────────────────────────────────────────────────────────────
# Forbidden — user is not a participant
# ──────────────────────────────────────────────────────────────────────
def test_non_participant_returns_403():
    user = _fake_user(uid="outsider")
    ls = _fake_session(teacher_id="user-teacher", student_id="user-student")
    download = AsyncMock()
    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)
        ), patch.object(
            video_processing, "download_recording_to_temp", new=download
        ):
            resp = run(_post())
    finally:
        _logout()

    assert resp.status_code == 403
    download.assert_not_awaited()


# ──────────────────────────────────────────────────────────────────────
# Processing-stage failure cleans up temp video/audio and is safe
# ──────────────────────────────────────────────────────────────────────
def test_stage_failure_cleans_temp_video_and_audio():
    user = _fake_user()
    ls = _fake_session(teacher_id=user.id)
    video_path = _temp_file(".webm", b"video")
    audio_path = _temp_file(".wav", b"audio")
    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)
        ), patch.object(
            video_processing, "download_recording_to_temp",
            new=AsyncMock(return_value=video_path),
        ), patch.object(
            video_processing, "extract_audio_from_video",
            new=AsyncMock(return_value=audio_path),
        ), patch.object(
            video_processing, "transcribe_audio",
            new=AsyncMock(
                side_effect=video_processing.TranscriptionError("boom")
            ),
        ):
            resp = run(_post())
    finally:
        _logout()

    assert resp.status_code == 500
    assert "Transcription failed" in resp.json()["detail"]
    assert not os.path.exists(video_path)
    assert not os.path.exists(audio_path)


def test_ffmpeg_unavailable_returns_503_and_cleans_video():
    user = _fake_user()
    ls = _fake_session(teacher_id=user.id)
    video_path = _temp_file(".webm", b"video")
    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)
        ), patch.object(
            video_processing, "download_recording_to_temp",
            new=AsyncMock(return_value=video_path),
        ), patch.object(
            video_processing, "extract_audio_from_video",
            new=AsyncMock(
                side_effect=video_processing.FFmpegNotFoundError("no ffmpeg")
            ),
        ):
            resp = run(_post())
    finally:
        _logout()

    assert resp.status_code == 503
    assert not os.path.exists(video_path)


def test_empty_transcript_returns_422_without_notes_call():
    user = _fake_user()
    ls = _fake_session(teacher_id=user.id)
    video_path = _temp_file(".webm", b"video")
    audio_path = _temp_file(".wav", b"audio")
    generate = AsyncMock()
    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)
        ), patch.object(
            video_processing, "download_recording_to_temp",
            new=AsyncMock(return_value=video_path),
        ), patch.object(
            video_processing, "extract_audio_from_video",
            new=AsyncMock(return_value=audio_path),
        ), patch.object(
            video_processing, "transcribe_audio",
            new=AsyncMock(return_value="   "),
        ), patch.object(
            video_processing, "generate_video_notes", new=generate
        ):
            resp = run(_post())
    finally:
        _logout()

    assert resp.status_code == 422
    generate.assert_not_awaited()


def test_ai_unavailable_returns_503():
    user = _fake_user()
    ls = _fake_session(teacher_id=user.id)
    video_path = _temp_file(".webm", b"video")
    audio_path = _temp_file(".wav", b"audio")
    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)
        ), patch.object(
            video_processing, "download_recording_to_temp",
            new=AsyncMock(return_value=video_path),
        ), patch.object(
            video_processing, "extract_audio_from_video",
            new=AsyncMock(return_value=audio_path),
        ), patch.object(
            video_processing, "transcribe_audio",
            new=AsyncMock(return_value="some transcript"),
        ), patch.object(
            video_processing, "generate_video_notes",
            new=AsyncMock(side_effect=video_processing.VideoNotesError("down")),
        ):
            resp = run(_post())
    finally:
        _logout()

    assert resp.status_code == 503
    assert not os.path.exists(video_path)
    assert not os.path.exists(audio_path)


# ──────────────────────────────────────────────────────────────────────
# PDF cleanup happens after the file response is sent
# ──────────────────────────────────────────────────────────────────────
def test_pdf_cleanup_after_response():
    user = _fake_user()
    ls = _fake_session(teacher_id=user.id)
    video_path = _temp_file(".webm", b"video")
    audio_path = _temp_file(".wav", b"audio")
    pdf_path = _temp_file(".pdf", b"%PDF-1.4 body")
    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)
        ), patch.object(
            video_processing, "download_recording_to_temp",
            new=AsyncMock(return_value=video_path),
        ), patch.object(
            video_processing, "extract_audio_from_video",
            new=AsyncMock(return_value=audio_path),
        ), patch.object(
            video_processing, "transcribe_audio",
            new=AsyncMock(return_value="transcript"),
        ), patch.object(
            video_processing, "generate_video_notes",
            new=AsyncMock(return_value=NOTES),
        ), patch.object(
            video_processing, "create_video_notes_pdf",
            new=AsyncMock(return_value=pdf_path),
        ):
            resp = run(_post())
            # The response was fully sent and the background cleanup already ran.
            assert resp.status_code == 200
            assert os.path.exists(pdf_path) is False
    finally:
        _logout()


# ──────────────────────────────────────────────────────────────────────
# Correct pipeline execution order
# ──────────────────────────────────────────────────────────────────────
def test_pipeline_execution_order():
    user = _fake_user()
    ls = _fake_session(teacher_id=user.id)
    video_path = _temp_file(".webm", b"video")
    audio_path = _temp_file(".wav", b"audio")
    pdf_path = _temp_file(".pdf", b"%PDF-1.4 body")
    order = []

    async def _download(session_id):
        order.append("download")
        return video_path

    async def _extract(path):
        order.append("extract")
        return audio_path

    async def _transcribe(path):
        order.append("transcribe")
        return "transcript"

    async def _notes(transcript):
        order.append("notes")
        return NOTES

    async def _pdf(notes):
        order.append("pdf")
        return pdf_path

    try:
        _login(user)
        with patch.object(
            live_routes.LiveSession, "get", new=AsyncMock(return_value=ls)
        ), patch.object(
            video_processing, "download_recording_to_temp", new=_download
        ), patch.object(
            video_processing, "extract_audio_from_video", new=_extract
        ), patch.object(
            video_processing, "transcribe_audio", new=_transcribe
        ), patch.object(
            video_processing, "generate_video_notes", new=_notes
        ), patch.object(
            video_processing, "create_video_notes_pdf", new=_pdf
        ):
            resp = run(_post())
    finally:
        _logout()

    assert resp.status_code == 200
    assert order == ["download", "extract", "transcribe", "notes", "pdf"]
