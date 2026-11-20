import asyncio
import io
import json
import os
import re
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Literal

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, BackgroundTasks, Body, Depends, Form, HTTPException, UploadFile, File, WebSocket, WebSocketDisconnect, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import jwt, JWTError
from pydantic import BaseModel
from pymongo import ReturnDocument

from app.models.user import User
from app.models.live_session import LiveSession
from app.models.review import Review
from app.core.config import settings
from app.core.security import get_current_user
from app.core.database import get_gridfs_bucket
from app.services import local_notes, video_processing

router = APIRouter()
recording_bearer = HTTPBearer(auto_error=False)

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
    title: Optional[str] = None
    description: Optional[str] = None


class UpdateNotesBody(BaseModel):
    notes: dict


class UpdateStatusBody(BaseModel):
    status: Literal["live", "completed", "cancelled"]


class LiveReviewBody(BaseModel):
    rating: int
    feedback_text: str = ""


class RecordingAccessBody(BaseModel):
    shared_with_student: bool


# ── helpers ───────────────────────────────────────────────────────

async def _require_participant(live_session_id: str, user: User) -> LiveSession:
    ls = await LiveSession.get(live_session_id)
    if not ls:
        raise HTTPException(status_code=404, detail="Live session not found")
    if user.id not in (ls.teacher_id, ls.student_id):
        raise HTTPException(status_code=403, detail="Not a participant of this live session")
    return ls


def _session_clock_start(ls: LiveSession) -> Optional[datetime]:
    """Reference instant used for capture offsets (class start, else first join)."""
    started = getattr(ls, "class_started_at", None)
    if isinstance(started, datetime):
        return _ensure_utc_naive(started)
    joins = [
        _ensure_utc_naive(a.get("join_time"))
        for a in (ls.attendance or [])
        if isinstance(a.get("join_time"), datetime)
    ]
    if joins:
        return min(joins)
    if isinstance(ls.scheduled_time, datetime):
        return _ensure_utc_naive(ls.scheduled_time)
    return None


def _offset_seconds(ls: LiveSession, when: Optional[datetime] = None) -> Optional[int]:
    start = _session_clock_start(ls)
    if start is None:
        return None
    moment = _ensure_utc_naive(when or datetime.utcnow())
    return max(0, int((moment - start).total_seconds()))


def _append_event(
    ls: LiveSession,
    event_type: str,
    *,
    user_id=None,
    name: Optional[str] = None,
    when: Optional[datetime] = None,
    **extra,
) -> dict:
    """Append a timestamped entry to the session activity timeline."""
    moment = _ensure_utc_naive(when or datetime.utcnow())
    event = {
        "type": event_type,
        "timestamp": moment.isoformat() + "Z",
        "offset_seconds": _offset_seconds(ls, moment),
    }
    if user_id is not None:
        event["user_id"] = str(user_id)
    if name:
        event["name"] = name
    for key, value in extra.items():
        if value is not None:
            event[key] = value

    events = list(getattr(ls, "events", None) or [])
    events.append(event)
    if len(events) > 1000:
        events = events[-800:]
    ls.events = events
    return event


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

    # A teacher explicitly starting the class must win over the scheduled time
    # window. Otherwise an early start (or a class running past its scheduled
    # duration) still reports as "upcoming"/"expired", which hides the Join
    # button from the other participant even though the room is live.
    if ls.status == "live":
        return "live"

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

    try:
        disconnected = any(
            isinstance(event, dict) and event.get("type") == "teacher_disconnect_timeout"
            for event in (ls.events or [])
        )
        await video_processing.finalize_recording(str(ls.id), partial=disconnected)
    except Exception:
        logger.exception("Failed to finalize recording for live session %s", ls.id)

    # learning progress: count the session toward the student's skill progress.
    # Reuse the student's learning-list spelling when the session skill is an
    # alias ("java programing" vs "Java") so we do not create a stale second
    # in_progress document that inflates the Dashboard count.
    try:
        from app.services.skill_progress import increment_progress
        from app.routes.skills import _skills_match

        progress_skill = ls.skill
        student = await User.get(ls.student_id)
        if student:
            for learned in student.skills_learning:
                if _skills_match(learned, ls.skill):
                    progress_skill = learned
                    break
        await increment_progress(ls.student_id, progress_skill)
    except Exception:
        logger.exception("Failed to increment skill progress for student %s on skill %s", ls.student_id, ls.skill)


async def end_session(
    live_session_id: str,
    reason: str,
    *,
    user_id=None,
) -> Optional[LiveSession]:
    """Single shared end-of-class flow used by teacher End and auto-end.

    Finalizes attendance/engagement, probes/finalizes the recording, then
    enqueues exactly one automatic notes job. Safe to call more than once.
    """
    ls = await LiveSession.get(live_session_id)
    if not ls:
        return None

    if ls.ended_at is None:
        already_logged = any(
            isinstance(event, dict) and event.get("type") == "class_ended"
            for event in (ls.events or [])[-3:]
        )
        if not already_logged:
            _append_event(ls, "class_ended", user_id=user_id, reason=reason)
        await _finalize_live_session(ls)
        ls = await LiveSession.get(live_session_id) or ls

    try:
        await local_notes.enqueue_notes_job(str(ls.id))
    except Exception:
        logger.exception("Session %s: could not enqueue automatic notes job", ls.id)

    return ls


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
    shared_with_student = bool(getattr(ls, "recording_shared_with_student", True))
    raw_snapshots = getattr(ls, "screen_snapshots", None) or []
    serialized_snapshots = []
    for idx, snap in enumerate(raw_snapshots):
        snap_id = str(snap.get("id") or snap.get("file_id") or idx)
        snap_type = snap.get("type") or "screen"
        raw_source = str(snap.get("source") or "").lower()
        capture_source = snap.get("capture_source")
        if raw_source in ("manual", "auto"):
            capture_source = capture_source or raw_source
            source = snap_type
        else:
            source = raw_source or snap_type
            capture_source = capture_source or "auto"
        offset_seconds = snap.get("offset_seconds")
        t_offset_ms = snap.get("t_offset_ms")
        if t_offset_ms is None and isinstance(offset_seconds, (int, float)):
            t_offset_ms = int(offset_seconds * 1000)
        try:
            sequence = int(snap.get("sequence") or 0) or (idx + 1)
        except (TypeError, ValueError):
            sequence = idx + 1
        serialized_snapshots.append({
            "id": snap_id,
            "file_id": str(snap.get("file_id") or ""),
            "sequence": sequence,
            "type": snap_type,
            "offset_seconds": offset_seconds,
            "t_offset_ms": t_offset_ms,
            "filename": snap.get("filename") or "",
            "label": snap.get("label") or f"{'Whiteboard' if snap_type == 'whiteboard' else 'Shared Screen'} Snapshot #{idx + 1}",
            "source": source,
            "capture_source": capture_source,
            "captured_at": snap.get("captured_at"),
            "width": snap.get("width"),
            "height": snap.get("height"),
            "image_url": f"/api/live-sessions/{ls.id}/snapshots/{snap_id}",
        })

    return {
        "id": str(ls.id),
        "teacher_id": str(ls.teacher_id),
        "student_id": str(ls.student_id),
        "skill": ls.skill,
        "title": ls.title,
        "description": ls.description,
        "session_id": str(ls.session_id) if ls.session_id else None,
        "scheduled_time": _ensure_utc_naive(ls.scheduled_time).isoformat() + "Z",
        "duration_minutes": ls.duration_minutes,
        "status": ls.status,
        "effective_status": effective,
        "room_id": ls.room_id,
        "class_started_at": _ensure_utc_naive(ls.class_started_at).isoformat() + "Z" if ls.class_started_at else None,
        "events": getattr(ls, "events", None) or [],
        "recording_status": ls.recording_status,
        "has_recording": bool(ls.recording_file_id),
        "recording_duration_seconds": getattr(ls, "recording_duration_seconds", None),
        "recording_has_audio": getattr(ls, "recording_has_audio", None),
        "recording_has_video": getattr(ls, "recording_has_video", None),
        "recording_width": getattr(ls, "recording_width", None),
        "recording_height": getattr(ls, "recording_height", None),
        "recording_size_bytes": getattr(ls, "recording_size_bytes", None),
        "recording_is_partial": bool(getattr(ls, "recording_is_partial", False)),
        "recording_shared_with_student": shared_with_student,
        "can_view_recording": bool(ls.recording_file_id) and (is_teacher or shared_with_student),
        "screen_share_used": bool(getattr(ls, "screen_share_used", False) or serialized_snapshots),
        "snapshot_count": len(serialized_snapshots),
        "capture_config": {
            "snapshot_interval_seconds": max(5, int(getattr(settings, "snapshot_interval_seconds", 10) or 10)),
            "snapshot_skip_unchanged": bool(getattr(settings, "snapshot_skip_unchanged", True)),
            "max_snapshots_per_session": max(1, int(getattr(settings, "max_snapshots_per_session", 600) or 600)),
        },
        "screen_snapshots": serialized_snapshots,
        "transcript": getattr(ls, "transcript", None) or [],
        "has_notes": bool(ls.ai_notes),
        "notes_status": getattr(ls, "notes_status", "not_started"),
        "notes_stage": getattr(ls, "notes_stage", None),
        "notes_page_count": getattr(ls, "notes_page_count", None),
        "notes_error": getattr(ls, "notes_error", None),
        "notes_warnings": getattr(ls, "notes_warnings", None) or [],
        "notes_sources": getattr(ls, "notes_sources", None) or {
            "audio": False, "screen": False, "whiteboard": False, "chat": False
        },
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
    raw_docs = await _find_user_live_sessions(user.id)

    seen = set()
    sessions = []
    for ls in (_decode_live_session(d) for d in raw_docs):
        if ls is not None and ls.id not in seen:
            if _compute_effective_status(ls) in ("upcoming", "live"):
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
    from bson import ObjectId
    from app.models.session import Session
    from app.routes.match import find_accepted_connection
    from app.routes.skills import _skills_match

    skill_name = (body.skill or "").strip()
    if not skill_name:
        raise HTTPException(status_code=400, detail="Skill is required")

    if not body.student_id or not ObjectId.is_valid(body.student_id):
        raise HTTPException(status_code=400, detail="Invalid student ID")

    # Verify the student exists
    student = await User.get(body.student_id)
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")

    if str(body.student_id) == str(user.id):
        raise HTTPException(status_code=400, detail="Cannot schedule a session with yourself")

    # Verify the authenticated user is a teacher for the selected skill
    teacher_skills = [s.skill_name for s in (user.skills_teaching or []) if s.skill_name]
    if not teacher_skills:
        raise HTTPException(status_code=403, detail="Only teachers with teaching skills can schedule live sessions")

    if not any(_skills_match(skill_name, ts) for ts in teacher_skills):
        raise HTTPException(status_code=400, detail="Invalid skill or you do not teach this skill")

    if body.session_id:
        if not ObjectId.is_valid(body.session_id):
            raise HTTPException(status_code=400, detail="Invalid session ID")
        linked_session = await Session.get(body.session_id)
        if not linked_session:
            raise HTTPException(status_code=404, detail="Session not found")
        if str(linked_session.teacher_id) != str(user.id):
            raise HTTPException(status_code=403, detail="Only the teacher of this session can schedule a live session")
        if str(linked_session.learner_id) != str(body.student_id):
            raise HTTPException(status_code=400, detail="Session does not match the selected student")

    # Verify an active teaching relationship exists for this student & skill
    match_req = await find_accepted_connection(
        learner_id=body.student_id,
        teacher_id=user.id,
        skill=skill_name,
    )
    if not match_req:
        reverse_req = await find_accepted_connection(
            learner_id=user.id,
            teacher_id=body.student_id,
            skill=skill_name,
        )
        if reverse_req:
            raise HTTPException(status_code=403, detail="Only the teacher can schedule a session for this connection")
        raise HTTPException(status_code=400, detail="No accepted match request found for this skill between you and this student")

    if body.duration_minutes < 15 or body.duration_minutes > 480:
        raise HTTPException(status_code=400, detail="Duration must be between 15 and 480 minutes")

    try:
        scheduled_time = datetime.fromisoformat(body.scheduled_time.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid scheduled date/time format")

    # Ensure stored as UTC-naive for consistent comparisons
    scheduled_time = _ensure_utc_naive(scheduled_time)

    if scheduled_time <= datetime.utcnow():
        raise HTTPException(status_code=400, detail="Scheduled date and time must be in the future")

    # Prevent duplicate or overlapping sessions for either the teacher or the student
    new_start = scheduled_time
    new_end = scheduled_time + timedelta(minutes=body.duration_minutes)

    existing_docs = await _find_user_live_sessions(user.id) + await _find_user_live_sessions(body.student_id)
    seen_existing = set()
    for doc in existing_docs:
        doc_id = str(doc.get("_id"))
        if doc_id in seen_existing:
            continue
        seen_existing.add(doc_id)
        existing_ls = _decode_live_session(doc)
        if existing_ls is None:
            continue
        if _compute_effective_status(existing_ls) not in ("upcoming", "live"):
            continue
        existing_start = _ensure_utc_naive(existing_ls.scheduled_time)
        existing_end = existing_start + timedelta(minutes=existing_ls.duration_minutes)
        if new_start < existing_end and existing_start < new_end:
            if str(existing_ls.student_id) == str(body.student_id) and existing_start == new_start:
                raise HTTPException(status_code=409, detail="A duplicate session with this student is already scheduled at this time")
            raise HTTPException(status_code=409, detail="Scheduling conflict: another session overlaps this time slot")

    title = (body.title or "").strip() or None
    description = (body.description or "").strip() or None
    room_id = str(uuid.uuid4())

    ls = LiveSession(
        teacher_id=user.id,
        student_id=body.student_id,
        skill=skill_name,
        title=title,
        description=description,
        scheduled_time=scheduled_time,
        duration_minutes=body.duration_minutes,
        session_id=body.session_id,
        room_id=room_id,
    )
    await ls.insert()

    # create notification for the student
    from app.models.notification import Notification
    notif_label = title or f"{skill_name} session"
    notif = Notification(
        user_id=body.student_id,
        type="session_scheduled",
        title="Live session scheduled",
        message=f"{user.name} scheduled {notif_label} for {scheduled_time.strftime('%b %d, %Y at %I:%M %p')}",
        data={"live_session_id": str(ls.id)},
    )
    await notif.insert()

    return await _live_session_dict(ls, user)


def _status_transition_conflict(current_status: str, requested_status: str) -> str:
    """User-facing reason for a rejected live-session status transition."""
    if requested_status == "live":
        if current_status == "live":
            return "Class has already started"
        return "This session has already ended and cannot be restarted"

    if requested_status == "completed":
        if current_status == "scheduled":
            return "Class has not started yet"
        if current_status == "completed":
            return "Class has already ended"
        if current_status == "cancelled":
            return "This session was cancelled and cannot be completed"
        return "This session has expired and cannot be completed"

    if requested_status == "cancelled":
        if current_status == "live":
            return "Cannot cancel a class that is already live; end the class instead"
        if current_status == "completed":
            return "Class has already ended and cannot be cancelled"
        if current_status == "cancelled":
            return "This session has already been cancelled"
        return "This session has expired and cannot be cancelled"

    return "Invalid session status transition"


async def _reload_after_conflict(live_session_id: str, fallback: LiveSession) -> LiveSession:
    return await LiveSession.get(live_session_id) or fallback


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
    collection = LiveSession.get_motor_collection()
    session_oid = ObjectId(str(ls.id))

    if body.status == "live":
        now = datetime.utcnow()
        _append_event(ls, "class_started", user_id=user.id, when=now)
        updated = await collection.find_one_and_update(
            {"_id": session_oid, "status": "scheduled"},
            {
                "$set": {
                    "status": "live",
                    "recording_status": "recording",
                    "class_started_at": ls.class_started_at or now,
                    "updated_at": now,
                },
                "$push": {"events": {"$each": [ls.events[-1]], "$slice": -1000}},
            },
            return_document=ReturnDocument.AFTER,
        )
        if not updated:
            current = await _reload_after_conflict(live_session_id, ls)
            raise HTTPException(
                status_code=409,
                detail=_status_transition_conflict(current.status, "live"),
            )
        ls = await LiveSession.get(live_session_id)
        await classroom_manager.broadcast(room_id, {"type": "class_started", "from": str(user.id)})
        await classroom_manager.broadcast(room_id, {"type": "recording_status", "recording_status": "recording"})
    elif body.status == "completed":
        now = datetime.utcnow()
        _append_event(ls, "class_ended", user_id=user.id, when=now)
        updated = await collection.find_one_and_update(
            {"_id": session_oid, "status": "live"},
            {
                "$set": {
                    "status": "completed",
                    "recording_status": "idle",
                    "updated_at": now,
                },
                "$push": {"events": {"$each": [ls.events[-1]], "$slice": -1000}},
            },
            return_document=ReturnDocument.AFTER,
        )
        if not updated:
            current = await _reload_after_conflict(live_session_id, ls)
            raise HTTPException(
                status_code=409,
                detail=_status_transition_conflict(current.status, "completed"),
            )
        ls = await LiveSession.get(live_session_id)
        await end_session(live_session_id, "teacher_ended", user_id=user.id)
        ls = await LiveSession.get(live_session_id) or ls
        # Terminate the WebRTC room: notify the other participant and close their
        # signaling socket, and retire the room_id from the manager.
        await _close_classroom_room(
            room_id,
            message="The teacher has ended this class.",
            exclude=str(user.id),
        )
    else:
        updated = await collection.find_one_and_update(
            {"_id": session_oid, "status": "scheduled"},
            {"$set": {"status": "cancelled", "updated_at": datetime.utcnow()}},
            return_document=ReturnDocument.AFTER,
        )
        if not updated:
            current = await _reload_after_conflict(live_session_id, ls)
            raise HTTPException(
                status_code=409,
                detail=_status_transition_conflict(current.status, "cancelled"),
            )
        ls = await LiveSession.get(live_session_id)

    # notify the other participant
    from app.models.notification import Notification
    other_id = ls.student_id if user.id == ls.teacher_id else ls.teacher_id
    is_starting = body.status == "live"
    notif = Notification(
        user_id=other_id,
        type="session_started" if is_starting else "system",
        title="Live session started" if is_starting else f"Live session {body.status}",
        message=(
            f"{user.name} started the {ls.skill} session. Tap to join."
            if is_starting
            else f"The {ls.skill} session has been {body.status}"
        ),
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


async def _open_gridfs_stream(file_id_str: str):
    """Validate an ObjectId string and open its GridFS download stream."""
    try:
        file_id = ObjectId(file_id_str)
    except (InvalidId, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid media reference ID") from exc

    gridfs = get_gridfs_bucket()
    try:
        stream = await gridfs.open_download_stream(file_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail="Media file not found") from exc
    return stream


async def _read_gridfs_bytes(file_id_str: str) -> tuple[bytes, Optional[str]]:
    stream = await _open_gridfs_stream(file_id_str)
    meta = getattr(stream, "metadata", None)
    content_type = None
    if isinstance(meta, dict):
        content_type = meta.get("contentType") or meta.get("content_type")
    if not content_type:
        content_type = getattr(stream, "content_type", None)

    chunks = []
    try:
        while True:
            chunk = await stream.read(256 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    return b"".join(chunks), content_type


async def _load_session_snapshot_images(ls: LiveSession, tz_offset_minutes: int = 0) -> list[dict]:
    """Load captured screen-share snapshot bytes from GridFS for PDF rendering."""
    from app.services.session_notes import _format_iso_local

    snapshots = sorted(
        getattr(ls, "screen_snapshots", None) or [],
        key=lambda s: (s.get("offset_seconds") if isinstance(s.get("offset_seconds"), (int, float)) else 10**9),
    )
    images: list[dict] = []
    for idx, snap in enumerate(snapshots):
        file_id = snap.get("file_id")
        if not file_id:
            continue
        try:
            raw_bytes, _ = await _read_gridfs_bytes(str(file_id))
        except HTTPException:
            continue
        except Exception as exc:
            logger.warning("Session %s: failed reading snapshot %s: %s", ls.id, file_id, exc)
            continue
        if not raw_bytes:
            continue
        snap_type = snap.get("type") or "screen"
        raw_source = snap.get("source")
        capture_source = snap.get("capture_source") or (
            raw_source if raw_source in ("manual", "auto") else "auto"
        )
        images.append({
            "bytes": raw_bytes,
            "type": snap_type,
            "label": snap.get("label") or f"{'Whiteboard' if snap_type == 'whiteboard' else 'Shared Screen'} Snapshot #{idx + 1}",
            "source": capture_source,
            "offset_seconds": snap.get("offset_seconds"),
            "captured_at": _format_iso_local(snap.get("captured_at"), tz_offset_minutes) or str(snap.get("captured_at") or ""),
        })
    return images


def _parse_optional_int(raw: Optional[str]) -> Optional[int]:
    if raw is None or raw == "":
        return None
    try:
        val = int(float(raw))
        return val if val >= 0 else None
    except (TypeError, ValueError):
        return None


def _parse_optional_bool(raw: Optional[str]) -> Optional[bool]:
    if raw is None or raw == "":
        return None
    lowered = str(raw).strip().lower()
    if lowered in ("true", "1", "yes"):
        return True
    if lowered in ("false", "0", "no"):
        return False
    return None


def _clean_recording_upload_id(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    value = str(raw).strip()
    if not value:
        return None
    return value if re.fullmatch(r"[A-Za-z0-9_-]{6,64}", value) else ""


def _recording_content_type(
    file: UploadFile,
    fallback: Optional[str] = None,
    content: Optional[bytes] = None,
) -> Optional[str]:
    allowed = {
        "audio/webm",
        "audio/mp4",
        "audio/ogg",
        "video/webm",
        "video/mp4",
        "video/ogg",
    }
    # 1. Binary sniffing if content bytes are available
    if content and len(content) >= 4:
        # EBML magic header (\x1a\x45\xdf\xa3) -> WebM / Matroska
        if content.startswith(b"\x1a\x45\xdf\xa3"):
            if fallback and "audio" in fallback.lower():
                return fallback
            return "video/webm"
        # MP4 ftyp box at offset 4
        if len(content) >= 8 and content[4:8] == b"ftyp":
            if fallback and "audio" in fallback.lower():
                return fallback
            return "video/mp4"
        # OggS magic bytes
        if content.startswith(b"OggS"):
            if fallback and "audio" in fallback.lower():
                return fallback
            return "video/ogg"

    for raw in (file.content_type, fallback, "video/webm"):
        content_type = str(raw or "").strip()
        if not content_type:
            continue
        if content_type.split(";")[0].strip().lower() in allowed:
            return content_type
    return None


# ── Recording upload, access & streaming (GridFS) ────────────────

@router.post("/{live_session_id}/recording/upload")
async def upload_live_session_recording(
    live_session_id: str,
    file: UploadFile = File(...),
    duration_seconds: Optional[str] = Form(None),
    share_with_student: Optional[str] = Form(None),
    upload_id: Optional[str] = Form(None),
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    if user.id != ls.teacher_id:
        raise HTTPException(status_code=403, detail="Only the teacher can upload the classroom recording")

    if not file or not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")
    clean_upload_id = _clean_recording_upload_id(upload_id)
    if clean_upload_id == "":
        raise HTTPException(status_code=400, detail="Invalid upload_id")
    content_type = _recording_content_type(file)
    if not content_type:
        raise HTTPException(status_code=400, detail="Unsupported recording content type")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")

    lowered_ct = content_type.lower()
    ext = ".mp4" if "mp4" in lowered_ct else ".ogg" if "ogg" in lowered_ct else ".webm"
    logger.info(
        "Session %s: recording upload received (%d bytes, content_type=%s, filename=%s)",
        ls.id, len(content), content_type, file.filename,
    )
    gridfs = get_gridfs_bucket()
    file_id = await gridfs.upload_from_stream(
        f"recording_{ls.id}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}{ext}",
        content,
        metadata={"contentType": content_type, "session_id": str(ls.id), "kind": "recording"},
    )
    logger.info("Session %s: recording written to GridFS (file_id=%s)", ls.id, file_id)

    parsed_dur = _parse_optional_int(duration_seconds)
    parsed_shared = _parse_optional_bool(share_with_student)

    ls.recording_file_id = str(file_id)
    ls.recording_status = "idle"
    ls.recording_has_audio = None
    ls.recording_is_partial = False
    ls.recording_upload_id = None
    if parsed_dur is not None:
        ls.recording_duration_seconds = parsed_dur
    if parsed_shared is not None:
        ls.recording_shared_with_student = parsed_shared
    _append_event(
        ls,
        "recording_saved",
        user_id=user.id,
        file_id=str(file_id),
        duration_seconds=parsed_dur,
    )
    ls.updated_at = datetime.utcnow()
    await ls.save()

    if clean_upload_id:
        try:
            await video_processing.cleanup_recording_chunks(str(ls.id), clean_upload_id)
        except Exception:
            logger.exception("Session %s: failed to clean up recording chunks", ls.id)

    try:
        await video_processing.finalize_recording(str(ls.id))
        ls = await LiveSession.get(live_session_id) or ls
    except Exception:
        logger.exception("Session %s: failed to probe uploaded recording", ls.id)

    logger.info(
        "Session %s: recording_file_id set to %s (duration=%ss, shared=%s)",
        ls.id, ls.recording_file_id, ls.recording_duration_seconds,
        ls.recording_shared_with_student,
    )

    room_id = ls.room_id or str(ls.id)
    await classroom_manager.broadcast(room_id, {
        "type": "recording_status",
        "recording_status": "idle",
        "has_recording": True,
        "recording_duration_seconds": ls.recording_duration_seconds,
        "recording_has_audio": getattr(ls, "recording_has_audio", None),
        "recording_is_partial": bool(getattr(ls, "recording_is_partial", False)),
        "recording_shared_with_student": ls.recording_shared_with_student,
    })

    return await _live_session_dict(ls, user)


@router.post("/{live_session_id}/recording/chunk")
async def upload_live_session_recording_chunk(
    live_session_id: str,
    file: UploadFile = File(...),
    upload_id: str = Form(...),
    chunk_index: str = Form(...),
    duration_seconds: Optional[str] = Form(None),
    content_type: Optional[str] = Form(None),
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    if user.id != ls.teacher_id:
        raise HTTPException(status_code=403, detail="Only the teacher can upload the classroom recording")
    if ls.status not in ("live", "completed"):
        raise HTTPException(status_code=409, detail="Recording upload is closed for this session")

    clean_upload_id = _clean_recording_upload_id(upload_id)
    if not clean_upload_id:
        raise HTTPException(status_code=400, detail="Invalid upload_id")
    parsed_index = _parse_optional_int(chunk_index)
    if parsed_index is None or parsed_index > 100000:
        raise HTTPException(status_code=400, detail="Invalid chunk_index")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty recording chunk")

    clean_content_type = _recording_content_type(file, content_type, content=content)
    if not clean_content_type:
        raise HTTPException(status_code=400, detail="Unsupported recording content type")

    max_chunk = max(1, int(getattr(settings, "recording_chunk_max_bytes", 20 * 1024 * 1024) or 20 * 1024 * 1024))
    if len(content) > max_chunk:
        raise HTTPException(status_code=413, detail=f"Recording chunk exceeds {max_chunk} bytes")

    max_total = max(1, int(getattr(settings, "recording_max_bytes", 1024 * 1024 * 1024) or 1024 * 1024 * 1024))

    gridfs = get_gridfs_bucket()
    find = getattr(gridfs, "find", None)
    delete = getattr(gridfs, "delete", None)
    import inspect as _inspect
    if callable(find):
        cursor_all = find({
            "metadata.kind": "recording_chunk",
            "metadata.session_id": str(ls.id),
            "metadata.upload_id": clean_upload_id,
        })
        all_chunks = cursor_all.to_list(length=None) if hasattr(cursor_all, "to_list") else cursor_all
        if _inspect.isawaitable(all_chunks):
            all_chunks = await all_chunks
        current_total = sum(
            doc.get("length", 0)
            for doc in (all_chunks or [])
            if isinstance(doc, dict) and doc.get("metadata", {}).get("chunk_index") != parsed_index
        )
        if current_total + len(content) > max_total:
            raise HTTPException(
                status_code=413,
                detail=f"Total session recording size exceeds maximum allowed limit of {max_total} bytes",
            )

    if callable(find) and callable(delete):
        cursor = find({
            "metadata.kind": "recording_chunk",
            "metadata.session_id": str(ls.id),
            "metadata.upload_id": clean_upload_id,
            "metadata.chunk_index": parsed_index,
        })
        result = cursor.to_list(length=None) if hasattr(cursor, "to_list") else cursor
        if _inspect.isawaitable(result):
            result = await result
        for doc in result or []:
            if isinstance(doc, dict) and doc.get("_id") is not None:
                try:
                    delete_result = delete(doc["_id"])
                    if _inspect.isawaitable(delete_result):
                        await delete_result
                except Exception:
                    pass

    parsed_dur = _parse_optional_int(duration_seconds)
    file_id = await gridfs.upload_from_stream(
        f"recording_chunk_{ls.id}_{clean_upload_id}_{parsed_index}.bin",
        content,
        metadata={
            "contentType": clean_content_type,
            "kind": "recording_chunk",
            "session_id": str(ls.id),
            "upload_id": clean_upload_id,
            "chunk_index": parsed_index,
            "duration_seconds": parsed_dur,
        },
    )
    logger.info(
        "Session %s: recording chunk %s/%s stored (file_id=%s, %d bytes)",
        ls.id, clean_upload_id, parsed_index, file_id, len(content),
    )

    if getattr(settings, "notes_use_audio", False):
        try:
            from app.services import local_notes
            local_notes.schedule_chunk_transcription(str(ls.id), clean_upload_id, parsed_index, content)
        except Exception as exc:
            logger.debug("Session %s: background chunk transcription not scheduled: %s", ls.id, exc)

    if ls.recording_upload_id != clean_upload_id:
        ls.recording_has_audio = None
    ls.recording_status = "recording"
    ls.recording_upload_id = clean_upload_id
    ls.recording_is_partial = False
    if parsed_dur is not None:
        ls.recording_duration_seconds = max(parsed_dur, int(ls.recording_duration_seconds or 0))
    ls.updated_at = datetime.utcnow()
    await ls.save()

    return {
        "ok": True,
        "upload_id": clean_upload_id,
        "chunk_index": parsed_index,
        "received_bytes": len(content),
        "recording_status": ls.recording_status,
    }


@router.post("/{live_session_id}/recording/finalize")
async def finalize_live_session_recording(
    live_session_id: str,
    upload_id: Optional[str] = Form(None),
    duration_seconds: Optional[str] = Form(None),
    share_with_student: Optional[str] = Form(None),
    partial: Optional[str] = Form(None),
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    if user.id != ls.teacher_id:
        raise HTTPException(status_code=403, detail="Only the teacher can finalize the classroom recording")

    clean_upload_id = _clean_recording_upload_id(upload_id)
    if clean_upload_id == "":
        raise HTTPException(status_code=400, detail="Invalid upload_id")
    parsed_dur = _parse_optional_int(duration_seconds)
    parsed_shared = _parse_optional_bool(share_with_student)
    parsed_partial = bool(_parse_optional_bool(partial))

    try:
        result = await video_processing.finalize_recording(
            str(ls.id),
            upload_id=clean_upload_id,
            partial=parsed_partial,
            client_duration_seconds=parsed_dur,
        )
    except video_processing.SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Live session not found") from exc
    except video_processing.VideoProcessingError as exc:
        logger.exception("Session %s: recording finalize failed", ls.id)
        raise HTTPException(status_code=500, detail="Could not finalize recording") from exc

    ls = await LiveSession.get(live_session_id) or ls
    if parsed_shared is not None:
        ls.recording_shared_with_student = parsed_shared
        ls.updated_at = datetime.utcnow()
        await ls.save()
    if not ls.recording_file_id:
        raise HTTPException(status_code=404, detail="No recording chunks were uploaded")

    room_id = ls.room_id or str(ls.id)
    await classroom_manager.broadcast(room_id, {
        "type": "recording_status",
        "recording_status": ls.recording_status,
        "has_recording": True,
        "recording_duration_seconds": ls.recording_duration_seconds,
        "recording_has_audio": getattr(ls, "recording_has_audio", None),
        "recording_has_video": getattr(ls, "recording_has_video", None),
        "recording_width": getattr(ls, "recording_width", None),
        "recording_height": getattr(ls, "recording_height", None),
        "recording_size_bytes": getattr(ls, "recording_size_bytes", None),
        "recording_is_partial": bool(getattr(ls, "recording_is_partial", False)),
        "recording_shared_with_student": ls.recording_shared_with_student,
    })
    return await _live_session_dict(ls, user)


@router.put("/{live_session_id}/recording/access")
async def update_recording_access(
    live_session_id: str,
    body: RecordingAccessBody,
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    if user.id != ls.teacher_id:
        raise HTTPException(status_code=403, detail="Only the teacher can update recording access")

    ls.recording_shared_with_student = bool(body.shared_with_student)
    ls.updated_at = datetime.utcnow()
    await ls.save()
    return await _live_session_dict(ls, user)


@router.get("/{live_session_id}/recording")
async def stream_live_session_recording(
    live_session_id: str,
    request: Request,
    token: Optional[str] = Query(None),
    download: bool = Query(False),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(recording_bearer),
):
    """Stream the recorded classroom video from GridFS with HTTP Range support."""
    raw_token = None
    if credentials and credentials.credentials:
        raw_token = credentials.credentials
    elif token:
        raw_token = token
    elif "token" in request.query_params:
        raw_token = request.query_params["token"]

    if not raw_token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        payload = jwt.decode(
            raw_token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    user = await User.get(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    ls = await _require_participant(live_session_id, user)

    if user.id == ls.student_id and not getattr(ls, "recording_shared_with_student", True):
        raise HTTPException(status_code=403, detail="Recording access has not been shared with the learner")

    if not ls.recording_file_id:
        raise HTTPException(status_code=404, detail="No recording available for this session")

    stream = await _open_gridfs_stream(ls.recording_file_id)
    meta = getattr(stream, "metadata", None)
    content_type = None
    if isinstance(meta, dict):
        content_type = meta.get("contentType") or meta.get("content_type")
    if not content_type:
        content_type = getattr(stream, "content_type", None) or "video/webm"

    ext = ".mp4" if "mp4" in str(content_type).lower() else ".webm"
    disposition_type = "attachment" if download else "inline"
    filename = f"SkillSphere_Recording_{ls.id}{ext}"

    total_length = getattr(stream, "length", None)
    range_header = request.headers.get("range")

    async def _close_stream():
        close = getattr(stream, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    if range_header and isinstance(total_length, int) and total_length > 0:
        m = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
        if not m or (not m.group(1) and not m.group(2)):
            await _close_stream()
            raise HTTPException(
                status_code=416,
                detail="Invalid byte range",
                headers={"Content-Range": f"bytes */{total_length}"},
            )
        start_str, end_str = m.group(1), m.group(2)
        if start_str:
            start = int(start_str)
            end = int(end_str) if end_str else total_length - 1
        else:
            suffix = int(end_str)
            start = max(0, total_length - suffix)
            end = total_length - 1
        end = min(end, total_length - 1)
        if start < 0 or start > end or start >= total_length:
            await _close_stream()
            raise HTTPException(
                status_code=416,
                detail="Requested range not satisfiable",
                headers={"Content-Range": f"bytes */{total_length}"},
            )

        seek_fn = getattr(stream, "seek", None)
        if callable(seek_fn):
            import inspect
            res = seek_fn(start)
            if inspect.isawaitable(res):
                await res
        else:
            skipped = 0
            while skipped < start:
                chunk = await stream.read(min(256 * 1024, start - skipped))
                if not chunk:
                    break
                skipped += len(chunk)

        remaining = end - start + 1

        async def _iter_range():
            left = remaining
            try:
                while left > 0:
                    chunk = await stream.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    left -= len(chunk)
                    yield chunk
            finally:
                await _close_stream()

        return StreamingResponse(
            _iter_range(),
            status_code=206,
            media_type=content_type,
            headers={
                "Content-Range": f"bytes {start}-{end}/{total_length}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(remaining),
                "Content-Disposition": f'{disposition_type}; filename="{filename}"',
            },
        )

    async def _iter_full():
        try:
            while True:
                chunk = await stream.read(256 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            await _close_stream()

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'{disposition_type}; filename="{filename}"',
    }
    if isinstance(total_length, int) and total_length > 0:
        headers["Content-Length"] = str(total_length)

    return StreamingResponse(_iter_full(), media_type=content_type, headers=headers)


@router.get("/{live_session_id}/recording/download")
async def download_live_session_recording(
    live_session_id: str,
    request: Request,
    token: Optional[str] = Query(None),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(recording_bearer),
):
    return await stream_live_session_recording(
        live_session_id=live_session_id,
        request=request,
        token=token,
        download=True,
        credentials=credentials,
    )


# ── Screen-Share Snapshots ───────────────────────────────────────

@router.post("/{live_session_id}/presentation")
async def upload_session_presentation(
    live_session_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    """Upload the teacher's original PPTX/PDF so notes use the real slide content."""
    ls = await _require_participant(live_session_id, user)
    if user.id != ls.teacher_id:
        raise HTTPException(status_code=403, detail="Only the teacher can upload a presentation")
    if ls.status not in ("live", "completed"):
        raise HTTPException(status_code=409, detail="Presentation can only be uploaded for a live or completed class")

    from app.services.presentation_content import (
        MAX_PRESENTATION_BYTES,
        PresentationExtractionError,
        extract_presentation_content,
        presentation_kind,
    )

    filename = (file.filename or "").strip()
    try:
        presentation_kind(filename)
    except PresentationExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty presentation file")
    if len(raw_bytes) > MAX_PRESENTATION_BYTES:
        raise HTTPException(status_code=400, detail="Presentation exceeds the upload size limit")

    try:
        extraction = extract_presentation_content(filename, raw_bytes)
    except PresentationExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    gridfs = get_gridfs_bucket()
    old_file_id = getattr(ls, "presentation_file_id", None)
    file_id = await gridfs.upload_from_stream(
        f"presentation_{ls.id}_{uuid.uuid4().hex[:12]}{presentation_kind(filename)}",
        raw_bytes,
        metadata={
            "contentType": "application/octet-stream",
            "session_id": str(ls.id),
            "kind": "presentation",
            "filename": filename[:200],
        },
    )
    ls.presentation_file_id = str(file_id)
    ls.presentation_filename = extraction["filename"]
    ls.presentation_kind = extraction["kind"]
    ls.presentation_slide_count = extraction["slide_count"]
    ls.updated_at = datetime.utcnow()
    await ls.save()

    if old_file_id:
        try:
            await gridfs.delete(ObjectId(str(old_file_id)))
        except Exception:
            logger.debug("[presentation] could not delete previous upload %s", old_file_id)

    logger.info(
        "Session %s: stored presentation %s (%s, %d pages/slides)",
        ls.id, filename, extraction["kind"], extraction["slide_count"],
    )
    return {
        "file_id": str(file_id),
        "filename": extraction["filename"],
        "kind": extraction["kind"],
        "slide_count": extraction["slide_count"],
        "warnings": extraction.get("warnings") or [],
    }


@router.get("/{live_session_id}/presentation")
async def get_session_presentation(
    live_session_id: str,
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    if not getattr(ls, "presentation_file_id", None):
        raise HTTPException(status_code=404, detail="No presentation was uploaded for this session")
    return {
        "file_id": str(ls.presentation_file_id),
        "filename": getattr(ls, "presentation_filename", None),
        "kind": getattr(ls, "presentation_kind", None),
        "slide_count": getattr(ls, "presentation_slide_count", None),
    }


@router.post("/{live_session_id}/snapshots")
async def upload_screen_snapshot(
    live_session_id: str,
    file: UploadFile = File(...),
    label: Optional[str] = Form(None),
    source: str = Form("auto"),
    capture_source: Optional[str] = Form(None),
    snapshot_type: Optional[str] = Form(None, alias="type"),
    offset_seconds: Optional[str] = Form(None),
    t_offset_ms: Optional[str] = Form(None),
    client_snapshot_id: Optional[str] = Form(None),
    sequence: Optional[str] = Form(None),
    capture_role: Optional[str] = Form(None),
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    is_teacher = user.id == ls.teacher_id
    if not is_teacher:
        requested_type = str(snapshot_type or source or "screen").strip().lower()
        if requested_type == "whiteboard":
            raise HTTPException(status_code=403, detail="Only the teacher can capture whiteboard snapshots")
    if ls.status != "live":
        raise HTTPException(status_code=409, detail="Snapshots can only be captured while the class is live")

    snapshots = list(getattr(ls, "screen_snapshots", None) or [])
    clean_client_id = (client_snapshot_id or "").strip()[:120]

    def _snapshot_response(entry: dict) -> dict:
        snap_id_value = str(entry.get("id") or entry.get("file_id") or "")
        return {
            "id": snap_id_value,
            "file_id": str(entry.get("file_id") or ""),
            "sequence": entry.get("sequence"),
            "type": entry.get("type") or "screen",
            "source": entry.get("source") or "screen",
            "capture_source": entry.get("capture_source") or "auto",
            "capture_role": entry.get("capture_role") or "teacher",
            "session_id": entry.get("session_id") or str(ls.id),
            "image_id": entry.get("image_id") or snap_id_value,
            "upload_status": entry.get("upload_status") or "uploaded",
            "image_dimensions": entry.get("image_dimensions") or {},
            "sequence_number": entry.get("sequence_number") or entry.get("sequence"),
            "offset_seconds": entry.get("offset_seconds"),
            "t_offset_ms": entry.get("t_offset_ms"),
            "filename": entry.get("filename") or "",
            "label": entry.get("label") or "",
            "captured_at": entry.get("captured_at"),
            "width": entry.get("width"),
            "height": entry.get("height"),
            "image_url": f"/api/live-sessions/{ls.id}/snapshots/{snap_id_value}",
        }

    if clean_client_id:
        existing = next(
            (s for s in snapshots if str(s.get("client_snapshot_id") or "") == clean_client_id),
            None,
        )
        if existing is not None:
            return {
                "snapshot": _snapshot_response(existing),
                "snapshot_count": len(snapshots),
                "duplicate": True,
            }

    max_snapshots = max(1, int(getattr(settings, "max_snapshots_per_session", 600) or 600))
    if len(snapshots) >= max_snapshots:
        raise HTTPException(
            status_code=409,
            detail=f"Snapshot limit reached for this session ({max_snapshots})",
        )

    raw_source = str(source or "").strip().lower()
    raw_type = str(snapshot_type or "").strip().lower()
    if raw_source in ("screen", "whiteboard"):
        clean_type = raw_source
        trigger = str(capture_source or "auto").strip().lower()
    elif raw_source in ("manual", "auto"):
        trigger = raw_source
        clean_type = "whiteboard" if raw_type == "whiteboard" else "screen"
    else:
        clean_type = "whiteboard" if raw_type == "whiteboard" else "screen"
        trigger = str(capture_source or "auto").strip().lower()
    if clean_type not in ("screen", "whiteboard"):
        clean_type = "screen"
    if trigger not in ("manual", "auto"):
        trigger = "auto"

    parsed_offset = _parse_optional_int(offset_seconds)
    parsed_ms = _parse_optional_int(t_offset_ms)
    if parsed_ms is not None:
        parsed_offset = parsed_ms // 1000
    elif parsed_offset is not None:
        parsed_ms = parsed_offset * 1000
    else:
        parsed_offset = _offset_seconds(ls)
        if parsed_offset is not None:
            parsed_ms = parsed_offset * 1000

    if not file:
        raise HTTPException(status_code=400, detail="No snapshot image provided")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty snapshot file")
    max_bytes = max(1, int(getattr(settings, "max_snapshot_file_bytes", 5 * 1024 * 1024) or 5 * 1024 * 1024))
    if len(raw_bytes) > max_bytes:
        raise HTTPException(status_code=400, detail=f"Snapshot image exceeds {max_bytes // (1024 * 1024)} MB limit")

    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw_bytes)) as img:
            if str(img.format or "").upper() not in ("JPEG", "PNG"):
                raise ValueError("Unsupported snapshot format")
            rgb = img.convert("RGB")
            rgb.thumbnail((1440, 1440))
            width, height = rgb.size
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=85)
            jpeg_bytes = buf.getvalue()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid snapshot image file (expected JPEG or PNG)") from exc

    original_name = os.path.basename(str(file.filename or "").replace("\\", "/")).replace("\x00", "").strip()
    safe_filename = original_name[:120] or f"snapshot_{clean_type}_{uuid.uuid4().hex[:8]}.jpg"
    snap_id = uuid.uuid4().hex[:16]
    captured_at = datetime.utcnow().isoformat() + "Z"
    requested_sequence = _parse_optional_int(sequence)
    known_sequences = []
    for existing_snap in snapshots:
        try:
            known_sequences.append(int(existing_snap.get("sequence") or 0))
        except (TypeError, ValueError):
            continue
    next_sequence = max(known_sequences, default=0) + 1
    snap_sequence = requested_sequence if requested_sequence and requested_sequence > 0 else next_sequence
    default_label = (
        f"Whiteboard Snapshot #{snap_sequence}"
        if clean_type == "whiteboard"
        else f"Shared Screen Snapshot #{snap_sequence}"
    )
    clean_label = (label or "").strip()[:120] or default_label
    role = "teacher" if is_teacher else "student"

    gridfs = get_gridfs_bucket()
    file_id = await gridfs.upload_from_stream(
        f"snapshot_{clean_type}_{ls.id}_{snap_id}.jpg",
        jpeg_bytes,
        metadata={
            "contentType": "image/jpeg",
            "session_id": str(ls.id),
            "kind": "snapshot",
            "type": clean_type,
            "source": clean_type,
            "capture_source": trigger,
            "capture_role": role if is_teacher else "student",
            "client_snapshot_id": clean_client_id,
            "sequence": snap_sequence,
            "offset_seconds": parsed_offset,
            "t_offset_ms": parsed_ms,
            "captured_at": captured_at,
            "label": clean_label,
        },
    )
    logger.info(
        "Session %s: stored %s snapshot %s (file_id=%s, offset=%ss, %d bytes)",
        ls.id, clean_type, snap_id, file_id, parsed_offset, len(jpeg_bytes),
    )

    snap_entry = {
        "id": snap_id,
        "image_id": snap_id,
        "session_id": str(ls.id),
        "file_id": str(file_id),
        "sequence": snap_sequence,
        "sequence_number": snap_sequence,
        "client_snapshot_id": clean_client_id,
        "type": clean_type,
        "source": clean_type,
        "capture_source": trigger,
        "capture_role": role,
        "upload_status": "uploaded",
        "image_dimensions": {"width": width, "height": height},
        "offset_seconds": parsed_offset,
        "t_offset_ms": parsed_ms,
        "filename": safe_filename,
        "captured_at": captured_at,
        "captured_by": str(user.id),
        "label": clean_label,
        "content_type": "image/jpeg",
        "width": width,
        "height": height,
    }

    update_fields: dict[str, Any] = {"updated_at": datetime.utcnow()}
    if clean_type == "screen":
        update_fields["screen_share_used"] = True
    updated = await LiveSession.get_motor_collection().update_one(
        {"_id": ls.id, "status": "live"},
        {"$push": {"screen_snapshots": snap_entry}, "$set": update_fields},
    )
    if not updated.modified_count:
        delete = getattr(gridfs, "delete", None)
        if callable(delete):
            try:
                result = delete(file_id)
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                pass
        raise HTTPException(status_code=409, detail="Session ended before the snapshot could be saved")

    saved = await LiveSession.get_motor_collection().find_one(
        {"_id": ls.id}, {"screen_snapshots": 1}
    )
    snapshot_count = len(saved.get("screen_snapshots") or []) if saved else len(snapshots) + 1

    response_snap = _snapshot_response(snap_entry)

    room_id = ls.room_id or str(ls.id)
    await classroom_manager.broadcast(room_id, {
        "type": "snapshot_captured",
        "snapshot": response_snap,
        "snapshot_count": snapshot_count,
    })

    return {"snapshot": response_snap, "snapshot_count": snapshot_count}


@router.get("/{live_session_id}/snapshots")
async def list_screen_snapshots(
    live_session_id: str,
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    data = await _live_session_dict(ls, user)
    return {
        "screen_share_used": data["screen_share_used"],
        "snapshot_count": data["snapshot_count"],
        "snapshots": data["screen_snapshots"],
    }


@router.get("/{live_session_id}/snapshots/{snapshot_id}")
async def get_screen_snapshot_image(
    live_session_id: str,
    snapshot_id: str,
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    snapshots = getattr(ls, "screen_snapshots", None) or []
    match = next(
        (s for s in snapshots if str(s.get("id")) == snapshot_id or str(s.get("file_id")) == snapshot_id),
        None,
    )
    if not match or not match.get("file_id"):
        raise HTTPException(status_code=404, detail="Snapshot not found")

    raw_bytes, content_type = await _read_gridfs_bytes(str(match["file_id"]))
    if not raw_bytes:
        raise HTTPException(status_code=404, detail="Snapshot image is empty")

    return Response(
        content=raw_bytes,
        media_type=content_type or match.get("content_type") or "image/jpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.delete("/{live_session_id}/snapshots/{snapshot_id}")
async def delete_screen_snapshot(
    live_session_id: str,
    snapshot_id: str,
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    if user.id != ls.teacher_id:
        raise HTTPException(status_code=403, detail="Only the teacher can delete classroom snapshots")

    snapshots = list(getattr(ls, "screen_snapshots", None) or [])
    match = next(
        (
            s for s in snapshots
            if str(s.get("id")) == snapshot_id or str(s.get("file_id")) == snapshot_id
        ),
        None,
    )
    if match is None:
        raise HTTPException(status_code=404, detail="Snapshot not found")

    remaining = [
        s for s in snapshots
        if str(s.get("id")) != str(match.get("id"))
    ]
    ls.screen_snapshots = remaining
    ls.updated_at = datetime.utcnow()
    await ls.save()

    gridfs = get_gridfs_bucket()
    if gridfs is not None and match.get("file_id"):
        try:
            await gridfs.delete(ObjectId(str(match["file_id"])))
        except Exception as exc:
            logger.warning("Session %s: could not delete snapshot file %s: %s", ls.id, match["file_id"], exc)

    room_id = ls.room_id or str(ls.id)
    await classroom_manager.broadcast(room_id, {
        "type": "snapshot_deleted",
        "snapshot_id": str(match.get("id") or ""),
        "snapshot_count": len(remaining),
    })

    return {
        "deleted": True,
        "snapshot_id": str(match.get("id") or ""),
        "snapshot_count": len(remaining),
    }


# ── AI Session Notes ─────────────────────────────────────────────

def _effective_notes_status(ls: LiveSession) -> str:
    status = getattr(ls, "notes_status", "not_started") or "not_started"
    if status == "done":
        return "done"
    if status == "not_available":
        return "not_available"
    if getattr(ls, "notes_json", None) or getattr(ls, "ai_notes", None):
        return "done"
    if status in ("queued", "processing"):
        return status

    # Check if session is older than NOTES_STALE_DAYS with no recording and no notes
    stale_days = int(getattr(settings, "notes_stale_days", 7) or 7)
    threshold = datetime.utcnow() - timedelta(days=max(1, stale_days))
    session_time = (
        getattr(ls, "ended_at", None)
        or getattr(ls, "class_started_at", None)
        or getattr(ls, "scheduled_time", None)
        or getattr(ls, "created_at", None)
    )
    if session_time:
        if session_time.tzinfo:
            session_time = session_time.astimezone(timezone.utc).replace(tzinfo=None)
        if session_time < threshold and not getattr(ls, "recording_file_id", None):
            return "not_available"
    return status


def _notes_sources_view(ls: LiveSession) -> dict:
    stored = getattr(ls, "notes_sources", None) or {}
    use_audio = getattr(settings, "notes_use_audio", False)
    sources = {
        "screen": bool(stored.get("screen")),
        "whiteboard": bool(stored.get("whiteboard")),
        "chat": bool(stored.get("chat")),
        "presentation": bool(
            stored.get("presentation")
            or getattr(ls, "presentation_file_id", None)
        ),
    }
    if use_audio or "audio" in stored:
        sources["audio"] = bool(stored.get("audio"))
    if not any(sources.values()):
        snapshots = getattr(ls, "screen_snapshots", None) or []
        if use_audio:
            sources["audio"] = bool(
                getattr(ls, "recording_has_audio", None) or getattr(ls, "transcript", None)
            )
        sources["chat"] = bool(getattr(ls, "transcript", None))
        sources["screen"] = any((s.get("type") or "screen") != "whiteboard" for s in snapshots)
        sources["whiteboard"] = any((s.get("type") or "screen") == "whiteboard" for s in snapshots)
    if not use_audio and "audio" in sources and not stored.get("audio"):
        sources.pop("audio", None)
    return sources


@router.get("/{live_session_id}/notes/status")
async def get_session_notes_status(
    live_session_id: str,
    user: User = Depends(get_current_user),
):
    ls = await _require_participant(live_session_id, user)
    return {
        "status": _effective_notes_status(ls),
        "stage": getattr(ls, "notes_stage", None),
        "error": getattr(ls, "notes_error", None),
        "sources": _notes_sources_view(ls),
        "warnings": getattr(ls, "notes_warnings", None) or [],
        "timings": getattr(ls, "notes_timings", None) or {},
        "quality": getattr(ls, "notes_quality", None),
        "page_count": getattr(ls, "notes_page_count", None),
        "has_notes": bool(getattr(ls, "notes_pdf_gridfs_id", None) or getattr(ls, "notes_json", None)),
        "content_validation": getattr(ls, "notes_content_validation", None) or {},
        "snapshot_count": len(getattr(ls, "screen_snapshots", None) or []),
        "presentation": {
            "filename": getattr(ls, "presentation_filename", None),
            "kind": getattr(ls, "presentation_kind", None),
            "slide_count": getattr(ls, "presentation_slide_count", None),
        } if getattr(ls, "presentation_file_id", None) else None,
    }


@router.get("/{live_session_id}/notes")
async def get_session_notes(
    live_session_id: str,
    user: User = Depends(get_current_user),
    tz_offset_minutes: int = Query(0),
):
    ls = await _require_participant(live_session_id, user)
    status = _effective_notes_status(ls)

    if status in ("queued", "processing"):
        file_id = getattr(ls, "notes_pdf_gridfs_id", None)
        if file_id:
            return await _stream_stored_notes_pdf(str(file_id), _notes_pdf_download_name(ls))
        stage = getattr(ls, "notes_stage", None) or status
        raise HTTPException(
            status_code=409,
            detail=f"Notes are still being generated ({stage}). Please try again shortly.",
        )
    if status == "failed":
        raise HTTPException(
            status_code=500,
            detail=f"Notes generation failed: {getattr(ls, 'notes_error', None) or 'unknown error'}",
        )

    notes = getattr(ls, "notes_json", None)
    if not isinstance(notes, dict):
        notes = None
    if notes is None and ls.ai_notes:
        try:
            notes = json.loads(ls.ai_notes) if isinstance(ls.ai_notes, str) else ls.ai_notes
        except json.JSONDecodeError:
            notes = {"description": str(ls.ai_notes)}
    if not isinstance(notes, dict):
        notes = {"description": str(notes)} if notes else None

    if not notes:
        if status == "not_started":
            raise HTTPException(status_code=404, detail="No notes generated for this session")
        raise HTTPException(status_code=404, detail="Notes are not available for this session")

    from app.services.session_notes import basic_session_notes, enrich_session_notes

    notes = local_notes.ensure_notes_schema(notes)
    base = await basic_session_notes(ls, tz_offset_minutes)
    merged = {**base, **{k: v for k, v in notes.items() if k not in ("date", "time")}}
    enriched = await enrich_session_notes(
        ls, merged, tz_offset_minutes, viewer_is_teacher=(user.id == ls.teacher_id)
    )
    return {
        "notes": enriched,
        "skill": ls.skill,
        "status": "done" if status == "done" else status,
        "sources": _notes_sources_view(ls),
        "warnings": getattr(ls, "notes_warnings", None) or [],
    }


@router.put("/{live_session_id}/notes")
async def update_session_notes(
    live_session_id: str,
    body: UpdateNotesBody,
    user: User = Depends(get_current_user),
    tz_offset_minutes: int = Query(0),
):
    ls = await _require_participant(live_session_id, user)
    if _effective_notes_status(ls) not in ("done", "not_available", "not_started"):
        raise HTTPException(status_code=409, detail="Notes are still being generated; edit them after processing finishes.")

    existing = getattr(ls, "notes_json", None)
    if not isinstance(existing, dict):
        existing = {}
    editable_keys = {
        "summary",
        "key_concepts",
        "definitions",
        "key_points",
        "topics",
        "slide_notes",
        "formulas_or_code",
        "hints",
        "common_mistakes",
        "revision_points",
        "revision_questions",
        "next_steps",
    }
    incoming = body.notes if isinstance(body.notes, dict) else {}
    merged = dict(existing)
    for key in editable_keys:
        if key in incoming:
            merged[key] = incoming[key]

    merged = local_notes.ensure_notes_schema(merged)
    merged["notes_edited_by"] = str(user.id)
    merged["notes_edited_at"] = datetime.utcnow().isoformat() + "Z"

    pdf_id, pdf_warning, page_count = await local_notes._render_basic_notes_pdf(
        ls, merged, return_page_count=True
    )
    if pdf_id:
        old_pdf_id = getattr(ls, "notes_pdf_gridfs_id", None)
        ls.notes_pdf_gridfs_id = str(pdf_id)
        if page_count:
            ls.notes_page_count = int(page_count)
        if old_pdf_id and str(old_pdf_id) != str(pdf_id):
            try:
                gridfs = get_gridfs_bucket()
                if gridfs is not None:
                    await gridfs.delete(ObjectId(str(old_pdf_id)))
            except Exception as exc:
                logger.warning("Session %s: could not delete replaced notes PDF: %s", ls.id, exc)
    elif pdf_warning:
        raise HTTPException(status_code=500, detail=pdf_warning)

    ls.notes_json = merged
    ls.notes_status = "done"
    if getattr(ls, "notes_error", None):
        ls.notes_error = None
    ls.updated_at = datetime.utcnow()
    await ls.save()

    from app.services.session_notes import basic_session_notes, enrich_session_notes

    base = await basic_session_notes(ls, tz_offset_minutes)
    final_notes = {**base, **{k: v for k, v in merged.items() if k not in ("date", "time")}}
    enriched = await enrich_session_notes(
        ls, final_notes, tz_offset_minutes, viewer_is_teacher=(user.id == ls.teacher_id)
    )
    return {
        "notes": enriched,
        "skill": ls.skill,
        "status": "done",
        "sources": _notes_sources_view(ls),
        "warnings": getattr(ls, "notes_warnings", None) or [],
        "page_count": getattr(ls, "notes_page_count", None),
    }


async def _run_local_notes_pipeline(ls: LiveSession, tz_offset_minutes: int = 0) -> dict:
    """Run the fully-local notes pipeline for a live session.

    AUDIO -> Whisper (timed segments), SCREEN/WHITEBOARD -> OCR, CHAT -> the
    session transcript, SUMMARIZE -> Ollama map-reduce. Every stage degrades
    gracefully: a missing recording, unavailable Whisper/Ollama, or a missing
    OCR engine still yields notes built from whatever material is available.
    """
    from app.core.config import settings
    from app.services import local_notes
    from app.services.session_notes import basic_session_notes

    notes = await basic_session_notes(ls, tz_offset_minutes)

    plan = (getattr(ls, "description", None) or "").strip()
    if plan:
        notes["session_agenda"] = plan

    chat = [t for t in (getattr(ls, "transcript", None) or []) if isinstance(t, dict)]

    # ── AUDIO -> timed Whisper transcript ──
    transcript_segments: list[dict] = []
    if getattr(ls, "recording_file_id", None):
        video_path = audio_path = None
        try:
            logger.info("Session %s: notes stage transcribe (Whisper)", ls.id)
            video_path = await video_processing.download_recording_to_temp(str(ls.id))
            audio_path = await video_processing.extract_audio_from_video(video_path)
            result = await video_processing.transcribe_audio_segments(audio_path)
            transcript_segments = result.get("segments") or []
            logger.info("Session %s: transcript segments=%d", ls.id, len(transcript_segments))
        except Exception as exc:
            logger.warning(
                "Session %s: transcription unavailable (%s); continuing without audio",
                ls.id,
                exc,
            )
        finally:
            await video_processing.cleanup_temp_file(audio_path)
            await video_processing.cleanup_temp_file(video_path)

    # ── SCREEN / WHITEBOARD -> OCR ──
    snapshot_images = await _load_session_snapshot_images(ls, tz_offset_minutes)
    ocr: dict = {"screen_items": [], "whiteboard_text": "", "whiteboard_used": False, "images": []}
    if snapshot_images:
        try:
            logger.info("Session %s: notes stage OCR (%d snapshots)", ls.id, len(snapshot_images))
            ocr = await local_notes.extract_snapshot_text(snapshot_images)
        except Exception as exc:
            logger.warning("Session %s: OCR failed (%s); continuing without screen text", ls.id, exc)

    # ── SUMMARIZE -> Ollama map-reduce ──
    logger.info(
        "Session %s: notes stage summarize (model=%s)",
        ls.id,
        getattr(settings, "ollama_notes_model", "?"),
    )
    generated = await local_notes.summarize_session(
        skill=ls.skill,
        title=(getattr(ls, "title", None) or ""),
        plan=plan,
        transcript_segments=transcript_segments,
        screen_items=ocr.get("screen_items") or [],
        whiteboard_text=ocr.get("whiteboard_text") or "",
        whiteboard_used=bool(ocr.get("whiteboard_used")),
        chat=chat,
    )

    notes.update(generated)
    notes["transcript_available"] = bool(transcript_segments)
    notes["generated_by"] = "local"
    notes["model"] = getattr(settings, "ollama_notes_model", "") or ""
    return notes


@router.post("/{live_session_id}/notes/generate", status_code=202)
async def generate_session_notes(
    live_session_id: str,
    user: User = Depends(get_current_user),
    tz_offset_minutes: int = Query(0),
    force: bool = Query(False),
):
    """Queue the automatic notes job (idempotent).

    Only ``failed`` or ``not_started`` sessions start a new job. While queued or
    processing, or once done, the current status is returned unchanged.
    """
    ls = await _require_participant(live_session_id, user)

    queued_now, _ = await local_notes.enqueue_notes_job(str(ls.id), force=force)
    ls = await LiveSession.get(live_session_id) or ls
    return {
        "status": _effective_notes_status(ls),
        "stage": getattr(ls, "notes_stage", None),
        "error": getattr(ls, "notes_error", None),
        "sources": _notes_sources_view(ls),
        "warnings": getattr(ls, "notes_warnings", None) or [],
        "queued_now": bool(queued_now),
        "live_session_id": str(ls.id),
    }


@router.post("/{live_session_id}/notes/cancel")
async def cancel_session_notes(
    live_session_id: str,
    user: User = Depends(get_current_user),
):
    """Cancel a queued or processing notes job for this session. Accessible by teacher and learner."""
    ls = await _require_participant(live_session_id, user)
    oid = ObjectId(str(ls.id))
    from app.services.local_notes import cancel_notes_job

    task_cancelled = cancel_notes_job(str(ls.id))
    now = datetime.utcnow()
    res = await LiveSession.get_motor_collection().update_one(
        {"_id": oid, "notes_status": {"$in": ["queued", "processing"]}},
        {
            "$set": {
                "notes_status": "failed",
                "notes_stage": None,
                "notes_error": "Notes generation was cancelled by user.",
                "notes_finished_at": now,
                "updated_at": now,
            }
        },
    )
    refreshed = await LiveSession.get(live_session_id) or ls
    return {
        "status": _effective_notes_status(refreshed),
        "stage": getattr(refreshed, "notes_stage", None),
        "error": getattr(refreshed, "notes_error", None),
        "task_cancelled": task_cancelled,
        "modified": bool(res.modified_count),
    }


_notes_pdf_locks: dict[str, asyncio.Lock] = {}


def _notes_pdf_download_name(ls: LiveSession) -> str:
    from app.services.notes_pdf import notes_pdf_filename

    return notes_pdf_filename(
        getattr(ls, "skill", "") or "",
        getattr(ls, "ended_at", None) or getattr(ls, "scheduled_time", None),
    )


def _notes_pdf_headers(filename: str) -> dict:
    from urllib.parse import quote

    ascii_name = filename.encode("ascii", "ignore").decode("ascii").strip()
    if not ascii_name.lower().endswith(".pdf"):
        ascii_name = "SkillSphere-Notes-Session.pdf"
    encoded = quote(filename, safe="")
    return {
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded}",
        "Content-Type": "application/pdf",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }


async def _stream_stored_notes_pdf(file_id: str, filename: str):
    bucket = get_gridfs_bucket()
    if bucket is None:
        raise HTTPException(status_code=503, detail="Stored notes PDF storage is unavailable")
    try:
        oid = ObjectId(str(file_id))
    except (InvalidId, TypeError, ValueError) as exc:
        raise HTTPException(status_code=500, detail="Stored notes PDF reference is invalid") from exc
    try:
        stream = await bucket.open_download_stream(oid)
    except Exception as exc:
        logger.exception("Stored notes PDF %s could not be opened", file_id)
        raise HTTPException(status_code=500, detail="Stored notes PDF is unavailable") from exc

    total_length = getattr(stream, "length", None)
    headers = _notes_pdf_headers(filename)
    headers["ETag"] = f'"{file_id}"'
    headers["Cache-Control"] = "private, max-age=300"
    if isinstance(total_length, int) and total_length > 0:
        headers["Content-Length"] = str(total_length)

    async def _iter_pdf():
        try:
            while True:
                chunk = await stream.read(256 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

    return StreamingResponse(_iter_pdf(), media_type="application/pdf", headers=headers)


async def _lazy_render_legacy_notes_pdf(ls: LiveSession, user: User, tz_offset_minutes: int) -> Optional[str]:
    existing = getattr(ls, "notes_pdf_gridfs_id", None)
    if existing:
        return str(existing)
    if getattr(ls, "notes_json", None) or not getattr(ls, "ai_notes", None):
        return None

    lock = _notes_pdf_locks.setdefault(str(ls.id), asyncio.Lock())
    async with lock:
        refreshed = await LiveSession.get(str(ls.id))
        if refreshed is not None:
            ls = refreshed
        existing = getattr(ls, "notes_pdf_gridfs_id", None)
        if existing:
            return str(existing)
        if getattr(ls, "notes_json", None) or not getattr(ls, "ai_notes", None):
            return None

        from app.services.local_notes import ensure_notes_schema
        from app.services.notes_pdf import notes_pdf_filename, render_notes_pdf
        from app.services.session_notes import basic_session_notes, enrich_session_notes

        raw_notes = ls.ai_notes
        try:
            parsed = json.loads(raw_notes) if isinstance(raw_notes, str) else raw_notes
        except Exception:
            parsed = {"description": str(raw_notes)}
        if not isinstance(parsed, dict):
            parsed = {"description": str(parsed)}

        projection = ensure_notes_schema(parsed)
        base = await basic_session_notes(ls, tz_offset_minutes)
        merged = {**base, **{k: v for k, v in projection.items() if k not in ("date", "time")}}
        enriched = await enrich_session_notes(
            ls, merged, tz_offset_minutes, viewer_is_teacher=(user.id == ls.teacher_id)
        )
        enriched["sources"] = _notes_sources_view(ls)
        enriched["warnings"] = getattr(ls, "notes_warnings", None) or []
        try:
            pdf_bytes = await asyncio.to_thread(
                render_notes_pdf, enriched, getattr(ls, "skill", "") or ""
            )
        except Exception as exc:
            logger.exception("Session %s: legacy notes PDF rendering failed", ls.id)
            raise HTTPException(status_code=500, detail="Session notes PDF could not be rendered") from exc

        if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-") or len(pdf_bytes) < 100:
            raise HTTPException(status_code=500, detail="Session notes PDF rendering produced invalid output")

        bucket = get_gridfs_bucket()
        if bucket is None:
            raise HTTPException(status_code=503, detail="Stored notes PDF storage is unavailable")
        filename = notes_pdf_filename(
            getattr(ls, "skill", "") or "",
            getattr(ls, "ended_at", None) or getattr(ls, "scheduled_time", None),
        )
        file_id = await bucket.upload_from_stream(
            filename,
            pdf_bytes,
            metadata={"contentType": "application/pdf", "session_id": str(ls.id), "kind": "session_notes_pdf"},
        )
        ls.notes_pdf_gridfs_id = str(file_id)
        if not getattr(ls, "notes_json", None):
            ls.notes_json = enriched
        if not getattr(ls, "notes_sources", None):
            ls.notes_sources = _notes_sources_view(ls)
        ls.updated_at = datetime.utcnow()
        await ls.save()
        logger.info("Session %s: legacy notes PDF lazily rendered and stored (%d bytes)", ls.id, len(pdf_bytes))
        return str(file_id)


@router.get("/{live_session_id}/notes/pdf")
async def download_notes_pdf(
    live_session_id: str,
    user: User = Depends(get_current_user),
    tz_offset_minutes: int = Query(0),
):
    ls = await _require_participant(live_session_id, user)
    status = _effective_notes_status(ls)

    if status in ("queued", "processing"):
        file_id = getattr(ls, "notes_pdf_gridfs_id", None)
        if file_id:
            return await _stream_stored_notes_pdf(str(file_id), _notes_pdf_download_name(ls))
        stage = getattr(ls, "notes_stage", None) or status
        raise HTTPException(
            status_code=409,
            detail=f"Notes are still being generated ({stage}). Please try again shortly.",
        )
    if status == "failed":
        raise HTTPException(
            status_code=500,
            detail=f"Notes generation failed: {getattr(ls, 'notes_error', None) or 'unknown error'}",
        )

    file_id = getattr(ls, "notes_pdf_gridfs_id", None)
    if not file_id:
        file_id = await _lazy_render_legacy_notes_pdf(ls, user, tz_offset_minutes)
    if not file_id:
        if status == "not_started":
            raise HTTPException(status_code=409, detail="Session notes PDF is not available yet")
        raise HTTPException(status_code=409, detail="Session notes PDF is not available for this session")

    return await _stream_stored_notes_pdf(str(file_id), _notes_pdf_download_name(ls))


# ── Video → PDF (recorded session pipeline) ──────────────────────

def _safe_download_filename(skill: str, suffix: str = "video_notes.pdf") -> str:
    safe_skill = "".join(c if c.isalnum() or c in " -_" else "" for c in (skill or "")).strip()
    return f"{safe_skill}_{suffix}" if safe_skill else suffix


async def _cleanup_paths(*paths: str) -> None:
    """Background cleanup: remove temp files after the response has been sent."""
    for path in paths:
        if path:
            await video_processing.cleanup_temp_file(path)


@router.get("/{live_session_id}/video-notes/pdf")
@router.post("/{live_session_id}/video-notes/pdf")
async def download_video_notes_pdf(
    live_session_id: str,
    user: User = Depends(get_current_user),
    tz_offset_minutes: int = Query(0),
):
    return await download_notes_pdf(live_session_id, user, tz_offset_minutes)


# ── Classroom WebSocket ──────────────────────────────────────────

class ClassroomManager:
    def __init__(self):
        self.rooms: dict[str, dict[str, WebSocket]] = {}
        self.screen_shares: dict[str, dict[str, dict]] = {}
        self.camera_streams: dict[str, dict[str, str]] = {}

    async def join(self, room_id: str, user_id: str, ws: WebSocket):
        await ws.accept()
        room = self.rooms.setdefault(room_id, {})
        previous = room.get(user_id)
        room[user_id] = ws
        logger.info(
            "classroom ws accepted room=%s user=%s peer_count=%d",
            room_id,
            user_id,
            len(room),
        )
        if previous is not None and previous is not ws:
            logger.warning(
                "classroom ws duplicate connection room=%s user=%s: replacing active socket; "
                "the previous socket will now fail signaling sends",
                room_id,
                user_id,
            )

    def leave(self, room_id: str, user_id: str, ws: Optional[WebSocket] = None) -> tuple[bool, bool]:
        """Remove ``user_id`` if ``ws`` is the active connection (or ``ws`` is None).

        Returns ``(actually_left, was_sharing_screen)`` so reconnecting with a
        new socket before the old one finishes closing never removes the active
        connection or emits a spurious peer_left event.
        """
        room = self.rooms.get(room_id)
        if not room:
            return False, False
        if ws is not None and room.get(user_id) is not ws:
            return False, False

        room.pop(user_id, None)
        if not room:
            del self.rooms[room_id]

        was_sharing = False
        if room_id in self.screen_shares:
            prev = self.screen_shares[room_id].pop(user_id, None)
            was_sharing = bool(prev and prev.get("active"))
            if not self.screen_shares[room_id]:
                del self.screen_shares[room_id]

        if room_id in self.camera_streams:
            self.camera_streams[room_id].pop(user_id, None)
            if not self.camera_streams[room_id]:
                del self.camera_streams[room_id]

        return True, was_sharing

    def set_screen_share(
        self,
        room_id: str,
        user_id: str,
        active: bool,
        stream_id: Optional[str] = None,
        track_id: Optional[str] = None,
    ):
        if active:
            self.screen_shares.setdefault(room_id, {})[user_id] = {
                "from": user_id,
                "active": True,
                "stream_id": stream_id,
                "track_id": track_id,
            }
        else:
            if room_id in self.screen_shares:
                self.screen_shares[room_id].pop(user_id, None)
                if not self.screen_shares[room_id]:
                    del self.screen_shares[room_id]

    def get_active_screen_shares(self, room_id: str) -> list[dict]:
        return [
            dict(info)
            for info in self.screen_shares.get(room_id, {}).values()
            if info.get("active")
        ]

    def set_camera_stream(self, room_id: str, user_id: str, stream_id: Optional[str]):
        if stream_id:
            self.camera_streams.setdefault(room_id, {})[user_id] = stream_id

    def get_camera_streams(self, room_id: str) -> dict[str, str]:
        return dict(self.camera_streams.get(room_id, {}))

    async def broadcast(self, room_id: str, data: dict, exclude: str = None):
        room = self.rooms.get(room_id, {})
        for uid, ws in list(room.items()):
            if uid != exclude:
                try:
                    await ws.send_json(data)
                except Exception as exc:
                    logger.warning(
                        "classroom broadcast failed room=%s to=%s type=%s: %s",
                        room_id,
                        uid,
                        data.get("type"),
                        exc,
                    )

    async def send_to(self, room_id: str, user_id: str, data: dict):
        ws = self.rooms.get(room_id, {}).get(user_id)
        if not ws:
            logger.warning(
                "classroom send_to dropped room=%s to=%s type=%s: peer is not connected",
                room_id,
                user_id,
                data.get("type"),
            )
            return
        try:
            await ws.send_json(data)
        except Exception as exc:
            logger.warning(
                "classroom send_to failed room=%s to=%s type=%s: %s",
                room_id,
                user_id,
                data.get("type"),
                exc,
            )

    def peer_count(self, room_id: str) -> int:
        return len(self.rooms.get(room_id, {}))

    def peers(self, room_id: str) -> list[str]:
        return list(self.rooms.get(room_id, {}).keys())


classroom_manager = ClassroomManager()


async def _close_classroom_room(room_id: str, message: str, exclude: str = None):
    """Forcefully terminate a WebRTC classroom.

    Broadcasts ``session_ended`` to participants still connected, then closes
    their WebSocket signaling channel (code 4410 "Class ended"), so a completed
    session's room is fully torn down.
    """
    room = classroom_manager.rooms.get(room_id)
    if not room:
        classroom_manager.screen_shares.pop(room_id, None)
        classroom_manager.camera_streams.pop(room_id, None)
        return
    logger.info(
        "classroom closing room=%s peers=%d reason=%r exclude=%s",
        room_id,
        len(room),
        message,
        exclude,
    )
    for uid, ws in list(room.items()):
        if uid == exclude:
            continue
        try:
            await ws.send_json({"type": "session_ended", "from": exclude, "message": message})
            await ws.close(code=4410, reason="Class ended")
        except Exception:
            pass
    classroom_manager.rooms.pop(room_id, None)
    classroom_manager.screen_shares.pop(room_id, None)
    classroom_manager.camera_streams.pop(room_id, None)


_teacher_disconnect_tasks: dict[str, asyncio.Task] = {}


def _classroom_join_rejection(ls: Optional[LiveSession], user_id) -> Optional[tuple[int, str]]:
    """Return the WebSocket close code/reason when a user may not join."""
    if not ls or str(user_id) not in (str(ls.teacher_id), str(ls.student_id)):
        return 4003, "Not authorized"
    if ls.status in ("completed", "cancelled", "expired"):
        return 4004, "This session has already ended"
    if ls.status != "live":
        return 4409, "Class has not started"
    return None


def _cancel_teacher_disconnect_end(room_id: str) -> bool:
    task = _teacher_disconnect_tasks.pop(room_id, None)
    if task and not task.done():
        task.cancel()
        return True
    return False


async def _end_session_after_teacher_disconnect(
    live_session_id: str,
    room_id: str,
    teacher_id,
    grace_seconds: int,
) -> None:
    try:
        if grace_seconds > 0:
            await asyncio.sleep(grace_seconds)
        if str(teacher_id) in (classroom_manager.rooms.get(room_id) or {}):
            return
        ls = await LiveSession.get(live_session_id)
        if not ls or ls.status != "live":
            return
        _append_event(ls, "teacher_disconnect_timeout", user_id=teacher_id)
        ls.updated_at = datetime.utcnow()
        await ls.save()
        await end_session(
            live_session_id,
            "teacher_disconnect_timeout",
            user_id=teacher_id,
        )
        await _close_classroom_room(
            room_id,
            message="The teacher disconnected and the class has ended.",
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(
            "teacher disconnect grace failed session=%s room=%s",
            live_session_id,
            room_id,
        )
    finally:
        if _teacher_disconnect_tasks.get(room_id) is asyncio.current_task():
            _teacher_disconnect_tasks.pop(room_id, None)


def _schedule_teacher_disconnect_end(
    live_session_id: str,
    room_id: str,
    teacher_id,
    grace_seconds: int,
) -> asyncio.Task:
    _cancel_teacher_disconnect_end(room_id)
    task = asyncio.create_task(
        _end_session_after_teacher_disconnect(
            live_session_id,
            room_id,
            teacher_id,
            grace_seconds,
        )
    )
    _teacher_disconnect_tasks[room_id] = task
    return task


def _ice_summary(candidate) -> str:
    """Compact, non-sensitive summary of an ICE candidate for signal logs."""
    if not isinstance(candidate, dict):
        return "-"
    raw = candidate.get("candidate") or ""
    parts = raw.split()
    ctype = parts[parts.index("typ") + 1] if "typ" in parts and parts.index("typ") + 1 < len(parts) else "-"
    return f"mid={candidate.get('sdpMid')} mline={candidate.get('sdpMLineIndex')} type={ctype}"


@router.websocket("/ws/{live_session_id}/classroom")
async def classroom_ws(websocket: WebSocket, live_session_id: str):
    token = websocket.query_params.get("token")
    if not token:
        logger.warning("classroom ws rejected session=%s reason=missing_token", live_session_id)
        await websocket.close(code=4001, reason="Missing token")
        return

    from jose import jwt, JWTError

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        user_id = payload.get("sub")
    except JWTError:
        logger.warning("classroom ws rejected session=%s reason=invalid_token", live_session_id)
        await websocket.close(code=4001, reason="Invalid token")
        return

    if not user_id:
        logger.warning("classroom ws rejected session=%s reason=missing_sub", live_session_id)
        await websocket.close(code=4001, reason="Invalid token")
        return

    user = await User.get(user_id)
    if not user:
        logger.warning("classroom ws rejected session=%s user=%s reason=user_not_found", live_session_id, user_id)
        await websocket.close(code=4001, reason="User not found")
        return

    ls = await LiveSession.get(live_session_id)
    rejection = _classroom_join_rejection(ls, user_id)
    if rejection:
        code, reason = rejection
        logger.info(
            "classroom ws rejected session=%s user=%s code=%s reason=%s status=%s",
            live_session_id,
            user_id,
            code,
            reason,
            getattr(ls, "status", None),
        )
        await websocket.close(code=code, reason=reason)
        return

    room_id = ls.room_id or str(ls.id)
    if not ls.room_id:
        ls.room_id = room_id
        await ls.save()

    is_teacher = str(user.id) == str(ls.teacher_id)

    logger.info(
        "classroom ws connect session=%s room=%s user=%s role=%s status=%s client=%s",
        live_session_id,
        room_id,
        user_id,
        "teacher" if is_teacher else "student",
        ls.status,
        websocket.client,
    )

    await classroom_manager.join(room_id, user_id, websocket)

    if is_teacher and _cancel_teacher_disconnect_end(room_id):
        await classroom_manager.broadcast(
            room_id,
            {"type": "teacher_reconnected"},
            exclude=user_id,
        )

    # ── record attendance join ──
    now = datetime.utcnow()
    if not getattr(ls, "class_started_at", None):
        ls.class_started_at = now
    already_joined = any(str(a.get("user_id")) == str(user_id) for a in ls.attendance)
    if not already_joined:
        ls.attendance.append({
            "user_id": user_id,
            "join_time": now,
            "leave_time": None,
            "duration_seconds": 0,
        })
        _append_event(ls, "join", user_id=user_id, name=user.name, when=now)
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
            "class_started_at": _ensure_utc_naive(ls.class_started_at).isoformat() + "Z" if ls.class_started_at else None,
            "recording_duration_seconds": getattr(ls, "recording_duration_seconds", None),
            "recording_shared_with_student": bool(getattr(ls, "recording_shared_with_student", True)),
            "screen_shares": classroom_manager.get_active_screen_shares(room_id),
            "camera_streams": classroom_manager.get_camera_streams(room_id),
            "snapshot_count": len(getattr(ls, "screen_snapshots", None) or []),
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
                if msg_type == "ice-candidate":
                    logger.info(
                        "classroom signal type=ice-candidate room=%s from=%s to=%s %s",
                        room_id,
                        user_id,
                        target,
                        _ice_summary(data.get("candidate")),
                    )
                else:
                    sdp = data.get("sdp") or {}
                    logger.info(
                        "classroom signal type=%s room=%s from=%s to=%s sdp_type=%s camera_stream=%s screen_stream=%s screen_track=%s",
                        msg_type,
                        room_id,
                        user_id,
                        target,
                        sdp.get("type") if isinstance(sdp, dict) else None,
                        data.get("camera_stream_id"),
                        data.get("screen_stream_id"),
                        data.get("screen_track_id"),
                    )
                if target:
                    if data.get("camera_stream_id"):
                        classroom_manager.set_camera_stream(room_id, user_id, data.get("camera_stream_id"))
                    await classroom_manager.send_to(room_id, target, {
                        "type": msg_type,
                        "from": user_id,
                        "sdp": data.get("sdp"),
                        "candidate": data.get("candidate"),
                        "camera_stream_id": data.get("camera_stream_id"),
                        "screen_stream_id": data.get("screen_stream_id"),
                        "screen_track_id": data.get("screen_track_id"),
                    })
                else:
                    logger.warning(
                        "classroom signal dropped type=%s room=%s from=%s reason=missing_target",
                        msg_type,
                        room_id,
                        user_id,
                    )

            elif msg_type == "camera_info":
                stream_id = data.get("stream_id")
                classroom_manager.set_camera_stream(room_id, user_id, stream_id)
                await classroom_manager.broadcast(room_id, {
                    "type": "camera_info",
                    "from": user_id,
                    "stream_id": stream_id,
                    "audio_enabled": data.get("audio_enabled"),
                    "video_enabled": data.get("video_enabled"),
                }, exclude=user_id)

            # ── whiteboard events ──
            elif msg_type in ("wb_draw", "wb_erase", "wb_clear", "wb_undo", "wb_text"):
                await classroom_manager.broadcast(room_id, {
                    "type": msg_type,
                    "from": user_id,
                    "data": data.get("data"),
                }, exclude=user_id)

                if ls.whiteboard_actions == 0:
                    _append_event(ls, "whiteboard_used", user_id=user_id, name=user.name)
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
            elif msg_type in ("screen_share", "screen_share_started", "screen_share_stopped"):
                active = (
                    True
                    if msg_type == "screen_share_started"
                    else False
                    if msg_type == "screen_share_stopped"
                    else bool(data.get("active", True))
                )
                stream_id = data.get("stream_id") or data.get("streamId")
                track_id = data.get("track_id") or data.get("trackId")
                logger.info(
                    "classroom screen_share room=%s user=%s msg=%s active=%s stream_id=%s track_id=%s",
                    room_id,
                    user_id,
                    msg_type,
                    active,
                    stream_id,
                    track_id,
                )
                classroom_manager.set_screen_share(
                    room_id, user_id, active=active, stream_id=stream_id, track_id=track_id
                )
                if active:
                    if not getattr(ls, "screen_share_used", False):
                        ls.screen_share_used = True
                    _append_event(ls, "screen_share_started", user_id=user_id, name=user.name)
                else:
                    _append_event(ls, "screen_share_stopped", user_id=user_id, name=user.name)
                ls.updated_at = datetime.utcnow()
                await ls.save()

                await classroom_manager.broadcast(room_id, {
                    "type": msg_type,
                    "from": user_id,
                    "active": active,
                    "streamId": stream_id,
                    "stream_id": stream_id,
                    "track_id": track_id,
                }, exclude=user_id)

            # ── recording status (teacher only) ──
            elif msg_type == "recording_status":
                if is_teacher:
                    rec_status = "recording" if data.get("recording_status") == "recording" else "idle"
                    ls.recording_status = rec_status
                    dur = data.get("duration_seconds")
                    if isinstance(dur, (int, float)) and dur >= 0:
                        ls.recording_duration_seconds = int(dur)
                    ls.updated_at = datetime.utcnow()
                    await ls.save()
                    await classroom_manager.broadcast(room_id, {
                        "type": "recording_status",
                        "from": user_id,
                        "recording_status": rec_status,
                        "duration_seconds": ls.recording_duration_seconds,
                    })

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
                    if not ls.class_started_at:
                        ls.class_started_at = datetime.utcnow()
                    _append_event(ls, "class_started", user_id=user_id)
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
                    _append_event(ls, "class_ended", user_id=user_id)
                    await _finalize_live_session(ls)
                    await _close_classroom_room(
                        room_id,
                        message="The teacher has ended this class.",
                        exclude=user_id,
                    )

    except WebSocketDisconnect as exc:
        actually_left, was_sharing = classroom_manager.leave(room_id, user_id, ws=websocket)
        logger.info(
            "classroom ws disconnected room=%s user=%s code=%s reason=%r "
            "active_connection_removed=%s was_sharing=%s",
            room_id,
            user_id,
            getattr(exc, "code", None),
            getattr(exc, "reason", None),
            actually_left,
            was_sharing,
        )
        if actually_left:
            now = datetime.utcnow()
            for a in ls.attendance:
                if str(a.get("user_id")) == str(user_id) and a.get("leave_time") is None:
                    a["leave_time"] = now
                    join = a.get("join_time")
                    if isinstance(join, datetime):
                        a["duration_seconds"] = int((now - join).total_seconds())
            _append_event(ls, "leave", user_id=user_id, name=user.name, when=now)
            await ls.save()

            if was_sharing:
                await classroom_manager.broadcast(room_id, {
                    "type": "screen_share",
                    "from": user_id,
                    "active": False,
                })
            await classroom_manager.broadcast(room_id, {
                "type": "peer_left",
                "peer_id": user_id,
                "peer_count": classroom_manager.peer_count(room_id),
            })

            if is_teacher and ls.status == "live":
                grace_seconds = max(0, int(settings.teacher_disconnect_grace_seconds))
                await classroom_manager.broadcast(room_id, {
                    "type": "teacher_disconnected",
                    "grace_seconds": grace_seconds,
                    "message": "The teacher disconnected. The class will end if they do not return.",
                })
                _schedule_teacher_disconnect_end(
                    live_session_id,
                    room_id,
                    user_id,
                    grace_seconds,
                )
    except Exception as exc:
        logger.exception(
            "classroom ws error room=%s user=%s: %s",
            room_id,
            user_id,
            exc,
        )
        actually_left, was_sharing = classroom_manager.leave(room_id, user_id, ws=websocket)
        if actually_left and was_sharing:
            await classroom_manager.broadcast(room_id, {
                "type": "screen_share",
                "from": user_id,
                "active": False,
            })
