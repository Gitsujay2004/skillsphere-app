from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends
from beanie.operators import In

from app.models.user import User
from app.models.session import Session
from app.models.match_request import MatchRequest
from app.models.chat import Chat, Message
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
    try:
        u = await User.get(user_id)
        if u:
            return {
                "id": str(u.id),
                "name": u.name,
                "profile_photo": u.profile_photo,
            }
    except Exception:
        pass
    return {"id": str(user_id), "name": "Unknown", "profile_photo": None}


@router.get("")
async def recent_activity(
    limit: int = 30,
    user: User = Depends(get_current_user),
):
    """Recent activity for the current user, merged across all data sources.

    Unlike the old session-only history, this pulls from the sessions,
    live_sessions, match_requests, messages and resume collections so that every
    kind of user action surfaces in the "Recent Activity" feed.
    """
    uid = user.id
    activity = []

    # ── completed regular sessions (teacher or learner) ──────────────
    as_teacher = await Session.find(
        Session.teacher_id == uid,
        Session.status == "completed",
    ).sort(-Session.updated_at).limit(20).to_list()
    as_learner = await Session.find(
        Session.learner_id == uid,
        Session.status == "completed",
    ).sort(-Session.updated_at).limit(20).to_list()

    for s, role in [(x, "teacher") for x in as_teacher] + [(x, "learner") for x in as_learner]:
        if str(s.teacher_id) == str(s.learner_id):
            continue
        other_id = s.learner_id if role == "teacher" else s.teacher_id
        other = await _user_brief(other_id)
        activity.append({
            "id": f"session_{s.id}",
            "type": "session_completed",
            "title": f"Completed {s.skill} session with {other['name']}",
            "link": f"/session/{s.id}",
            "skill": s.skill,
            "other_user": other,
            "engagement_score": None,
            "created_at": _iso(s.updated_at),
        })

    # ── live sessions (scheduled or completed, teacher or student) ────
    from app.routes.live_sessions import _decode_live_session, _find_user_live_sessions

    seen_ls = set()
    live_sessions = []
    for ls in (_decode_live_session(d) for d in await _find_user_live_sessions(uid)):
        if ls is not None and ls.id not in seen_ls:
            seen_ls.add(ls.id)
            live_sessions.append(ls)
    live_sessions.sort(key=lambda s: s.updated_at or s.created_at, reverse=True)
    live_sessions = live_sessions[:20]

    for ls in live_sessions:
        if str(ls.teacher_id) == str(ls.student_id):
            continue
        other_id = ls.student_id if ls.teacher_id == uid else ls.teacher_id
        other = await _user_brief(other_id)
        completed = ls.status == "completed"
        activity.append({
            "id": f"live_{ls.id}",
            "type": "live_session_completed" if completed else "live_session_scheduled",
            "title": (
                f"Completed live {ls.skill} session with {other['name']}"
                if completed else
                f"Scheduled live {ls.skill} session with {other['name']}"
            ),
            "link": f"/classroom/{ls.id}",
            "skill": ls.skill,
            "other_user": other,
            "engagement_score": ls.engagement_score,
            "created_at": _iso(ls.updated_at if completed else ls.created_at),
        })

    # ── match requests sent and received ─────────────────────────────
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
        })

    # ── chat messages the user sent ──────────────────────────────────
    msgs = await Message.find(
        Message.sender_id == uid,
        In(Message.message_type, ["text", "image", "file"]),
    ).sort(-Message.created_at).limit(20).to_list()

    for m in msgs:
        chat = await Chat.get(m.chat_id)
        if not chat:
            continue
        other_id = next((p for p in chat.participants if p != uid), None)
        other = await _user_brief(other_id) if other_id is not None else None
        label = {"image": "an image", "file": "a file"}.get(m.message_type, "a message")
        activity.append({
            "id": f"msg_{m.id}",
            "type": "message_sent",
            "title": f"Sent {label} to {other['name'] if other else 'someone'}",
            "link": f"/chat/{m.chat_id}",
            "skill": chat.skill,
            "other_user": other,
            "engagement_score": None,
            "created_at": _iso(m.created_at),
        })

    # ── resume analysis ──────────────────────────────────────────────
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
        })

    activity.sort(key=lambda a: a["created_at"] or "", reverse=True)

    return {"activity": activity[: max(1, min(limit, 50))]}
