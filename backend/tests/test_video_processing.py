import pytest
from unittest.mock import AsyncMock, MagicMock, patch
import os
import json
import tempfile
import subprocess

from app.services import video_processing
from app.services.video_processing import (
    SessionNotFoundError,
    RecordingNotFoundError,
    GridFSFileNotFoundError,
    InvalidRecordingIdError,
    FFmpegNotFoundError,
    AudioExtractionError,
    WhisperNotAvailableError,
    AudioFileNotFoundError,
    EmptyAudioError,
    TranscriptionError,
    InvalidTranscriptError,
    VideoNotesError,
    VideoNotesPDFError,
    download_recording_to_temp,
    extract_audio_from_video,
    transcribe_audio,
    generate_video_notes,
    create_video_notes_pdf,
    cleanup_temp_file,
)


@pytest.fixture(scope="session", autouse=True)
def database():
    """Override the shared DB fixture: these unit tests need no real MongoDB."""
    yield


@pytest.fixture(autouse=True)
def _clear_whisper_cache():
    """Keep the process-wide Whisper model cache clean between tests."""
    video_processing._whisper_model_cache.clear()
    yield
    video_processing._whisper_model_cache.clear()


@pytest.mark.asyncio
async def test_download_recording_to_temp_missing_recording_file_id():
    """Test case: session exists but recording_file_id is missing."""
    mock_session = MagicMock()
    mock_session.recording_file_id = None
    
    with patch("app.services.video_processing.LiveSession.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_session
        with pytest.raises(RecordingNotFoundError):
            await download_recording_to_temp("session123")


@pytest.mark.asyncio
async def test_download_recording_to_temp_invalid_object_id():
    """Test case: recording_file_id is not a valid ObjectId."""
    mock_session = MagicMock()
    mock_session.recording_file_id = "not-a-valid-object-id"
    
    with patch("app.services.video_processing.LiveSession.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_session
        with pytest.raises(InvalidRecordingIdError):
            await download_recording_to_temp("session123")


@pytest.mark.asyncio
async def test_download_recording_to_temp_gridfs_file_not_found():
    """Test case: GridFS file not found."""
    from bson import ObjectId
    mock_session = MagicMock()
    mock_session.recording_file_id = str(ObjectId())
    
    mock_bucket = MagicMock()
    mock_bucket.open_download_stream = AsyncMock(side_effect=Exception("File not found"))
    
    with patch("app.services.video_processing.LiveSession.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_session
        with pytest.raises(GridFSFileNotFoundError):
            await download_recording_to_temp("session123", bucket=mock_bucket)


@pytest.mark.asyncio
async def test_download_recording_to_temp_successful():
    """Test case: successful GridFS download."""
    from bson import ObjectId
    mock_session = MagicMock()
    mock_session.recording_file_id = str(ObjectId())
    
    # Mock GridFS stream. Motor's open_download_stream/GridOut.read are
    # coroutines, so the mocks must be async — otherwise this test would
    # silently pass even if the service forgot to await them.
    mock_stream = MagicMock()
    mock_stream.filename = "recording.webm"
    mock_stream.content_type = "video/webm"
    mock_stream.read = AsyncMock(side_effect=[b"chunk1", b"chunk2", b""])
    mock_stream.close = MagicMock()

    mock_bucket = MagicMock()
    mock_bucket.open_download_stream = AsyncMock(return_value=mock_stream)
    
    with patch("app.services.video_processing.LiveSession.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_session
        temp_path = await download_recording_to_temp("session123", bucket=mock_bucket)
        
        # Verify temp file exists and has correct content
        assert os.path.exists(temp_path)
        assert temp_path.endswith(".webm")
        
        with open(temp_path, "rb") as f:
            content = f.read()
        assert content == b"chunk1chunk2"
        
        # Cleanup
        await cleanup_temp_file(temp_path)
        assert not os.path.exists(temp_path)
        
        # Verify stream was read in chunks
        assert mock_stream.read.call_count >= 3  # 2 chunks + empty


@pytest.mark.asyncio
async def test_cleanup_temp_file():
    """Test case: temporary file cleanup."""
    # Create a temp file
    fd, temp_path = tempfile.mkstemp(suffix=".webm", prefix="test_")
    os.close(fd)
    assert os.path.exists(temp_path)
    
    # Cleanup
    await cleanup_temp_file(temp_path)
    assert not os.path.exists(temp_path)
    
    # Cleanup non-existent file (should not crash)
    await cleanup_temp_file(temp_path)
    await cleanup_temp_file("/non/existent/file.webm")
    await cleanup_temp_file("")


@pytest.mark.asyncio
async def test_download_recording_to_temp_session_not_found():
    """Test case: session does not exist."""
    with patch("app.services.video_processing.LiveSession.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        with pytest.raises(SessionNotFoundError):
            await download_recording_to_temp("nonexistent")


@pytest.mark.asyncio
async def test_extract_audio_from_video_missing_file():
    """Test case: missing video file."""
    with pytest.raises(AudioExtractionError):
        await extract_audio_from_video("/non/existent/video.webm")


@pytest.mark.asyncio
async def test_extract_audio_from_video_ffmpeg_unavailable():
    """Test case: FFmpeg not available."""
    fd, temp_path = tempfile.mkstemp(suffix=".webm", prefix="test_")
    os.close(fd)
    try:
        with patch("app.services.video_processing.shutil.which", return_value=None):
            with pytest.raises(FFmpegNotFoundError):
                await extract_audio_from_video(temp_path)
    finally:
        os.unlink(temp_path)


@pytest.mark.asyncio
async def test_extract_audio_from_video_conversion_failure():
    """Test case: FFmpeg conversion fails."""
    fd, temp_path = tempfile.mkstemp(suffix=".webm", prefix="test_")
    os.close(fd)
    try:
        mock_process = MagicMock()
        mock_process.returncode = 1
        mock_process.stderr = b"Error: Invalid data found when processing input\n"
        
        with patch("app.services.video_processing.shutil.which", return_value="/usr/bin/ffmpeg"):
            with patch("app.services.video_processing.asyncio.to_thread", new_callable=AsyncMock) as mock_thread:
                mock_thread.return_value = mock_process
                with pytest.raises(AudioExtractionError):
                    await extract_audio_from_video(temp_path)
    finally:
        os.unlink(temp_path)


@pytest.mark.asyncio
async def test_extract_audio_from_video_successful():
    """Test case: successful audio extraction."""
    # Create a dummy video file
    fd, temp_video = tempfile.mkstemp(suffix=".webm", prefix="test_video_")
    os.write(fd, b"dummy video data")
    os.close(fd)
    
    try:
        mock_process = MagicMock()
        mock_process.returncode = 0
        mock_process.stderr = b""
        
        # Mock successful extraction - create the expected audio file
        async def mock_to_thread(*args, **kwargs):
            # The command is passed as args[0] (cmd), args[1] is stdout, args[2] stderr, args[3] check
            cmd = next((a for a in args if isinstance(a, list)), None)
            # Find audio path (last element in cmd)
            if cmd and isinstance(cmd, list):
                audio_path = cmd[-1]
                # Create a dummy audio file
                with open(audio_path, "wb") as f:
                    f.write(b"dummy wav data")
            return mock_process
        
        with patch("app.services.video_processing.shutil.which", return_value="/usr/bin/ffmpeg"):
            with patch("app.services.video_processing.asyncio.to_thread", side_effect=mock_to_thread):
                audio_path = await extract_audio_from_video(temp_video)
                # Verify audio file exists and has correct content
                assert os.path.exists(audio_path)
                assert audio_path.endswith(".wav")
                with open(audio_path, "rb") as f:
                    assert f.read() == b"dummy wav data"
                # Cleanup
                await cleanup_temp_file(audio_path)
                assert not os.path.exists(audio_path)
    finally:
        # Cleanup video file
        if os.path.exists(temp_video):
            os.unlink(temp_video)


@pytest.mark.asyncio
async def test_extract_audio_from_video_creates_wav():
    """Test case: generated WAV exists and is not empty."""
    fd, temp_video = tempfile.mkstemp(suffix=".webm", prefix="test_video_")
    os.write(fd, b"video")
    os.close(fd)
    
    try:
        mock_process = MagicMock()
        mock_process.returncode = 0
        mock_process.stderr = b""
        
        async def mock_to_thread(*args, **kwargs):
            cmd = next((a for a in args if isinstance(a, list)), None)
            if cmd and isinstance(cmd, list):
                audio_path = cmd[-1]
                with open(audio_path, "wb") as f:
                    f.write(b"RIFF" + b"\x00" * 8 + b"WAVE")  # Minimal WAV header
            return mock_process
        
        with patch("app.services.video_processing.shutil.which", return_value="/usr/bin/ffmpeg"):
            with patch("app.services.video_processing.asyncio.to_thread", side_effect=mock_to_thread):
                audio_path = await extract_audio_from_video(temp_video)
                assert os.path.exists(audio_path)
                assert os.path.getsize(audio_path) > 0
                await cleanup_temp_file(audio_path)
    finally:
        if os.path.exists(temp_video):
            os.unlink(temp_video)


@pytest.mark.asyncio
async def test_cleanup_generated_wav():
    """Test case: cleanup of generated WAV file."""
    fd, audio_path = tempfile.mkstemp(suffix=".wav", prefix="test_audio_")
    os.close(fd)
    assert os.path.exists(audio_path)
    
    await cleanup_temp_file(audio_path)
    assert not os.path.exists(audio_path)
    
    # Should not crash on missing file
    await cleanup_temp_file(audio_path)


def _make_temp_wav(content: bytes = b"RIFF" + b"\x00" * 8 + b"WAVE") -> str:
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="test_transcribe_")
    with os.fdopen(fd, "wb") as f:
        f.write(content)
    return path


@pytest.mark.asyncio
async def test_transcribe_audio_missing_file():
    """Test case: missing WAV file."""
    with pytest.raises(AudioFileNotFoundError):
        await transcribe_audio("/non/existent/audio.wav")


@pytest.mark.asyncio
async def test_transcribe_audio_empty_file():
    """Test case: empty WAV file."""
    path = _make_temp_wav(b"")
    try:
        with pytest.raises(EmptyAudioError):
            await transcribe_audio(path)
    finally:
        os.unlink(path)


@pytest.mark.asyncio
async def test_transcribe_audio_whisper_unavailable():
    """Test case: Whisper package is not available."""
    path = _make_temp_wav()
    try:
        with patch(
            "app.services.video_processing._import_whisper",
            side_effect=WhisperNotAvailableError(
                "Whisper is not installed or not available."
            ),
        ):
            with pytest.raises(WhisperNotAvailableError):
                await transcribe_audio(path)
    finally:
        os.unlink(path)


@pytest.mark.asyncio
async def test_transcribe_audio_successful():
    """Test case: successful transcription returns trimmed text."""
    path = _make_temp_wav()
    try:
        with patch(
            "app.services.video_processing.get_whisper_model",
            return_value=MagicMock(),
        ):
            with patch(
                "app.services.video_processing._transcribe_with_model",
                return_value={"text": "  Hello world  "},
            ):
                text = await transcribe_audio(path)
        assert text == "Hello world"
    finally:
        os.unlink(path)


@pytest.mark.asyncio
async def test_transcribe_audio_empty_transcription():
    """Test case: no speech detected returns an empty string."""
    path = _make_temp_wav()
    try:
        with patch(
            "app.services.video_processing.get_whisper_model",
            return_value=MagicMock(),
        ):
            with patch(
                "app.services.video_processing._transcribe_with_model",
                return_value={"text": "   "},
            ):
                text = await transcribe_audio(path)
        assert text == ""
    finally:
        os.unlink(path)


@pytest.mark.asyncio
async def test_transcribe_audio_failure():
    """Test case: Whisper transcription raises an application error."""
    path = _make_temp_wav()
    try:
        with patch(
            "app.services.video_processing.get_whisper_model",
            return_value=MagicMock(),
        ):
            with patch(
                "app.services.video_processing._transcribe_with_model",
                side_effect=RuntimeError("boom"),
            ):
                with pytest.raises(TranscriptionError):
                    await transcribe_audio(path)
    finally:
        os.unlink(path)


@pytest.mark.asyncio
async def test_transcribe_audio_reuses_cached_model():
    """Test case: the Whisper model is loaded only once and reused."""
    path = _make_temp_wav()
    fake_whisper = MagicMock()
    fake_whisper.load_model.return_value = MagicMock()
    try:
        with patch(
            "app.services.video_processing._import_whisper",
            return_value=fake_whisper,
        ):
            with patch(
                "app.services.video_processing._transcribe_with_model",
                return_value={"text": "hi"},
            ):
                first = await transcribe_audio(path)
                second = await transcribe_audio(path)

        assert first == "hi"
        assert second == "hi"
        assert fake_whisper.load_model.call_count == 1
    finally:
        os.unlink(path)


def _notes_payload(**overrides) -> dict:
    payload = {
        "title": "Intro to Algebra",
        "summary": "The session introduced linear equations and how to balance them.",
        "key_topics": ["linear equations", "balancing"],
        "important_explanations": ["Add the same value to both sides."],
        "examples": ["x + 2 = 5"],
        "key_takeaways": ["Isolate the variable."],
        "questions": ["What about quadratics?"],
    }
    payload.update(overrides)
    return payload


@pytest.mark.asyncio
async def test_generate_video_notes_empty_transcript():
    """Test case: empty or whitespace-only transcript is rejected."""
    for transcript in ("", "   ", "\n\t ", None):
        with pytest.raises(InvalidTranscriptError):
            await generate_video_notes(transcript)


@pytest.mark.asyncio
async def test_generate_video_notes_successful():
    """Test case: successful structured notes with the predictable schema."""
    payload = _notes_payload()
    with patch(
        "app.services.video_processing._request_notes_json",
        return_value=json.dumps(payload),
    ):
        notes = await generate_video_notes("Teacher: let's solve x + 2 = 5.")

    assert set(notes) == {
        "title",
        "summary",
        "key_topics",
        "important_explanations",
        "examples",
        "key_takeaways",
        "questions",
    }
    assert notes["title"] == "Intro to Algebra"
    assert notes["key_topics"] == ["linear equations", "balancing"]
    assert notes["examples"] == ["x + 2 = 5"]


@pytest.mark.asyncio
async def test_generate_video_notes_parses_markdown_fences():
    """Test case: JSON wrapped in markdown fences is parsed safely."""
    payload = _notes_payload(title="Fenced Title")
    fenced = "```json\n" + json.dumps(payload) + "\n```"
    with patch(
        "app.services.video_processing._request_notes_json",
        return_value=fenced,
    ):
        notes = await generate_video_notes("Some transcript content.")
    assert notes["title"] == "Fenced Title"


@pytest.mark.asyncio
async def test_generate_video_notes_malformed_response():
    """Test case: malformed Gemini output raises an application error."""
    with patch(
        "app.services.video_processing._request_notes_json",
        return_value="Sure! I cannot produce JSON here.",
    ):
        with pytest.raises(VideoNotesError):
            await generate_video_notes("Some transcript content.")


@pytest.mark.asyncio
async def test_generate_video_notes_empty_response():
    """Test case: empty Gemini output raises an application error."""
    with patch(
        "app.services.video_processing._request_notes_json",
        return_value="",
    ):
        with pytest.raises(VideoNotesError):
            await generate_video_notes("Some transcript content.")


@pytest.mark.asyncio
async def test_generate_video_notes_gemini_quota_error():
    """Test case: Gemini API/quota failure surfaces as an application error."""
    with patch(
        "app.services.video_processing._gemini_generate",
        side_effect=Exception("429 RESOURCE_EXHAUSTED: quota exceeded"),
    ) as mock_gemini:
        with pytest.raises(VideoNotesError) as exc_info:
            await generate_video_notes("Teacher explains equations.")

    assert mock_gemini.called
    # Sensitive API details must not leak into the application error message.
    assert "RESOURCE_EXHAUSTED" not in str(exc_info.value)
    assert "quota" not in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_generate_video_notes_long_transcript_processes_all_chunks(monkeypatch):
    """Test case: long transcripts are chunked and every chunk is processed."""
    monkeypatch.setattr(video_processing, "_VIDEO_NOTES_MAX_CHARS", 80)
    long_text = " ".join(
        f"Topic {i} covers concept number {i} in detail." for i in range(40)
    )

    calls = []

    def fake_request(prompt):
        calls.append(prompt)
        idx = len(calls)
        return json.dumps(
            _notes_payload(
                title=f"Part {idx}",
                summary=f"Summary {idx}",
                key_topics=[f"topic-{idx}"],
                key_takeaways=[f"takeaway-{idx}"],
            )
        )

    with patch(
        "app.services.video_processing._request_notes_json",
        side_effect=fake_request,
    ):
        notes = await generate_video_notes(long_text)

    assert len(calls) >= 2
    for idx in range(1, len(calls) + 1):
        assert f"topic-{idx}" in notes["key_topics"]
    assert notes["title"] == "Part 1"
    assert "Summary 2" in notes["summary"]


@pytest.mark.asyncio
async def test_generate_video_notes_unsupported_sections_not_fabricated():
    """Test case: unsupported sections become [] / 'Not mentioned in transcript'."""
    payload = {"key_topics": ["only topic"]}
    with patch(
        "app.services.video_processing._request_notes_json",
        return_value=json.dumps(payload),
    ):
        notes = await generate_video_notes("A short transcript.")

    assert notes["title"] == "Not mentioned in transcript"
    assert notes["summary"] == "Not mentioned in transcript"
    assert notes["key_topics"] == ["only topic"]
    assert notes["examples"] == []
    assert notes["important_explanations"] == []
    assert notes["key_takeaways"] == []
    assert notes["questions"] == []


def _read_pdf(path):
    """Return (full_text, page_count) for a generated PDF."""
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        text = "\n".join((page.extract_text() or "") for page in pdf.pages)
        return text, len(pdf.pages)


@pytest.mark.asyncio
async def test_create_video_notes_pdf_successful():
    """Test case: successful PDF generation returns a real PDF path."""
    notes = _notes_payload()
    pdf_path = await create_video_notes_pdf(notes)
    try:
        assert os.path.isfile(pdf_path)
        assert pdf_path.endswith(".pdf")
        assert os.path.getsize(pdf_path) > 0
        with open(pdf_path, "rb") as f:
            assert f.read(4) == b"%PDF"
    finally:
        await cleanup_temp_file(pdf_path)
        assert not os.path.exists(pdf_path)


@pytest.mark.asyncio
async def test_create_video_notes_pdf_contains_sections_and_content():
    """Test case: required sections and note content appear in the PDF."""
    notes = _notes_payload()
    pdf_path = await create_video_notes_pdf(notes)
    try:
        text, _ = _read_pdf(pdf_path)
        assert "Intro to Algebra" in text
        assert "Key Topics Discussed" in text
        assert "linear equations" in text
        assert "Important Explanations" in text
        assert "Add the same value to both sides." in text
        assert "Examples" in text
        assert "x + 2 = 5" in text
        assert "Key Takeaways" in text
        assert "Questions & Follow-up Topics" in text
        assert "What about quadratics?" in text
    finally:
        await cleanup_temp_file(pdf_path)


@pytest.mark.asyncio
async def test_create_video_notes_pdf_invalid_notes():
    """Test case: non-dict notes are rejected without crashing."""
    for bad in (None, "not notes", ["a", "b"], 123):
        with pytest.raises(VideoNotesPDFError):
            await create_video_notes_pdf(bad)


@pytest.mark.asyncio
async def test_create_video_notes_pdf_malformed_fields():
    """Test case: malformed/missing fields still yield a valid PDF."""
    notes = {
        "title": 12345,
        "summary": None,
        "key_topics": "not a list",
        "important_explanations": [None, "", "  ", 42],
        "examples": None,
        "key_takeaways": ["keep going"],
        "questions": [{"q": "what?"}],
    }
    pdf_path = await create_video_notes_pdf(notes)
    try:
        assert os.path.getsize(pdf_path) > 0
        with open(pdf_path, "rb") as f:
            assert f.read(4) == b"%PDF"
    finally:
        await cleanup_temp_file(pdf_path)


@pytest.mark.asyncio
async def test_create_video_notes_pdf_empty_optional_sections():
    """Test case: empty optional sections are omitted from the PDF."""
    notes = {
        "title": "Minimal Notes",
        "summary": "Only a summary is available.",
        "key_topics": [],
        "important_explanations": [],
        "examples": [],
        "key_takeaways": [],
        "questions": [],
    }
    pdf_path = await create_video_notes_pdf(notes)
    try:
        text, _ = _read_pdf(pdf_path)
        assert "Minimal Notes" in text
        assert "Only a summary is available." in text
        assert "Examples" not in text
        assert "Key Takeaways" not in text
        assert "Questions & Follow-up Topics" not in text
    finally:
        await cleanup_temp_file(pdf_path)


@pytest.mark.asyncio
async def test_create_video_notes_pdf_long_text_multipage():
    """Test case: long text wraps and produces a multi-page PDF."""
    notes = _notes_payload(
        title="A Very Long Session",
        summary="This is a long summary line that should wrap across the page. " * 60,
        key_topics=[f"Topic number {i} with some descriptive text" for i in range(60)],
    )
    pdf_path = await create_video_notes_pdf(notes)
    try:
        text, page_count = _read_pdf(pdf_path)
        assert page_count >= 2
        assert "A Very Long Session" in text
    finally:
        await cleanup_temp_file(pdf_path)


@pytest.mark.asyncio
async def test_create_video_notes_pdf_unicode_safe():
    """Test case: Unicode punctuation is rendered safely without crashing."""
    notes = _notes_payload(
        title="Chapter \u201cBasics\u201d \u2014 Math",
        summary="Use x \u2212 y \u2026 and caf\u00e9 examples.",
        key_topics=["p\u2013n junctions", "r\u00e9sum\u00e9 review", "emoji \U0001F600"],
    )
    pdf_path = await create_video_notes_pdf(notes)
    try:
        assert os.path.getsize(pdf_path) > 0
        text, _ = _read_pdf(pdf_path)
        assert "Basics" in text
        assert "caf" in text
    finally:
        await cleanup_temp_file(pdf_path)
