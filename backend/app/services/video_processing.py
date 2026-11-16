import os
import re
import json
import tempfile
import logging
import shutil
import subprocess
import asyncio
import inspect
import threading
from datetime import datetime
from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId
from motor.motor_asyncio import AsyncIOMotorGridFSBucket

from app.core.config import settings
from app.core.database import get_gridfs_bucket
from app.models.live_session import LiveSession

logger = logging.getLogger(__name__)

ALLOWED_VIDEO_CONTENT_TYPES = {
    "video/webm",
    "video/mp4",
    "video/ogg",
    "video/quicktime",
    "video/x-matroska",
    "video/webm;codecs=vp8,opus",
    "video/webm;codecs=vp9,opus",
}
ALLOWED_EXTENSIONS = {".webm", ".mp4", ".ogg", ".ogv", ".mov", ".mkv"}


class VideoProcessingError(Exception):
    """Base exception for video processing errors."""
    pass


class SessionNotFoundError(VideoProcessingError):
    """Raised when LiveSession is not found."""
    pass


class RecordingNotFoundError(VideoProcessingError):
    """Raised when recording_file_id is missing."""
    pass


class GridFSFileNotFoundError(VideoProcessingError):
    """Raised when GridFS file is not found."""
    pass


class InvalidRecordingIdError(VideoProcessingError):
    """Raised when recording_file_id is not a valid ObjectId."""
    pass


class FFmpegNotFoundError(VideoProcessingError):
    """Raised when FFmpeg is not installed or not available in PATH."""
    pass


class AudioExtractionError(VideoProcessingError):
    """Raised when audio extraction from video fails."""
    pass


class WhisperNotAvailableError(VideoProcessingError):
    """Raised when the Whisper package is not installed or not importable."""
    pass


class AudioFileNotFoundError(VideoProcessingError):
    """Raised when the audio file for transcription is missing or not a file."""
    pass


class EmptyAudioError(VideoProcessingError):
    """Raised when the audio file for transcription is empty."""
    pass


class TranscriptionError(VideoProcessingError):
    """Raised when Whisper fails to load a model or transcribe audio."""
    pass


class InvalidTranscriptError(VideoProcessingError):
    """Raised when the transcript is missing or empty."""
    pass


class VideoNotesError(VideoProcessingError):
    """Raised when structured session notes cannot be generated."""
    pass


class VideoNotesPDFError(VideoProcessingError):
    """Raised when a PDF cannot be generated from the video notes."""
    pass


def _guess_extension(filename: Optional[str], content_type: Optional[str]) -> str:
    if filename:
        ext = os.path.splitext(filename.lower())[1]
        if ext in ALLOWED_EXTENSIONS:
            return ext
    if content_type:
        ct = content_type.split(";")[0].strip().lower()
        if ct in ("video/mp4", "audio/mp4"):
            return ".mp4"
        if ct in ("video/ogg", "video/ogv", "audio/ogg"):
            return ".ogg"
        if ct == "video/quicktime":
            return ".mov"
        if ct == "video/x-matroska":
            return ".mkv"
        if ct.startswith("video/webm") or ct.startswith("audio/webm"):
            return ".webm"
    return ".webm"


def _find_ffmpeg() -> str:
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        raise FFmpegNotFoundError("FFmpeg is not installed or not available in PATH.")
    return ffmpeg_path


def _find_ffprobe() -> str:
    ffprobe_path = shutil.which("ffprobe")
    if not ffprobe_path:
        raise FFmpegNotFoundError("ffprobe is not installed or not available in PATH.")
    return ffprobe_path


async def download_recording_to_temp(live_session_id: str, bucket: Optional[AsyncIOMotorGridFSBucket] = None) -> str:
    """
    Download a recorded Live Session video from MongoDB GridFS to a temporary .webm file.
    
    Behavior:
    - Find the LiveSession by ID.
    - Read recording_file_id.
    - If session does not exist, raise SessionNotFoundError.
    - If recording_file_id is missing, raise RecordingNotFoundError.
    - Convert the stored string ID to MongoDB ObjectId safely.
    - Use the existing GridFS bucket (or provided one).
    - Use open_download_stream(ObjectId(...)).
    - Stream the file to a temporary .webm file (do NOT load entire recording into RAM).
    - Return the temporary file path.
    """
    if bucket is None:
        bucket = get_gridfs_bucket()

    ls = await LiveSession.get(live_session_id)
    if not ls:
        raise SessionNotFoundError(f"LiveSession not found: {live_session_id}")

    if not ls.recording_file_id:
        raise RecordingNotFoundError(f"No recording_file_id for LiveSession: {live_session_id}")

    try:
        file_id = ObjectId(ls.recording_file_id)
    except (InvalidId, TypeError, ValueError) as exc:
        raise InvalidRecordingIdError(f"Invalid recording_file_id: {ls.recording_file_id}") from exc

    try:
        # Open download stream - this streams chunks from GridFS.
        # Motor's AsyncIOMotorGridFSBucket.open_download_stream is a coroutine
        # and must be awaited; otherwise the stream is a bare coroutine object.
        gridfs_stream = await bucket.open_download_stream(file_id)
    except Exception as exc:
        # GridFS raises if file not found
        raise GridFSFileNotFoundError(f"GridFS file not found for file_id: {ls.recording_file_id}") from exc

    # Determine extension from GridFS file metadata if available
    try:
        # Some GridFS implementations allow getting file info; Motor's open_download_stream
        # gives us access to filename/content_type via the stream in some cases
        filename = getattr(gridfs_stream, "filename", None)
        content_type = getattr(gridfs_stream, "content_type", None)
        # Try to get from metadata if present
        if not content_type and hasattr(gridfs_stream, "metadata"):
            try:
                meta = gridfs_stream.metadata
                if isinstance(meta, dict):
                    content_type = meta.get("contentType") or meta.get("content_type")
            except Exception:
                pass
    except Exception:
        filename = None
        content_type = None

    ext = _guess_extension(filename, content_type)

    # Create temporary file
    fd, temp_path = tempfile.mkstemp(suffix=ext, prefix="skillsphere_recording_")
    try:
        os.close(fd)  # Close file descriptor, we'll write in binary mode
        with open(temp_path, "wb") as out_file:
            # Stream in chunks to avoid loading entire file into RAM.
            # Motor's AsyncIOMotorGridOut.read is a coroutine and must be awaited.
            while True:
                chunk = await gridfs_stream.read(256 * 1024)  # 256KB chunks
                if not chunk:
                    break
                out_file.write(chunk)
    except Exception:
        # Cleanup on error
        try:
            os.unlink(temp_path)
        except Exception:
            pass
        raise
    finally:
        # Close GridFS stream
        try:
            if hasattr(gridfs_stream, "close"):
                gridfs_stream.close()
        except Exception:
            pass

    return temp_path


async def _run_ffprobe(path: str) -> dict:
    """Run ffprobe with a hard timeout and return the parsed JSON metadata."""
    ffprobe_path = _find_ffprobe()
    process = await asyncio.create_subprocess_exec(
        ffprobe_path,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(),
            timeout=max(1, int(getattr(settings, "ffprobe_timeout_seconds", 20) or 20)),
        )
    except asyncio.TimeoutError as exc:
        try:
            process.kill()
        except Exception:
            pass
        await process.communicate()
        raise VideoProcessingError("ffprobe timed out.") from exc

    if process.returncode != 0:
        detail = (stderr or b"").decode("utf-8", errors="replace").strip()
        raise VideoProcessingError(f"ffprobe failed: {detail[-500:] or 'unknown error'}")
    try:
        return json.loads((stdout or b"{}").decode("utf-8", errors="replace"))
    except (TypeError, ValueError) as exc:
        raise VideoProcessingError("ffprobe returned invalid JSON.") from exc


def _probe_summary(metadata: dict) -> dict:
    streams = metadata.get("streams") if isinstance(metadata, dict) else None
    streams = streams if isinstance(streams, list) else []
    audio_streams = [s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"]
    duration = None
    fmt = metadata.get("format") if isinstance(metadata, dict) else None
    if isinstance(fmt, dict):
        try:
            duration = float(fmt.get("duration"))
        except (TypeError, ValueError):
            duration = None
    if duration is None:
        for stream in streams:
            if not isinstance(stream, dict):
                continue
            try:
                stream_duration = float(stream.get("duration"))
            except (TypeError, ValueError):
                continue
            duration = max(duration or 0.0, stream_duration)
    return {
        "has_audio": bool(audio_streams),
        "duration_seconds": duration,
        "streams": [
            {
                "index": stream.get("index"),
                "codec_type": stream.get("codec_type"),
                "codec_name": stream.get("codec_name"),
                "duration": stream.get("duration"),
            }
            for stream in streams
            if isinstance(stream, dict)
        ],
    }


async def _probe_recording_path(path: str) -> dict:
    summary = _probe_summary(await _run_ffprobe(path))
    logger.info(
        "Recording probe: duration=%ss has_audio=%s streams=%s",
        summary.get("duration_seconds"),
        summary.get("has_audio"),
        summary.get("streams"),
    )
    return summary


async def _finalize_existing_recording(ls: LiveSession, *, partial: bool) -> dict:
    """Probe the already-finalized GridFS recording and update metadata."""
    if not ls.recording_file_id:
        return {
            "recording_file_id": None,
            "recording_duration_seconds": ls.recording_duration_seconds,
            "recording_has_audio": ls.recording_has_audio,
            "recording_is_partial": bool(getattr(ls, "recording_is_partial", False)),
        }

    if ls.recording_has_audio is None:
        path = None
        try:
            path = await download_recording_to_temp(str(ls.id))
            summary = await _probe_recording_path(path)
            ls.recording_has_audio = bool(summary.get("has_audio"))
            probed_duration = summary.get("duration_seconds")
            if probed_duration is not None:
                ls.recording_duration_seconds = max(0, int(round(probed_duration)))
        except Exception as exc:
            logger.warning("Session %s: recording probe failed: %s", ls.id, exc)
        finally:
            if path:
                await cleanup_temp_file(path)

    ls.recording_status = "partial" if partial else "idle"
    ls.recording_is_partial = bool(partial)
    ls.recording_upload_id = None
    ls.updated_at = datetime.utcnow()
    await ls.save()
    return {
        "recording_file_id": ls.recording_file_id,
        "recording_duration_seconds": ls.recording_duration_seconds,
        "recording_has_audio": ls.recording_has_audio,
        "recording_is_partial": ls.recording_is_partial,
    }


async def finalize_recording(
    live_session_id: str,
    *,
    upload_id: Optional[str] = None,
    partial: bool = False,
    client_duration_seconds: Optional[int] = None,
    bucket: Optional[AsyncIOMotorGridFSBucket] = None,
) -> dict:
    """Concatenate uploaded chunks into the final GridFS recording and probe it.

    Safe to call more than once: if no chunks remain but a final recording already
    exists, the existing file is simply probed (unless it was already probed).
    """
    if bucket is None:
        bucket = get_gridfs_bucket()

    ls = await LiveSession.get(live_session_id)
    if not ls:
        raise SessionNotFoundError(f"LiveSession not found: {live_session_id}")

    if client_duration_seconds is not None and client_duration_seconds > 0:
        ls.recording_duration_seconds = int(client_duration_seconds)

    upload_id = upload_id or getattr(ls, "recording_upload_id", None)
    docs: list[dict] = []
    find = getattr(bucket, "find", None)
    if upload_id and callable(find):
        cursor = find({
            "metadata.kind": "recording_chunk",
            "metadata.session_id": str(ls.id),
            "metadata.upload_id": upload_id,
        })
        result = cursor.to_list(length=None) if hasattr(cursor, "to_list") else cursor
        if inspect.isawaitable(result):
            result = await result
        docs = [doc for doc in (result or []) if isinstance(doc, dict)]

    if not docs:
        return await _finalize_existing_recording(ls, partial=partial)

    unique_chunks: dict[int, dict] = {}
    for doc in docs:
        meta = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
        try:
            index = int(meta.get("chunk_index"))
        except (TypeError, ValueError):
            continue
        previous = unique_chunks.get(index)
        if previous is None or (doc.get("uploadDate") and previous.get("uploadDate") and doc["uploadDate"] > previous["uploadDate"]):
            unique_chunks[index] = doc

    ordered = [unique_chunks[index] for index in sorted(unique_chunks)]
    if not ordered:
        return await _finalize_existing_recording(ls, partial=partial)

    first_meta = ordered[0].get("metadata") if isinstance(ordered[0].get("metadata"), dict) else {}
    content_type = first_meta.get("contentType") or first_meta.get("content_type") or "audio/webm"
    ext = _guess_extension(None, content_type)
    filename = f"recording_{ls.id}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}{ext}"

    open_upload = getattr(bucket, "open_upload_stream", None)
    if not callable(open_upload):
        raise VideoProcessingError("GridFS bucket does not support chunk concatenation.")

    grid_in = await open_upload(
        filename,
        metadata={
            "contentType": content_type,
            "session_id": str(ls.id),
            "kind": "recording",
            "upload_id": upload_id,
        },
    )
    try:
        for doc in ordered:
            stream = await bucket.open_download_stream(doc["_id"])
            try:
                while True:
                    data = await stream.read(256 * 1024)
                    if not data:
                        break
                    write_result = grid_in.write(data)
                    if inspect.isawaitable(write_result):
                        await write_result
            finally:
                close = getattr(stream, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass
        close_in = getattr(grid_in, "close", None)
        if callable(close_in):
            close_result = close_in()
            if inspect.isawaitable(close_result):
                await close_result
    except Exception:
        abort = getattr(grid_in, "abort", None)
        if callable(abort):
            try:
                abort_result = abort()
                if inspect.isawaitable(abort_result):
                    await abort_result
            except Exception:
                pass
        raise

    ls.recording_file_id = str(getattr(grid_in, "_id", None) or getattr(grid_in, "id", ""))
    if not ls.recording_file_id:
        raise VideoProcessingError("Could not determine finalized recording file id.")
    await ls.save()

    path = None
    try:
        path = await download_recording_to_temp(str(ls.id), bucket=bucket)
        summary = await _probe_recording_path(path)
        ls.recording_has_audio = bool(summary.get("has_audio"))
        probed_duration = summary.get("duration_seconds")
        if probed_duration is not None:
            ls.recording_duration_seconds = max(0, int(round(probed_duration)))
    except Exception as exc:
        logger.warning("Session %s: finalized recording probe failed: %s", ls.id, exc)
    finally:
        if path:
            await cleanup_temp_file(path)

    ls.recording_status = "partial" if partial else "idle"
    ls.recording_is_partial = bool(partial)
    ls.recording_upload_id = None
    ls.updated_at = datetime.utcnow()
    await ls.save()

    delete = getattr(bucket, "delete", None)
    if callable(delete):
        for doc in docs:
            try:
                delete_result = delete(doc["_id"])
                if inspect.isawaitable(delete_result):
                    await delete_result
            except Exception:
                logger.debug("Failed to delete recording chunk %s", doc.get("_id"))

    return {
        "recording_file_id": ls.recording_file_id,
        "recording_duration_seconds": ls.recording_duration_seconds,
        "recording_has_audio": ls.recording_has_audio,
        "recording_is_partial": ls.recording_is_partial,
    }


async def cleanup_recording_chunks(
    live_session_id: str,
    upload_id: str,
    *,
    bucket: Optional[AsyncIOMotorGridFSBucket] = None,
) -> None:
    """Remove orphaned chunk documents after a legacy full-file upload wins."""
    if bucket is None:
        bucket = get_gridfs_bucket()
    find = getattr(bucket, "find", None)
    delete = getattr(bucket, "delete", None)
    if not callable(find) or not callable(delete):
        return
    cursor = find({
        "metadata.kind": "recording_chunk",
        "metadata.session_id": str(live_session_id),
        "metadata.upload_id": str(upload_id),
    })
    result = cursor.to_list(length=None) if hasattr(cursor, "to_list") else cursor
    if inspect.isawaitable(result):
        result = await result
    for doc in result or []:
        if not isinstance(doc, dict) or "_id" not in doc:
            continue
        try:
            delete_result = delete(doc["_id"])
            if inspect.isawaitable(delete_result):
                await delete_result
        except Exception:
            logger.debug("Failed to delete recording chunk %s", doc.get("_id"))


async def extract_audio_from_video(video_path: str) -> str:
    """
    Convert the temporary recorded .webm video into a Whisper-compatible audio file.
    
    FFmpeg behavior:
    - Read the temporary video recording
    - Extract the audio track (-vn)
    - Convert audio to WAV, mono (-ac 1), 16 kHz (-ar 16000), 16-bit PCM (-c:a pcm_s16le)
    - Produce a temporary .wav file
    - Avoid loading video/audio into Python memory
    """
    # Validate video file exists and is a file
    if not video_path:
        raise AudioExtractionError("Video path is required")
    if not os.path.exists(video_path):
        raise AudioExtractionError(f"Video file not found: {video_path}")
    if not os.path.isfile(video_path):
        raise AudioExtractionError(f"Video path is not a file: {video_path}")

    # Check FFmpeg availability
    try:
        ffmpeg_path = _find_ffmpeg()
    except FFmpegNotFoundError as exc:
        raise FFmpegNotFoundError("FFmpeg is not installed or not available in PATH.") from exc

    # Create temporary audio file
    fd, audio_path = tempfile.mkstemp(suffix=".wav", prefix="skillsphere_audio_")
    os.close(fd)

    # FFmpeg command: extract mono 16kHz WAV
    cmd = [
        ffmpeg_path,
        "-y",  # overwrite output
        "-i",
        video_path,
        "-vn",  # no video
        "-ac",
        "1",  # mono
        "-ar",
        "16000",  # 16 kHz
        "-c:a",
        "pcm_s16le",  # 16-bit PCM
        audio_path,
    ]

    try:
        # Run FFmpeg (blocking) in thread pool to avoid blocking event loop
        process = await asyncio.to_thread(
            subprocess.run,
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=max(1, int(getattr(settings, "ffmpeg_timeout_seconds", 120) or 120)),
        )

        if process.returncode != 0:
            # Get error message safely (truncate to avoid huge logs)
            stderr = process.stderr.decode("utf-8", errors="replace") if process.stderr else ""
            error_msg = stderr.strip().splitlines()[-5:] if stderr.strip() else ["FFmpeg conversion failed"]
            raise AudioExtractionError(f"FFmpeg audio extraction failed: {'; '.join(error_msg)}")

        # Validate output exists and is not empty
        if not os.path.exists(audio_path) or os.path.getsize(audio_path) == 0:
            raise AudioExtractionError("FFmpeg produced no audio output")

        return audio_path
    except AudioExtractionError:
        # Cleanup on failure
        try:
            if os.path.exists(audio_path):
                os.unlink(audio_path)
        except Exception:
            pass
        raise
    except Exception as exc:
        # Cleanup on unexpected error
        try:
            if os.path.exists(audio_path):
                os.unlink(audio_path)
        except Exception:
            pass
        raise AudioExtractionError(f"Failed to extract audio: {exc}") from exc


_whisper_model_cache: dict[str, Any] = {}
_whisper_cache_lock = threading.Lock()


def _import_whisper() -> Any:
    """Import openai-whisper lazily so the module stays importable when absent."""
    try:
        import whisper  # type: ignore
    except ImportError as exc:
        raise WhisperNotAvailableError(
            "Whisper is not installed or not available."
        ) from exc
    return whisper


def get_whisper_model(model_name: str) -> Any:
    """
    Return a cached Whisper model for ``model_name``.

    The model is loaded at most once per process/model name so concurrent
    requests share the same in-memory weights instead of loading duplicates.
    """
    whisper = _import_whisper()
    with _whisper_cache_lock:
        model = _whisper_model_cache.get(model_name)
        if model is None:
            try:
                model = whisper.load_model(model_name)
            except Exception as exc:
                raise TranscriptionError("Failed to load Whisper model.") from exc
            _whisper_model_cache[model_name] = model
        return model


def _transcribe_with_model(model: Any, audio_path: str) -> Any:
    """Blocking Whisper call; always executed in a worker thread."""
    return model.transcribe(audio_path)


async def transcribe_audio(audio_path: str) -> str:
    """
    Transcribe a Whisper-compatible WAV file locally and return the text.

    - Validates the audio path before touching Whisper.
    - Reuses a cached Whisper model (configurable via settings.whisper_model).
    - Runs the blocking transcription in a worker thread.
    - Returns the trimmed transcript, or "" when no speech is detected.
    """
    # Validate the audio input. Error messages avoid leaking filesystem paths.
    if not audio_path:
        raise AudioFileNotFoundError("Audio path is required.")
    if not os.path.exists(audio_path) or not os.path.isfile(audio_path):
        raise AudioFileNotFoundError("Audio file not found.")
    try:
        if os.path.getsize(audio_path) == 0:
            raise EmptyAudioError("Audio file is empty.")
    except OSError as exc:
        raise AudioFileNotFoundError("Audio file could not be read.") from exc

    model_name = getattr(settings, "whisper_model", "base") or "base"

    try:
        model = await asyncio.to_thread(get_whisper_model, model_name)
    except (WhisperNotAvailableError, TranscriptionError):
        raise
    except Exception as exc:
        raise TranscriptionError("Failed to load Whisper model.") from exc

    try:
        result = await asyncio.to_thread(_transcribe_with_model, model, audio_path)
    except Exception as exc:
        logger.warning("Whisper transcription failed: %s", exc)
        raise TranscriptionError("Whisper transcription failed.") from exc

    text = result.get("text") if isinstance(result, dict) else None
    if not isinstance(text, str):
        return ""
    return text.strip()


async def transcribe_audio_segments(audio_path: str) -> dict:
    """Transcribe a WAV file locally and return text **and** timed segments.

    Returns ``{"text": str, "segments": [{"start": float, "end": float,
    "text": str}, ...]}``. Each segment keeps its start/end timestamps so the
    notes pipeline can attribute screen-share OCR lines to a point in time.

    Reuses the same cached Whisper model as :func:`transcribe_audio` and runs
    the blocking transcription in a worker thread.
    """
    if not audio_path:
        raise AudioFileNotFoundError("Audio path is required.")
    if not os.path.exists(audio_path) or not os.path.isfile(audio_path):
        raise AudioFileNotFoundError("Audio file not found.")
    try:
        if os.path.getsize(audio_path) == 0:
            raise EmptyAudioError("Audio file is empty.")
    except OSError as exc:
        raise AudioFileNotFoundError("Audio file could not be read.") from exc

    model_name = getattr(settings, "whisper_model", "base") or "base"

    try:
        model = await asyncio.to_thread(get_whisper_model, model_name)
    except (WhisperNotAvailableError, TranscriptionError):
        raise
    except Exception as exc:
        raise TranscriptionError("Failed to load Whisper model.") from exc

    try:
        result = await asyncio.to_thread(_transcribe_with_model, model, audio_path)
    except Exception as exc:
        logger.warning("Whisper transcription failed: %s", exc)
        raise TranscriptionError("Whisper transcription failed.") from exc

    if not isinstance(result, dict):
        return {"text": "", "segments": []}

    raw_text = result.get("text")
    text = raw_text.strip() if isinstance(raw_text, str) else ""

    segments: list[dict] = []
    for seg in result.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        seg_text = seg.get("text")
        if not isinstance(seg_text, str) or not seg_text.strip():
            continue
        try:
            start = float(seg.get("start") or 0.0)
            end = float(seg.get("end") or start)
        except (TypeError, ValueError):
            start, end = 0.0, 0.0
        segments.append({"start": start, "end": end, "text": seg_text.strip()})

    return {"text": text, "segments": segments}


_VIDEO_NOTES_MAX_CHARS = 12000
_NOT_MENTIONED = "Not mentioned in transcript"

_VIDEO_NOTES_STRING_FIELDS = ("title", "summary")
_VIDEO_NOTES_LIST_FIELDS = (
    "key_topics",
    "important_explanations",
    "examples",
    "key_takeaways",
    "questions",
)

_VIDEO_NOTES_INSTRUCTIONS = (
    "You are an expert educator creating structured study notes from a class "
    "transcript. Base EVERYTHING strictly on the transcript provided. Do NOT "
    "invent facts, examples, names, numbers, or statements that are not present "
    "in the transcript. If the transcript does not support a section, use an "
    "empty array for list sections, and the exact string "
    f"\"{_NOT_MENTIONED}\" for the title or summary.\n\n"
    "Return ONLY a valid JSON object (no markdown fences, no commentary) with "
    "exactly these keys:\n"
    '  "title": string,\n'
    '  "summary": string (2-4 sentences),\n'
    '  "key_topics": array of strings,\n'
    '  "important_explanations": array of strings,\n'
    '  "examples": array of strings (only examples actually mentioned),\n'
    '  "key_takeaways": array of strings,\n'
    '  "questions": array of strings (open questions / follow-up topics, only '
    "when present).\n"
)


def _build_notes_prompt(transcript_chunk: str) -> str:
    return (
        f"{_VIDEO_NOTES_INSTRUCTIONS}\n"
        "--- TRANSCRIPT START ---\n"
        f"{transcript_chunk}\n"
        "--- TRANSCRIPT END ---\n"
    )


def _gemini_generate(prompt: str, *, generation_config=None, safety_settings=None):
    """Call the project's centralized Gemini helper (imported lazily).

    Imported lazily so this module stays importable in environments where the
    optional ``google-generativeai`` dependency is not installed.
    """
    from app.core.gemini import generate_with_fallback

    return generate_with_fallback(
        prompt,
        generation_config=generation_config,
        safety_settings=safety_settings,
    )


def _request_notes_json(prompt: str) -> str:
    """Blocking Gemini call returning the raw response text (worker-thread only)."""
    response = _gemini_generate(
        prompt,
        generation_config={"temperature": 0.2, "max_output_tokens": 2048},
    )
    if response is None:
        raise VideoNotesError("AI notes generation is unavailable.")
    try:
        return response.text or ""
    except Exception as exc:
        raise VideoNotesError("AI notes generation failed.") from exc


def _strip_json_fences(text: str) -> str:
    s = text.strip()
    if s.startswith("```"):
        newline = s.find("\n")
        s = s[newline + 1:] if newline != -1 else ""
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
    return s.strip()


def _parse_notes_response(raw: str) -> dict:
    """Parse a Gemini response into a dict, tolerating markdown fences."""
    if not isinstance(raw, str) or not raw.strip():
        raise VideoNotesError("AI returned an empty response.")

    cleaned = _strip_json_fences(raw)
    data = None
    try:
        data = json.loads(cleaned)
    except (ValueError, TypeError):
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                data = json.loads(cleaned[start:end + 1])
            except (ValueError, TypeError):
                data = None

    if not isinstance(data, dict):
        raise VideoNotesError("AI returned a malformed response.")
    return data


def _clean_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    cleaned: list[str] = []
    for item in value:
        if isinstance(item, str):
            text = item.strip()
        elif item is None:
            text = ""
        else:
            text = str(item).strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def _normalize_notes(data: dict) -> dict:
    """Coerce a raw Gemini dict into the predictable notes schema."""
    notes: dict = {}
    for field in _VIDEO_NOTES_STRING_FIELDS:
        value = data.get(field)
        text = value.strip() if isinstance(value, str) else ""
        notes[field] = text or _NOT_MENTIONED
    for field in _VIDEO_NOTES_LIST_FIELDS:
        notes[field] = _clean_string_list(data.get(field))
    return notes


def _merge_notes(parts: list[dict]) -> dict:
    """Merge per-chunk notes without dropping any chunk's content."""
    merged: dict = {field: [] for field in _VIDEO_NOTES_LIST_FIELDS}
    titles: list[str] = []
    summaries: list[str] = []

    for part in parts:
        title = part.get("title")
        if isinstance(title, str) and title and title != _NOT_MENTIONED:
            titles.append(title)
        summary = part.get("summary")
        if isinstance(summary, str) and summary and summary != _NOT_MENTIONED:
            summaries.append(summary)
        for field in _VIDEO_NOTES_LIST_FIELDS:
            for item in part.get(field, []) or []:
                if item not in merged[field]:
                    merged[field].append(item)

    return {
        "title": titles[0] if titles else _NOT_MENTIONED,
        "summary": " ".join(summaries) if summaries else _NOT_MENTIONED,
        **merged,
    }


def _split_transcript(text: str, max_chars: int) -> list[str]:
    """Split *text* into chunks of at most ``max_chars`` without dropping text."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    pieces: list[str] = []
    for paragraph in text.split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= max_chars:
            pieces.append(paragraph)
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(sentence) <= max_chars:
                pieces.append(sentence)
            else:
                for i in range(0, len(sentence), max_chars):
                    pieces.append(sentence[i:i + max_chars])

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        candidate = f"{current} {piece}" if current else piece
        if current and len(candidate) > max_chars:
            chunks.append(current)
            current = piece
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


async def generate_video_notes(transcript: str) -> dict:
    """
    Generate structured educational notes from a Whisper transcript via Gemini.

    - Rejects empty/whitespace-only transcripts.
    - Splits long transcripts into chunks and processes every chunk (map),
      then merges the per-chunk notes so no section is silently discarded.
    - Runs the blocking Gemini call in a worker thread.
    - Returns the predictable notes schema; unsupported list sections are
      empty and unsupported title/summary read "Not mentioned in transcript".
    """
    if not isinstance(transcript, str) or not transcript.strip():
        raise InvalidTranscriptError("Transcript is empty.")

    chunks = _split_transcript(transcript, _VIDEO_NOTES_MAX_CHARS)
    if not chunks:
        raise InvalidTranscriptError("Transcript is empty.")

    partials: list[dict] = []
    for chunk in chunks:
        prompt = _build_notes_prompt(chunk)
        try:
            raw = await asyncio.to_thread(_request_notes_json, prompt)
        except VideoNotesError:
            raise
        except Exception as exc:
            logger.warning("Video notes Gemini call failed: %s", exc)
            raise VideoNotesError("AI notes generation failed.") from exc

        try:
            data = _parse_notes_response(raw)
        except VideoNotesError as exc:
            raise VideoNotesError("AI returned a malformed response.") from exc
        partials.append(_normalize_notes(data))

    if len(partials) == 1:
        return partials[0]
    return _merge_notes(partials)


_VIDEO_PDF_TITLE = "SkillSphere Video Session Notes"

_VIDEO_PDF_SECTIONS = (
    ("key_topics", "Key Topics Discussed"),
    ("important_explanations", "Important Explanations"),
    ("examples", "Examples"),
    ("key_takeaways", "Key Takeaways"),
    ("questions", "Questions & Follow-up Topics"),
)

_PDF_UNICODE_MAP = {
    "\u2014": " - ",  # em-dash
    "\u2013": "-",    # en-dash
    "\u2018": "'",    # left single quotation mark
    "\u2019": "'",    # right single quotation mark
    "\u201c": '"',    # left double quotation mark
    "\u201d": '"',    # right double quotation mark
    "\u2026": "...",  # horizontal ellipsis
    "\u00a0": " ",    # non-breaking space
    "\u2212": "-",    # minus sign
    "\u2022": "-",    # bullet
}


def _pdf_text(value: Any) -> str:
    """Coerce a value to latin-1-safe text for fpdf2 core fonts."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    for char, replacement in _PDF_UNICODE_MAP.items():
        text = text.replace(char, replacement)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _build_video_notes_pdf(notes: dict) -> bytes:
    """Render the structured video notes to PDF bytes using SkillSpherePDF."""
    from app.services.session_notes import create_skillsphere_pdf_class

    title = notes.get("title")
    if not isinstance(title, str) or not title.strip() or title.strip() == _NOT_MENTIONED:
        title = _VIDEO_PDF_TITLE
    else:
        title = title.strip()

    summary = notes.get("summary")
    if not isinstance(summary, str) or summary.strip() == _NOT_MENTIONED:
        summary = ""
    else:
        summary = summary.strip()

    sections: list[tuple[str, list[str]]] = []
    for key, heading in _VIDEO_PDF_SECTIONS:
        items = _clean_string_list(notes.get(key))
        if items:
            sections.append((heading, items))

    SkillSpherePDF = create_skillsphere_pdf_class()
    pdf = SkillSpherePDF(
        header_title="SkillSphere Video Session Notes",
        footer_prefix="SkillSphere Video Notes",
    )
    pdf.add_page()

    pdf.set_x(float(pdf.l_margin))
    pdf.set_font(pdf.font_family_name, "B", 16)
    pdf.set_text_color(35, 35, 40)
    pdf.render_wrapped_text(title, line_height=9)
    pdf.ln(3)

    overview = notes.get("session_overview")
    if isinstance(overview, dict):
        pdf.section_heading("Session Overview")
        for label, key in (
            ("Teacher:", "teacher"),
            ("Learner:", "student"),
            ("Date:", "date"),
            ("Time:", "time"),
            ("Duration:", "duration"),
        ):
            val = overview.get(key)
            if val:
                pdf.detail_row(label, val)
        pdf.ln(3)

    if summary:
        pdf.render_paragraphs(summary, line_height=6)
        pdf.ln(2)

    for heading, items in sections:
        pdf.section_heading(heading)
        pdf.set_font(pdf.font_family_name, "", 10)
        pdf.set_text_color(51, 51, 51)
        for item in items:
            pdf.render_wrapped_text(f"- {item}", line_height=6)
            pdf.ln(1)
        pdf.ln(2)

    ss_info = notes.get("screen_sharing")
    snap_images = notes.get("snapshot_images") or []
    if (isinstance(ss_info, dict) and ss_info.get("summary")) or snap_images:
        pdf.section_heading("Screen-Sharing Content & Snapshots")
        if isinstance(ss_info, dict) and ss_info.get("summary"):
            pdf.render_paragraphs(ss_info["summary"], line_height=6)
        if snap_images:
            pdf.render_snapshot_gallery(snap_images)

    rec_info = notes.get("recording_info")
    if isinstance(rec_info, dict) and rec_info.get("available"):
        pdf.section_heading("Recording Information")
        if rec_info.get("duration_display"):
            pdf.detail_row("Duration:", rec_info["duration_display"])
        if rec_info.get("viewer_route"):
            pdf.detail_row("Classroom View:", f"SkillSphere Portal {rec_info['viewer_route']}")

    return bytes(pdf.output())


def _create_video_notes_pdf_file(notes: dict) -> str:
    """Blocking worker: render the PDF and persist it to a unique temp file."""
    pdf_bytes = _build_video_notes_pdf(notes)

    fd, pdf_path = tempfile.mkstemp(
        suffix=".pdf", prefix="skillsphere_video_notes_"
    )
    try:
        with os.fdopen(fd, "wb") as pdf_file:
            pdf_file.write(pdf_bytes)
        if os.path.getsize(pdf_path) == 0:
            raise VideoNotesPDFError("PDF generation produced an empty file.")
    except Exception:
        try:
            if os.path.exists(pdf_path):
                os.unlink(pdf_path)
        except Exception:
            pass
        raise
    return pdf_path


async def create_video_notes_pdf(notes: dict) -> str:
    """
    Generate a downloadable PDF file from structured video notes.

    Returns the path to the generated PDF. The file lives in the system temp
    directory with a unique name (never overwrites another user's file) and is
    left in place for the caller to download; clean it up later with
    ``cleanup_temp_file``.
    """
    if not isinstance(notes, dict):
        raise VideoNotesPDFError("Notes data is invalid.")

    try:
        return await asyncio.to_thread(_create_video_notes_pdf_file, notes)
    except VideoNotesPDFError:
        raise
    except Exception as exc:
        logger.warning("Video notes PDF generation failed: %s", exc)
        raise VideoNotesPDFError("Failed to generate PDF.") from exc


async def cleanup_temp_file(path: str) -> None:
    """
    Safely delete the temporary file and never crash if the file is already missing.
    """
    if not path:
        return
    try:
        if os.path.exists(path):
            os.unlink(path)
            logger.debug(f"Cleaned up temp file: {path}")
    except Exception as exc:
        logger.warning(f"Failed to cleanup temp file {path}: {exc}")
        # Never crash - cleanup should be safe
        return


# Alias for convenience when cleaning up WAV files
cleanup_temp_wav = cleanup_temp_file
