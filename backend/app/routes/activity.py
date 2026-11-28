from datetime import datetime, timezone, timedelta
from typing import Optional
from bson import ObjectId

from fastapi import APIRouter, Depends
from beanie.operators import In

from app.models.user import User
from app.models.session import Session
from app.models.match_request import MatchRequest
from app.models.chat import Chat, Message
from app.models.live_session import LiveSession
from app.core.security import get_current_user

router = APIRouter()


def _iso(dt: Optional[datetime]) -> Optional[str]:
    """Serialize a datetime as UTC-naive ISO with an explicit Z suffix.

    Timestamps are stored naive-UTC, so the ``Z`` lets browsers parse them as
    UTC instead of local time.
    """
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat() + "Z"


async def _user_brief(user_id):
    if not user_id:
        return {"id": "", "name": "Unknown", "profile_photo": None}
    try:
        oid = ObjectId(str(user_id))
        u = await User.get(oid)
        if u:
            return {
                "id": str(u.id),
                "name": u.name,
                "profile_photo": u.profile_photo,
            }
    except Exception:
        pass
    return {"id": str(user_id), "name": "Unknown", "profile_photo": None}


def _get_live_session_date(ls: LiveSession, status: str) -> datetime:
    """Return the true business event timestamp for a live session.

    Never uses ``updated_at`` because background workers (such as notes
    reconciliation and heartbeats) bump ``updated_at`` on old sessions, which
    falsely pulls them into 'Just now'.
    """
    if status == "completed":
        if ls.ended_at:
            return ls.ended_at
        leave_times = [
            a.get("leave_time")
            for a in (ls.attendance or [])
            if isinstance(a.get("leave_time"), datetime)
        ]
        if leave_times:
            return max(leave_times)
        if ls.scheduled_time:
            return ls.scheduled_time + timedelta(minutes=ls.duration_minutes or 30)
        return ls.created_at
    if status == "live":
        return ls.class_started_at or ls.scheduled_time or ls.created_at
    return ls.scheduled_time or ls.created_at


@router.get("")
async def recent_activity(
    limit: int = 30,
    user: User = Depends(get_current_user),
):
    """Recent activity for the current user, merged across all data sources.

    Unlike the old session-only history, this pulls from the sessions,
    live_sessions, match_requests, messages and resume collections so that every
    kind of user action surfaces in the "Recent Activity" feed accurately and
    in true chronological order.
    """
    uid = user.id
    activity = []

    # ── 1. live sessions (completed, live, or upcoming) ───────────────
    from app.routes.live_sessions import (
        _decode_live_session,
        _find_user_live_sessions,
        _compute_effective_status,
    )

    seen_ls = set()
    raw_docs = await _find_user_live_sessions(uid)
    for raw in raw_docs:
        ls = _decode_live_session(raw)
        if ls is None or str(ls.id) in seen_ls:
            continue
        seen_ls.add(str(ls.id))

        if str(ls.teacher_id) == str(ls.student_id):
            continue

        status = _compute_effective_status(ls)
        if status in ("cancelled", "expired"):
            # Do not show expired unattended sessions as active recent activities
            continue

        other_id = ls.student_id if str(ls.teacher_id) == str(uid) else ls.teacher_id
        other = await _user_brief(other_id)
        dt = _get_live_session_date(ls, status)

        if status == "completed":
            act_type = "live_session_completed"
            title = f"Completed live {ls.skill} session with {other['name']}"
        elif status == "live":
            act_type = "live_session_completed"
            title = f"Live {ls.skill} session with {other['name']} is in progress"
        else:
            act_type = "live_session_scheduled"
            title = f"Scheduled live {ls.skill} session with {other['name']}"

        score = ls.engagement_score
        if score is not None and 0 < score <= 10:
            score = round(score * 10, 1)

        activity.append({
            "id": f"live_{ls.id}",
            "type": act_type,
            "title": title,
            "link": f"/classroom/{ls.id}",
            "skill": ls.skill,
            "other_user": other,
            "engagement_score": score,
            "created_at": _iso(dt),
            "_dt": dt,
        })

    # ── 2. regular sessions (completed or scheduled) ─────────────────
    sessions = await Session.find(
        {"$or": [{"teacher_id": uid}, {"learner_id": uid}]}
    ).sort(-Session.created_at).limit(20).to_list()

    for s in sessions:
        if str(s.teacher_id) == str(s.learner_id):
            continue
        if s.status in ("cancelled", "no-show"):
            continue

        role = "teacher" if str(s.teacher_id) == str(uid) else "learner"
        other_id = s.learner_id if role == "teacher" else s.teacher_id
        other = await _user_brief(other_id)

        dt = s.scheduled_time or s.created_at
        act_type = "session_completed" if s.status == "completed" else "session_scheduled"
        title = (
            f"Completed {s.skill} session with {other['name']}"
            if s.status == "completed"
            else f"Scheduled {s.skill} session with {other['name']}"
        )
        activity.append({
            "id": f"session_{s.id}",
            "type": act_type,
            "title": title,
            "link": f"/session/{s.id}",
            "skill": s.skill,
            "other_user": other,
            "engagement_score": None,
            "created_at": _iso(dt),
            "_dt": dt,
        })

    # ── 3. match requests sent and received ──────────────────────────
    sent = await MatchRequest.find(
        MatchRequest.from_user_id == uid,
    ).sort(-MatchRequest.created_at).limit(20).to_list()
    received = await MatchRequest.find(
        MatchRequest.to_user_id == uid,
    ).sort(-MatchRequest.created_at).limit(20).to_list()

    for r in sent:
        if str(r.from_user_id) == str(r.to_user_id):
            continue
        other = await _user_brief(r.to_user_id)
        activity.append({
            "id": f"req_out_{r.id}",
            "type": "request_sent",
            "title": f"Sent {r.skill} match request to {other['name']}",
            "link": "/requests",
            "skill": r.skill,
            "other_user": other,
            "engagement_score": None,
            "created_at": _iso(r.created_at),
            "_dt": r.created_at,
        })

    for r in received:
        if str(r.from_user_id) == str(r.to_user_id):
            continue
        other = await _user_brief(r.from_user_id)
        activity.append({
            "id": f"req_in_{r.id}",
            "type": "request_received",
            "title": f"Received {r.skill} match request from {other['name']}",
            "link": "/requests",
            "skill": r.skill,
            "other_user": other,
            "engagement_score": None,
            "created_at": _iso(r.created_at),
            "_dt": r.created_at,
        })

    # ── 4. chat messages (latest per conversation) ───────────────────
    chats = await Chat.find({"participants": uid}).to_list()
    for c in chats:
        last_msg = (
            await Message.find(
                Message.chat_id == c.id,
                In(Message.message_type, ["text", "image", "file"]),
            )
            .sort(-Message.created_at)
            .first_or_none()
        )
        if not last_msg:
            continue

        other_id = next((p for p in c.participants if str(p) != str(uid)), None)
        other = await _user_brief(other_id) if other_id else None
        is_sent = str(last_msg.sender_id) == str(uid)
        label = {"image": "an image", "file": "a file"}.get(
            last_msg.message_type, "a message"
        )
        title = (
            f"Sent {label} to {other['name'] if other else 'someone'}"
            if is_sent
            else f"Received {label} from {other['name'] if other else 'someone'}"
        )
        activity.append({
            "id": f"msg_{last_msg.id}",
            "type": "message_sent" if is_sent else "message_received",
            "title": title,
            "link": f"/chat/{c.id}",
            "skill": c.skill,
            "other_user": other,
            "engagement_score": None,
            "created_at": _iso(last_msg.created_at),
            "_dt": last_msg.created_at,
        })

    # ── 5. resume analysis ───────────────────────────────────────────
    if user.resume_analysis_updated_at:
        activity.append({
            "id": "resume_analysis",
            "type": "resume_analyzed",
            "title": "Generated resume analysis",
            "link": "/resume-analyser",
            "skill": None,
            "other_user": None,
            "engagement_score": None,
            "created_at": _iso(user.resume_analysis_updated_at),
            "_dt": user.resume_analysis_updated_at,
        })

    # ── sort by real event time descending ───────────────────────────
    activity.sort(key=lambda a: a["_dt"] or datetime.min, reverse=True)
    for a in activity:
        del a["_dt"]

    return {"activity": activity[: max(1, min(limit, 50))]}
