import json
import os
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File, WebSocket, WebSocketDisconnect, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

from app.models.user import User
from app.models.live_session import LiveSession
from app.models.review import Review
from app.core.security import get_current_user
from app.core.database import get_gridfs_bucket
from app.services import video_processing

router = APIRouter()

logger = logging.getLogger(__name__)


def _ensure_utc_naive(dt: datetime) -> datetime:
    """Ensure a datetime is UTC-naive for consistent comparisons.

    If the datetime is timezone-aware, convert to UTC then strip tzinfo.
    If already naive, assume it's UTC and return as-is.
    """
    if dt is None:
        return dt
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


class ScheduleBody(BaseModel):
    student_id: str
    skill: str
    scheduled_time: str  # ISO format
    duration_minutes: int = 60
    session_id: Optional[str] = None


class UpdateStatusBody(BaseModel):
    status: Literal["live", "completed", "cancelled"]


class LiveReviewBody(BaseModel):
    rating: int
    feedback_text: str = ""


# ── helpers ───────────────────────────────────────────────────────

async def _require_participant(live_session_id: str, user: User) -> LiveSession:
    ls = await LiveSession.get(live_session_id)
    if not ls:
        raise HTTPException(status_code=404, detail="Live session not found")
    if user.id not in (ls.teacher_id, ls.student_id):
        raise HTTPException(status_code=403, detail="Not a participant of this live session")
    return ls


async def _find_user_live_sessions(user_id, filter_=None):
    """Return raw live_sessions documents where ``user_id`` is a participant.

    Queries the underlying collection directly (rather than Beanie's typed
    ``find``) and matches ``teacher_id``/``student_id`` in BOTH their BSON
    ObjectId form and their plain hex-string form. Records inserted outside the
    app (seed/test/migrated data) sometimes persist ids as hex strings; those
    never matched an ObjectId-only query and silently vanished from every
    session list (Hub "Past sessions", the Live Sessions page, the activity
    feed).
    """
    collection = LiveSession.get_motor_collection()
    uid_str = str(user_id)
    query = {
        "$or": [
            {"teacher_id": {"$in": [user_id, uid_str]}},
            {"student_id": {"$in": [user_id, uid_str]}},
        ]
    }
    if filter_:
        query = {"$and": [query, filter_]}
    docs = [doc async for doc in collection.find(query)]
    # Drop invalid self-referencing sessions (teacher_id == student_id) so a
    # user never appears as their own teacher/student in any session list.
    return [
        doc for doc in docs
        if str(doc.get("teacher_id")) != str(doc.get("student_id"))
    ]


def _decode_live_session(doc: dict) -> Optional[LiveSession]:
    """Best-effort decode of a raw live_sessions document.

    Every session attributable to a participant pair is included regardless of
    how secondary fields (session_id, room_id, recording, attendance, ...) are
    set — they all have model defaults. A document is only skipped when it can't
    be attributed (missing teacher_id/student_id) or has no usable
    scheduled_time, since it can't be displayed meaningfully.
    """
    data = dict(doc)
    if not data.get("teacher_id") or not data.get("student_id"):
        return None
    st = data.get("scheduled_time")
    if isinstance(st, datetime):
        data["scheduled_time"] = _ensure_utc_naive(st)
    elif isinstance(st, str):
        try:
            data["scheduled_time"] = _ensure_utc_naive(datetime.fromisoformat(st.replace("Z", "+00:00")))
        except ValueError:
            return None
    else:
        return None
    try:
        return LiveSession.model_validate(data)
    except Exception:
        return None


def _compute_effective_status(ls: LiveSession) -> str:
    """Derive the real session status from stored status + current time vs. the session window."""
    if ls.status in ("completed", "cancelled", "expired"):
        return ls.status

    now = datetime.utcnow()
    scheduled = _ensure_utc_naive(ls.scheduled_time)
    window_end = scheduled + timedelta(minutes=ls.duration_minutes)

    if now < scheduled:
        return "upcoming"

    if now <= window_end:
        return "live"

    # Past the window — check if anyone actually attended
    if ls.attendance or ls.chat_count > 0 or ls.whiteboard_actions > 0:
        return "completed"

    return "expired"


async def _finalize_live_session(ls: LiveSession) -> None:
    """Mark a live session as completed, finalizing attendance and engagement metrics."""
    now = datetime.utcnow()

    # finalize attendance: set leave_time for all participants
    for a in ls.attendance:
        if a.get("leave_time") is None:
            a["leave_time"] = now
            join = a.get("join_time")
            if isinstance(join, datetime):
                a["duration_seconds"] = int((now - join).total_seconds())

    # compute engagement score: time(40%) + chat(30%) + whiteboard(30%)
    time_score = 0
    for a in ls.attendance:
        dur = a.get("duration_seconds") or 0
        scheduled_secs = ls.duration_minutes * 60
        if scheduled_secs > 0:
            time_score = max(time_score, min(dur / scheduled_secs, 1.0))

    chat_score = min(ls.chat_count / 10, 1.0)
    wb_score = min(ls.whiteboard_actions / 20, 1.0)
    ls.engagement_score = round((time_score * 40 + chat_score * 30 + wb_score * 30), 1)

    ls.status = "completed"
    ls.recording_status = "idle"
    ls.ended_at = now
    ls.updated_at = now
    await ls.save()

    # learning progress: count the session toward the student's skill progress
    try:
        from app.services.skill_progress import increment_progress
        await increment_progress(ls.student_id, ls.skill)
    except Exception:
        logger.exception("Failed to increment skill progress for student %s on skill %s", ls.student_id, ls.skill)


async def _live_session_dict(ls: LiveSession, user: User) -> dict:
    is_teacher = user.id == ls.teacher_id

    existing_review = await Review.find_one(
        Review.session_id == ls.id,
        Review.from_user_id == user.id,
    )

    enriched_attendance = []
    for a in ls.attendance:
        entry = {
            "user_id": str(a.get("user_id", "")),
            "join_time": a.get("join_time").isoformat() if isinstance(a.get("join_time"), datetime) else a.get("join_time"),
            "leave_time": a.get("leave_time").isoformat() if isinstance(a.get("leave_time"), datetime) else a.get("leave_time"),
            "duration_seconds": a.get("duration_seconds"),
        }
        enriched_attendance.append(entry)

    effective = _compute_effective_status(ls)

    return {
        "id": str(ls.id),
        "teacher_id": str(ls.teacher_id),
        "student_id": str(ls.student_id),
        "skill": ls.skill,
        "session_id": str(ls.session_id) if ls.session_id else None,
        "scheduled_time": _ensure_utc_naive(ls.scheduled_time).isoformat() + "Z",
        "duration_minutes": ls.duration_minutes,
        "status": ls.status,
        "effective_status": effective,
        "room_id": ls.room_id,
        "recording_status": ls.recording_status,
        "has_recording": bool(ls.recording_file_id),
        "has_notes": bool(ls.ai_notes),
        "ended_at": _ensure_utc_naive(ls.ended_at).isoformat() + "Z" if ls.ended_at else None,
        "my_role": "teacher" if is_teacher else "student",
        "attendance": enriched_attendance,
        "has_reviewed": existing_review is not None,
        "my_review": {
            "rating": existing_review.rating,
            "feedback_text": existing_review.feedback_text,
        } if existing_review else None,
        "chat_count": ls.chat_count,
        "whiteboard_actions": ls.whiteboard_actions,
        "engagement_score": ls.engagement_score,
        "created_at": _ensure_utc_naive(ls.created_at).isoformat() + "Z",
    }


# ── REST ──────────────────────────────────────────────────────────

@router.get("")
async def list_live_sessions(user: User = Depends(get_current_user)):
    raw_docs = await _find_user_live_sessions(user.id)

    seen = set()
    sessions = []
    for ls in (_decode_live_session(d) for d in raw_docs):
        if ls is not None and ls.id not in seen:
            seen.add(ls.id)
            sessions.append(ls)

    sessions.sort(key=lambda s: s.scheduled_time, reverse=True)

    results = []
    for ls in sessions:
        other_id = ls.student_id if user.id == ls.teacher_id else ls.teacher_id
        other = await User.get(other_id)
        entry = await _live_session_dict(ls, user)
        entry["other_user"] = {
            "id": str(other.id) if other else str(other_id),
            "name": other.name if other else "Unknown",
            "profile_photo": other.profile_photo if other else None,
        }
        results.append(entry)

    return {"live_sessions": results}


@router.get("/upcoming")
async def upcoming_live_sessions(user: User = Depends(get_current_user)):
    now = datetime.utcnow()

    raw_docs = await _find_user_live_sessions(
        user.id,
        {"scheduled_time": {"$gte": now}, "status": {"$in": ["scheduled", "live"]}},
    )

    seen = set()
    sessions = []
    for ls in (_decode_live_session(d) for d in raw_docs):
        if ls is not None and ls.id not in seen:
            seen.add(ls.id)
            sessions.append(ls)

    sessions.sort(key=lambda s: s.scheduled_time)

    results = []
    for ls in sessions:
        other_id = ls.student_id if user.id == ls.teacher_id else ls.teacher_id
        other = await User.get(other_id)
        entry = await _live_session_dict(ls, user)
        entry["other_user"] = {
            "id": str(other.id) if other else str(other_id),
            "name": other.name if other else "Unknown",
            "profile_photo": other.profile_photo if other else None,
        }
        results.append(entry)

    return {"live_sessions": results}


@router.get("/{live_session_id}")
async def get_live_session(live_session_id: str, user: User = Depends(get_current_user)):
    ls = await _require_participant(live_session_id, user)

    other_id = ls.student_id if user.id == ls.teacher_id else ls.teacher_id
    other = await User.get(other_id)

    result = await _live_session_dict(ls, user)
    result["other_user"] = {
        "id": str(other.id) if other else str(other_id),
        "name": other.name if other else "Unknown",
        "profile_photo": other.profile_photo if other else None,
    }
    result["whiteboard_data"] = ls.whiteboard_data
    result["transcript"] = ls.transcript

    return result


@router.post("", status_code=201)
async def schedule_live_session(body: ScheduleBody, user: User = Depends(get_current_user)):
    # verify the student exists
    student = await User.get(body.student_id)
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")

    if str(body.student_id) == str(user.id):
        raise HTTPException(status_code=400, detail="Cannot schedule a session with yourself")

    # verify there's an accepted match request between them for this skill
    # Reuses the single source of truth for "is this pair connected" (the same
    # relationship the profile page's "Connected!" status shows), matching the
    # record the way get_user_profile does (ObjectId-to-ObjectId, both orientations
    # of id storage handled) plus a tolerant skill comparison. Previously this
    # endpoint reimplemented the check with a plain-string student_id comparison,
    # which never matched an ObjectId-stored field and always raised.
    from app.routes.match import find_accepted_connection
    match_req = await find_accepted_connection(
        learner_id=body.student_id,
        teacher_id=user.id,
        skill=body.skill,
    )
    if not match_req:
        raise HTTPException(status_code=400, detail="No accepted match request found for this skill between you and this student")

    try:
        scheduled_time = datetime.fromisoformat(body.scheduled_time.replace("Z", "+00:00"))
    except ValueError:
        scheduled_time = datetime.fromisoformat(body.scheduled_time)

    # Ensure stored as UTC-naive for consistent comparisons
    scheduled_time = _ensure_utc_naive(scheduled_time)

    room_id = str(uuid.uuid4())

    ls = LiveSession(
        teacher_id=user.id,
        student_id=body.student_id,
        skill=body.skill,
        scheduled_time=scheduled_time,
        duration_minutes=body.duration_minutes,
        session_id=body.session_id,
        room_id=room_id,
    )
    await ls.insert()

    # create notification for the student
    from app.models.notification import Notification
    notif = Notification(
        user_id=body.student_id,
        type="session_scheduled",
        title="Live session scheduled",
        message=f"{user.name} scheduled a {body.skill} session for {scheduled_time.strftime('%b %d, %Y at %I:%M %p')}",
        data={"live_session_id": str(ls.id)},
    )
    await notif.insert()

    return await _live_session_dict(ls, user)


@router.put("/{live_session_id}/status")
async def update_live_session_status(
    live_session_id: str,
    body: UpdateStatusBody,
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)

    if user.id != ls.teacher_id:
        raise HTTPException(status_code=403, detail="Only the teacher can update the session status")

    room_id = ls.room_id or str(ls.id)

    if body.status == "live":
        if ls.status in ("completed", "cancelled", "expired"):
            raise HTTPException(status_code=409, detail="This session has already ended and cannot be restarted")
        ls.status = "live"
        ls.recording_status = "recording"
        ls.updated_at = datetime.utcnow()
        await ls.save()
        await classroom_manager.broadcast(room_id, {"type": "class_started", "from": str(user.id)})
        await classroom_manager.broadcast(room_id, {"type": "recording_status", "recording_status": "recording"})
    elif body.status == "completed":
        await _finalize_live_session(ls)
        # Terminate the WebRTC room: notify the other participant and close their
        # signaling socket, and retire the room_id from the manager.
        await _close_classroom_room(
            room_id,
            message="The teacher has ended this class.",
            exclude=str(user.id),
        )
    else:
        ls.status = body.status
        ls.updated_at = datetime.utcnow()
        await ls.save()

    # notify the other participant
    from app.models.notification import Notification
    other_id = ls.student_id if user.id == ls.teacher_id else ls.teacher_id
    notif = Notification(
        user_id=other_id,
        type="session_started" if body.status == "live" else "system",
        title=f"Live session {body.status}",
        message=f"The {ls.skill} session has been {body.status}",
        data={"live_session_id": str(ls.id)},
    )
    await notif.insert()

    return await _live_session_dict(ls, user)


@router.post("/{live_session_id}/review", status_code=201)
async def submit_live_session_review(
    live_session_id: str,
    body: LiveReviewBody,
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)

    # Only the student who attended can rate the teacher — never the teacher
    # rating themselves.
    if user.id != ls.student_id:
        raise HTTPException(status_code=403, detail="Only the student can rate a live session")

    if _compute_effective_status(ls) != "completed":
        raise HTTPException(status_code=400, detail="Can only review completed sessions")

    existing = await Review.find_one(
        Review.session_id == ls.id,
        Review.from_user_id == user.id,
    )
    if existing:
        raise HTTPException(status_code=400, detail="You have already reviewed this session")

    if body.rating < 1 or body.rating > 5:
        raise HTTPException(status_code=400, detail="Rating must be between 1 and 5")

    review = Review(
        session_id=ls.id,
        from_user_id=user.id,
        to_user_id=ls.teacher_id,
        skill=ls.skill,
        rating=body.rating,
        feedback_text=body.feedback_text,
    )
    await review.insert()

    # Keep the teacher's rating_avg for this ONE skill in sync — this is the
    # value the AI matching pipeline reads as the 40%-weight "rating" input.
    from app.services.rating import recalculate_skill_rating
    new_avg = await recalculate_skill_rating(ls.teacher_id, ls.skill)

    return {
        "id": str(review.id),
        "rating": review.rating,
        "skill": review.skill,
        "rating_avg": new_avg,
        "message": "Review submitted",
    }


# ── Recording upload (GridFS) ───────────────────────────────────

@router.post("/{live_session_id}/recording/upload")
async def upload_live_session_recording(
    live_session_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)

    if not file or not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")

    gridfs = get_gridfs_bucket()
    file_id = await gridfs.upload_from_stream(
        f"recording_{ls.id}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.webm",
        content,
        metadata={"contentType": file.content_type or "video/webm"},
    )

    ls.recording_file_id = str(file_id)
    ls.recording_status = "idle"
    ls.updated_at = datetime.utcnow()
    await ls.save()

    return await _live_session_dict(ls, user)


# ── AI Session Notes ─────────────────────────────────────────────

@router.get("/{live_session_id}/notes")
async def get_session_notes(
    live_session_id: str,
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    if not ls.ai_notes:
        raise HTTPException(status_code=404, detail="No notes generated for this session")
    try:
        notes = json.loads(ls.ai_notes) if isinstance(ls.ai_notes, str) else ls.ai_notes
    except json.JSONDecodeError:
        notes = {"summary": ls.ai_notes}
    return {"notes": notes, "skill": ls.skill}


@router.post("/{live_session_id}/notes/generate")
async def generate_session_notes(
    live_session_id: str,
    user: User = Depends(get_current_user),
    tz_offset_minutes: int = Query(0),
):
    ls = await _require_participant(live_session_id, user)

    if ls.ai_notes:
        try:
            existing = json.loads(ls.ai_notes) if isinstance(ls.ai_notes, str) else ls.ai_notes
            return {"notes": existing, "skill": ls.skill, "cached": True}
        except json.JSONDecodeError:
            pass

    from app.services.session_notes import generate_session_notes as _generate

    try:
        notes = await _generate(ls, tz_offset_minutes)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Note generation failed: {str(e)}")

    if not notes:
        raise HTTPException(status_code=503, detail="AI features are currently unavailable — Gemini API key is not configured")

    ls.ai_notes = json.dumps(notes)
    ls.updated_at = datetime.utcnow()
    await ls.save()

    return {"notes": notes, "skill": ls.skill, "cached": False}


@router.get("/{live_session_id}/notes/pdf")
async def download_notes_pdf(
    live_session_id: str,
    user: User = Depends(get_current_user),
    tz_offset_minutes: int = Query(0),
):
    ls = await _require_participant(live_session_id, user)

    # A PDF is always produced for a session. The base block (skill title,
    # teacher, student, date, duration) is built directly from the session
    # record, and richer AI-generated notes are layered on top ONLY if they
    # were actually saved. Missing or corrupted ai_notes never blocks the
    # download. Date/time are always recomputed from the (UTC) scheduled time
    # in the downloader's local timezone so the PDF matches the Live Sessions
    # page; the saved date/time strings are never allowed to override them.
    from app.services.session_notes import basic_session_notes, generate_notes_pdf, real_session_summary

    notes = await basic_session_notes(ls, tz_offset_minutes)

    if ls.ai_notes:
        try:
            parsed = json.loads(ls.ai_notes) if isinstance(ls.ai_notes, str) else ls.ai_notes
            if isinstance(parsed, dict):
                notes = {**notes, **{k: v for k, v in parsed.items() if k not in ("date", "time")}}
            else:
                raise ValueError("ai_notes parsed to non-dict")
        except Exception:
            logger.exception("Session %s: ai_notes corrupted, falling back to basic notes", live_session_id)
    else:
        # No saved notes: describe the session from whatever was actually
        # logged (attendance, chat, whiteboard) — never a templated fill-in.
        summary = await real_session_summary(ls)
        if summary:
            notes["description"] = summary

    try:
        pdf_bytes = generate_notes_pdf(notes, ls.skill)
    except Exception:
        logger.exception("Session %s (skill=%s): PDF generation failed", live_session_id, ls.skill)
        raise HTTPException(status_code=500, detail="PDF generation failed")

    logger.info("Session %s: notes PDF generated (%d bytes)", live_session_id, len(pdf_bytes))

    safe_skill = "".join(c if c.isalnum() or c in " -_" else "" for c in ls.skill).strip()
    filename = f"{safe_skill}_session_notes.pdf" if safe_skill else "session_notes.pdf"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Video → PDF (recorded session pipeline) ──────────────────────

def _safe_download_filename(skill: str, suffix: str = "video_notes.pdf") -> str:
    safe_skill = "".join(c if c.isalnum() or c in " -_" else "" for c in (skill or "")).strip()
    return f"{safe_skill}_{suffix}" if safe_skill else suffix


async def _cleanup_paths(*paths: str) -> None:
    """Background cleanup: remove temp files after the response has been sent."""
    for path in paths:
        if path:
            await video_processing.cleanup_temp_file(path)


@router.post("/{live_session_id}/video-notes/pdf")
async def download_video_notes_pdf(
    live_session_id: str,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
):
    """
    Run the recorded-session pipeline (GridFS → FFmpeg → Whisper → Gemini →
    PDF) and return the generated session-notes PDF as a download.

    Temporary WebM/WAV files are removed as soon as processing finishes (success
    or failure). The PDF is deleted only after the file response has been sent.
    """
    ls = await _require_participant(live_session_id, user)

    if not ls.recording_file_id:
        raise HTTPException(status_code=404, detail="No recording available for this session")

    video_path = None
    audio_path = None
    pdf_path = None

    try:
        try:
            video_path = await video_processing.download_recording_to_temp(live_session_id)
        except video_processing.SessionNotFoundError:
            raise HTTPException(status_code=404, detail="Live session not found")
        except video_processing.RecordingNotFoundError:
            raise HTTPException(status_code=404, detail="No recording available for this session")
        except video_processing.InvalidRecordingIdError:
            raise HTTPException(status_code=422, detail="Recording reference is invalid")
        except video_processing.GridFSFileNotFoundError:
            raise HTTPException(status_code=404, detail="Recording file not found")
        except video_processing.VideoProcessingError:
            raise HTTPException(status_code=500, detail="Failed to retrieve the recording")

        try:
            audio_path = await video_processing.extract_audio_from_video(video_path)
        except video_processing.FFmpegNotFoundError:
            raise HTTPException(status_code=503, detail="Audio processing service is unavailable")
        except video_processing.AudioExtractionError:
            raise HTTPException(status_code=422, detail="Failed to extract audio from the recording")

        try:
            transcript = await video_processing.transcribe_audio(audio_path)
        except video_processing.WhisperNotAvailableError:
            raise HTTPException(status_code=503, detail="Transcription service is unavailable")
        except (video_processing.AudioFileNotFoundError, video_processing.EmptyAudioError):
            raise HTTPException(status_code=422, detail="Extracted audio is invalid")
        except video_processing.TranscriptionError:
            raise HTTPException(status_code=500, detail="Transcription failed")

        if not transcript or not transcript.strip():
            raise HTTPException(status_code=422, detail="No speech was detected in the recording")

        try:
            notes = await video_processing.generate_video_notes(transcript)
        except video_processing.InvalidTranscriptError:
            raise HTTPException(status_code=422, detail="No speech was detected in the recording")
        except video_processing.VideoNotesError:
            raise HTTPException(status_code=503, detail="AI note generation is unavailable")

        try:
            pdf_path = await video_processing.create_video_notes_pdf(notes)
        except video_processing.VideoNotesPDFError:
            raise HTTPException(status_code=500, detail="Failed to generate the notes PDF")

        if not pdf_path or not os.path.exists(pdf_path) or os.path.getsize(pdf_path) == 0:
            raise HTTPException(status_code=500, detail="Failed to generate the notes PDF")

        background_tasks.add_task(_cleanup_paths, pdf_path)
        return FileResponse(
            pdf_path,
            media_type="application/pdf",
            filename=_safe_download_filename(ls.skill),
            background=background_tasks,
        )
    except HTTPException:
        if pdf_path:
            await video_processing.cleanup_temp_file(pdf_path)
        raise
    except Exception:
        if pdf_path:
            await video_processing.cleanup_temp_file(pdf_path)
        logger.exception("Video notes generation failed for session %s", live_session_id)
        raise HTTPException(status_code=500, detail="Video notes generation failed")
    finally:
        await video_processing.cleanup_temp_file(audio_path)
        await video_processing.cleanup_temp_file(video_path)


# ── Classroom WebSocket ──────────────────────────────────────────

class ClassroomManager:
    def __init__(self):
        self.rooms: dict[str, dict[str, WebSocket]] = {}

    async def join(self, room_id: str, user_id: str, ws: WebSocket):
        await ws.accept()
        self.rooms.setdefault(room_id, {})[user_id] = ws

    def leave(self, room_id: str, user_id: str):
        if room_id in self.rooms:
            self.rooms[room_id].pop(user_id, None)
            if not self.rooms[room_id]:
                del self.rooms[room_id]

    async def broadcast(self, room_id: str, data: dict, exclude: str = None):
        room = self.rooms.get(room_id, {})
        for uid, ws in room.items():
            if uid != exclude:
                try:
                    await ws.send_json(data)
                except Exception:
                    pass

    async def send_to(self, room_id: str, user_id: str, data: dict):
        ws = self.rooms.get(room_id, {}).get(user_id)
        if ws:
            try:
                await ws.send_json(data)
            except Exception:
                pass

    def peer_count(self, room_id: str) -> int:
        return len(self.rooms.get(room_id, {}))

    def peers(self, room_id: str) -> list[str]:
        return list(self.rooms.get(room_id, {}).keys())


classroom_manager = ClassroomManager()


async def _close_classroom_room(room_id: str, message: str, exclude: str = None):
    """Forcefully terminate a WebRTC classroom.

    Sends ``class_ended`` (with a user-facing message) to every participant still
    connected in the room and then closes their WebSocket signaling channel, so a
    completed session's room is fully torn down — no peer can linger in a broken
    classroom and the room_id is retired from the manager (it can never be joined
    again for another session).
    """
    room = classroom_manager.rooms.get(room_id)
    if not room:
        return
    for uid, ws in list(room.items()):
        if uid == exclude:
            continue
        try:
            await ws.send_json({"type": "class_ended", "from": exclude, "message": message})
            await ws.close(code=4000, reason="Class ended")
        except Exception:
            pass
    classroom_manager.rooms.pop(room_id, None)


@router.websocket("/ws/{live_session_id}/classroom")
async def classroom_ws(websocket: WebSocket, live_session_id: str):
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4001, reason="Missing token")
        return

    from jose import jwt, JWTError
    from app.core.config import settings

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        user_id = payload.get("sub")
    except JWTError:
        await websocket.close(code=4001, reason="Invalid token")
        return

    if not user_id:
        await websocket.close(code=4001, reason="Invalid token")
        return

    user = await User.get(user_id)
    if not user:
        await websocket.close(code=4001, reason="User not found")
        return

    ls = await LiveSession.get(live_session_id)
    if not ls or user.id not in (ls.teacher_id, ls.student_id):
        await websocket.close(code=4003, reason="Not authorized")
        return

    if ls.status in ("completed", "cancelled", "expired"):
        await websocket.close(code=4004, reason="This session has already ended")
        return

    room_id = ls.room_id or str(ls.id)
    if not ls.room_id:
        ls.room_id = room_id
        await ls.save()

    is_teacher = user.id == ls.teacher_id

    await classroom_manager.join(room_id, user_id, websocket)

    # ── record attendance join ──
    now = datetime.utcnow()
    already_joined = any(str(a.get("user_id")) == str(user_id) for a in ls.attendance)
    if not already_joined:
        ls.attendance.append({
            "user_id": user_id,
            "join_time": now,
            "leave_time": None,
            "duration_seconds": 0,
        })
        await ls.save()

    try:
        await websocket.send_json({
            "type": "joined",
            "room_id": room_id,
            "user_id": user_id,
            "is_teacher": is_teacher,
            "peer_count": classroom_manager.peer_count(room_id),
            "peers": classroom_manager.peers(room_id),
            "recording_status": ls.recording_status,
        })

        await classroom_manager.broadcast(room_id, {
            "type": "peer_joined",
            "peer_id": user_id,
            "peer_name": user.name,
            "is_teacher": is_teacher,
            "peer_count": classroom_manager.peer_count(room_id),
        }, exclude=user_id)

        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue

            msg_type = data.get("type")

            # ── WebRTC signaling ──
            if msg_type in ("offer", "answer", "ice-candidate"):
                target = data.get("to")
                if target:
                    await classroom_manager.send_to(room_id, target, {
                        "type": msg_type,
                        "from": user_id,
                        "sdp": data.get("sdp"),
                        "candidate": data.get("candidate"),
                    })

            # ── whiteboard events ──
            elif msg_type in ("wb_draw", "wb_erase", "wb_clear", "wb_undo", "wb_text"):
                await classroom_manager.broadcast(room_id, {
                    "type": msg_type,
                    "from": user_id,
                    "data": data.get("data"),
                }, exclude=user_id)

                ls.whiteboard_actions += 1

                # persist whiteboard data
                if msg_type == "wb_draw":
                    ls.whiteboard_data.append(data.get("data", {}))
                    if len(ls.whiteboard_data) > 2000:
                        ls.whiteboard_data = ls.whiteboard_data[-1500:]
                    await ls.save()
                elif msg_type == "wb_clear":
                    ls.whiteboard_data = []
                    await ls.save()
                elif msg_type == "wb_undo":
                    ls.whiteboard_data = ls.whiteboard_data[:-1] if ls.whiteboard_data else []
                    await ls.save()

            # ── in-classroom chat ──
            elif msg_type == "chat_message":
                chat_msg = {
                    "type": "chat_message",
                    "from": user_id,
                    "from_name": user.name,
                    "message": data.get("message", ""),
                    "timestamp": datetime.utcnow().isoformat(),
                    "client_id": data.get("client_id"),
                }
                await classroom_manager.broadcast(room_id, chat_msg)

                ls.chat_count += 1

                # persist in transcript
                ls.transcript.append({
                    "user_id": user_id,
                    "name": user.name,
                    "message": data.get("message", ""),
                    "timestamp": datetime.utcnow().isoformat(),
                })
                if len(ls.transcript) > 500:
                    ls.transcript = ls.transcript[-400:]
                await ls.save()

            # ── screen share state ──
            elif msg_type == "screen_share":
                await classroom_manager.broadcast(room_id, {
                    "type": "screen_share",
                    "from": user_id,
                    "active": bool(data.get("active", True)),
                }, exclude=user_id)

            # ── raise hand ──
            elif msg_type == "raise_hand":
                await classroom_manager.broadcast(room_id, {
                    "type": "raise_hand",
                    "from": user_id,
                    "from_name": user.name,
                    "raised": data.get("raised", True),
                })

            # ── class control (teacher only) ──
            elif msg_type == "start_class":
                if is_teacher and ls.status not in ("completed", "cancelled", "expired"):
                    ls.status = "live"
                    ls.recording_status = "recording"
                    ls.updated_at = datetime.utcnow()
                    await ls.save()
                    await classroom_manager.broadcast(room_id, {
                        "type": "class_started",
                        "from": user_id,
                    })
                    await classroom_manager.broadcast(room_id, {
                        "type": "recording_status",
                        "recording_status": "recording",
                    })

            elif msg_type == "end_class":
                if is_teacher:
                    await _finalize_live_session(ls)
                    await _close_classroom_room(
                        room_id,
                        message="The teacher has ended this class.",
                        exclude=user_id,
                    )

    except WebSocketDisconnect:
        # finalize attendance for this user
        now = datetime.utcnow()
        for a in ls.attendance:
            if str(a.get("user_id")) == str(user_id) and a.get("leave_time") is None:
                a["leave_time"] = now
                join = a.get("join_time")
                if isinstance(join, datetime):
                    a["duration_seconds"] = int((now - join).total_seconds())
        await ls.save()

        classroom_manager.leave(room_id, user_id)
        await classroom_manager.broadcast(room_id, {
            "type": "peer_left",
            "peer_id": user_id,
            "peer_count": classroom_manager.peer_count(room_id),
        })
    except Exception:
        classroom_manager.leave(room_id, user_id)
