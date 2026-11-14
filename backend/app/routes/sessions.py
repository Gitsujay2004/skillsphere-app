import json
from datetime import datetime
from typing import Optional, Literal

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from app.models.user import User
from app.models.session import Session
from app.models.chat import Chat, find_chat_by_pair
from app.models.review import Review
from app.core.security import get_current_user

router = APIRouter()


class UpdateStatusBody(BaseModel):
    status: Literal["completed", "no-show", "cancelled"]
    reason: Optional[str] = None


class PracticeTaskBody(BaseModel):
    practice_task: str


class PracticeSubmitBody(BaseModel):
    practice_submission: str


class PracticeReviewBody(BaseModel):
    practice_feedback: str
    practice_reviewed: bool = True


class ReviewBody(BaseModel):
    rating: int
    feedback_text: str = ""


# ── helpers ───────────────────────────────────────────────────────

async def _require_participant(session_id: str, user: User) -> Session:
    session = await Session.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if user.id not in (session.teacher_id, session.learner_id):
        raise HTTPException(status_code=403, detail="Not a participant of this session")
    return session


async def _session_dict(session: Session, user: User) -> dict:
    is_teacher = str(user.id) == str(session.teacher_id)

    existing_review = await Review.find_one(
        Review.session_id == session.id,
        Review.from_user_id == user.id,
    )

    return {
        "id": str(session.id),
        "skill": session.skill,
        "status": session.status,
        "scheduled_time": session.scheduled_time.isoformat() if session.scheduled_time else None,
        "teacher_id": str(session.teacher_id),
        "learner_id": str(session.learner_id),
        "my_role": "teacher" if is_teacher else "learner",
        "notes": session.notes,
        "practice_task": session.practice_task,
        "practice_submission": session.practice_submission,
        "practice_reviewed": session.practice_reviewed,
        "practice_feedback": session.practice_feedback,
        "cancellation_reason": session.cancellation_reason,
        "has_reviewed": existing_review is not None,
        "created_at": session.created_at.isoformat(),
        "updated_at": session.updated_at.isoformat(),
    }


# ── REST ──────────────────────────────────────────────────────────

@router.get("/stats")
async def session_stats(user: User = Depends(get_current_user)):
    """Per-user dashboard stats.

    Everything is scoped to the CURRENT logged-in user (``user.id``), never a
    shared/default response. ``total_sessions_completed`` covers the user's
    completed 1:1 sessions (created from an accepted match request) AND their
    completed live classroom sessions, so the "Sessions" card reflects every
    real session they participated in.
    """
    uid = user.id
    uid_str = str(uid)

    # ── 1:1 sessions (match-connection sessions) ──
    # Match the id in BOTH its ObjectId and plain hex-string form, like
    # _find_user_live_sessions / find_accepted_connection do: records from
    # seed/test/migrated data sometimes persist ids as hex strings and (being
    # a typed Beanie query) silently miss an ObjectId-only match.
    session_collection = Session.get_motor_collection()
    raw_sessions = [
        doc async for doc in session_collection.find({
            "status": "completed",
            "$or": [
                {"teacher_id": {"$in": [uid, uid_str]}},
                {"learner_id": {"$in": [uid, uid_str]}},
            ],
        })
    ]

    sessions_as_learner = 0
    sessions_as_teacher = 0
    counted_session_ids = set()  # dedupe linked live sessions against these
    for doc in raw_sessions:
        if str(doc.get("teacher_id")) == str(doc.get("learner_id")):
            continue  # never count a user against themselves
        counted_session_ids.add(str(doc.get("_id")))
        if str(doc.get("learner_id")) == uid_str:
            sessions_as_learner += 1
        elif str(doc.get("teacher_id")) == uid_str:
            sessions_as_teacher += 1

    from app.services.skill_progress import unique_skill_names

    taught_skills = sorted(unique_skill_names(
        doc.get("skill") for doc in raw_sessions
        if doc.get("skill")
        and str(doc.get("teacher_id")) == uid_str
        and str(doc.get("teacher_id")) != str(doc.get("learner_id"))
    ), key=str.lower)

    # ── Live classroom sessions — count the completed ones too ──
    from app.routes.live_sessions import (
        _compute_effective_status,
        _decode_live_session,
        _find_user_live_sessions,
    )

    for doc in await _find_user_live_sessions(uid):
        ls = _decode_live_session(doc)
        if ls is None:
            continue
        if str(ls.teacher_id) == str(ls.student_id):
            continue
        if _compute_effective_status(ls) != "completed":
            continue
        # A live session that is simply the delivery of an already-counted 1:1
        # session (linked via session_id) counts once, not twice.
        if ls.session_id is not None and str(ls.session_id) in counted_session_ids:
            continue
        if ls.teacher_id == uid:
            sessions_as_teacher += 1
            taught_skills = sorted(unique_skill_names([*taught_skills, ls.skill]), key=str.lower)
        elif ls.student_id == uid:
            sessions_as_learner += 1

    from app.models.skill_progress import SkillProgress
    acquired = await SkillProgress.find(
        SkillProgress.user_id == user.id,
        SkillProgress.status == "completed",
    ).to_list()
    acquired_skills = sorted(
        unique_skill_names(p.skill_name for p in acquired),
        key=str.lower,
    )

    # The active learning list is the source of truth for the "Learning" card.
    # Progress documents can be missing (legacy/seeded skills) or stale (a
    # session saved under an alias such as "java programing"), so counting
    # in_progress documents here made the Dashboard disagree with Skills.
    acquired_keys = {name.lower() for name in acquired_skills}
    in_progress_skills = sorted(
        (
            name for name in unique_skill_names(user.skills_learning)
            if name.lower() not in acquired_keys
        ),
        key=str.lower,
    )

    return {
        "skills_learned_count": len(acquired_skills),
        "skills_learned": acquired_skills,
        "skills_in_progress_count": len(in_progress_skills),
        "skills_in_progress": in_progress_skills,
        "sessions_completed_as_learner": sessions_as_learner,
        "skills_taught_count": len(taught_skills),
        "skills_taught": taught_skills,
        "sessions_completed_as_teacher": sessions_as_teacher,
        "total_sessions_completed": sessions_as_learner + sessions_as_teacher,
    }


@router.get("/history")
async def session_history(
    skill: Optional[str] = None,
    role: Optional[str] = None,
    user: User = Depends(get_current_user),
):
    uid = user.id

    as_teacher = await Session.find(
        Session.teacher_id == uid,
        Session.status == "completed",
    ).to_list()

    as_learner = await Session.find(
        Session.learner_id == uid,
        Session.status == "completed",
    ).to_list()

    entries = []
    for s in as_teacher:
        if str(s.teacher_id) == str(s.learner_id):
            continue
        entries.append({"session": s, "my_role": "teacher"})
    for s in as_learner:
        if str(s.teacher_id) == str(s.learner_id):
            continue
        entries.append({"session": s, "my_role": "learner"})

    if role == "teacher":
        entries = [e for e in entries if e["my_role"] == "teacher"]
    elif role == "learner":
        entries = [e for e in entries if e["my_role"] == "learner"]

    if skill:
        entries = [e for e in entries if e["session"].skill.lower() == skill.lower()]

    entries.sort(key=lambda e: e["session"].created_at, reverse=True)

    results = []
    for e in entries:
        s = e["session"]
        other_id = s.learner_id if e["my_role"] == "teacher" else s.teacher_id
        other = await User.get(other_id)

        review_from_me = await Review.find_one(
            Review.session_id == s.id,
            Review.from_user_id == uid,
        )
        review_for_me = await Review.find_one(
            Review.session_id == s.id,
            Review.to_user_id == uid,
        )

        results.append({
            "id": str(s.id),
            "skill": s.skill,
            "my_role": e["my_role"],
            "other_user": {
                "id": str(other.id) if other else str(other_id),
                "name": other.name if other else "Unknown",
                "profile_photo": other.profile_photo if other else None,
            },
            "review_from_me": {
                "rating": review_from_me.rating,
                "feedback_text": review_from_me.feedback_text,
            } if review_from_me else None,
            "review_for_me": {
                "rating": review_for_me.rating,
                "feedback_text": review_for_me.feedback_text,
            } if review_for_me else None,
            "created_at": s.created_at.isoformat(),
        })

    return {"history": results}


@router.get("/progress/recommendations")
async def get_recommendations(user: User = Depends(get_current_user)):
    from app.services.progress import get_ai_recommendations
    result = await get_ai_recommendations(user)
    return result


@router.post("/progress/recommendations")
async def refresh_recommendations(user: User = Depends(get_current_user)):
    from app.services.progress import get_ai_recommendations
    user.cached_recommendations = None
    user.recommendations_updated_at = None
    await user.save()
    result = await get_ai_recommendations(user)
    return result


@router.get("")
async def list_sessions(user: User = Depends(get_current_user)):
    uid = user.id
    uid_str = str(uid)
    raw_docs = [
        doc async for doc in Session.get_motor_collection().find({
            "$or": [
                {"teacher_id": {"$in": [uid, uid_str]}},
                {"learner_id": {"$in": [uid, uid_str]}},
            ]
        })
    ]

    seen = set()
    sessions = []
    for doc in raw_docs:
        sid = str(doc.get("_id"))
        if sid in seen:
            continue
        if str(doc.get("teacher_id")) == str(doc.get("learner_id")):
            continue
        data = dict(doc)
        if not data.get("match_request_id"):
            data["match_request_id"] = data.get("_id")
        if data.get("notes") is None:
            data["notes"] = ""
        if data.get("practice_reviewed") is None:
            data["practice_reviewed"] = False
        if not data.get("created_at"):
            data["created_at"] = datetime.utcnow()
        if not data.get("updated_at"):
            data["updated_at"] = data["created_at"]
        try:
            s = Session.model_validate(data)
        except Exception:
            continue
        seen.add(sid)
        sessions.append(s)

    sessions.sort(key=lambda s: s.created_at, reverse=True)

    results = []
    for s in sessions:
        other_id = s.learner_id if str(user.id) == str(s.teacher_id) else s.teacher_id
        try:
            other = await User.get(str(other_id))
        except Exception:
            other = None
        entry = await _session_dict(s, user)
        entry["other_user"] = {
            "id": str(other.id) if other else str(other_id),
            "name": other.name if other else "Unknown",
            "profile_photo": other.profile_photo if other else None,
        }
        results.append(entry)

    return {"sessions": results}


@router.get("/{session_id}")
async def get_session(session_id: str, user: User = Depends(get_current_user)):
    session = await _require_participant(session_id, user)

    other_id = session.learner_id if user.id == session.teacher_id else session.teacher_id
    other = await User.get(other_id)

    teacher = await User.get(session.teacher_id)

    chat = await Chat.find_one(Chat.session_id == session.id)
    if not chat:
        # Fall back to the shared conversation for this user pair, so a session
        # whose per-session chat was merged still links to the right thread.
        chat = await find_chat_by_pair(session.teacher_id, session.learner_id)

    result = await _session_dict(session, user)
    result["other_user"] = {
        "id": str(other.id) if other else str(other_id),
        "name": other.name if other else "Unknown",
        "profile_photo": other.profile_photo if other else None,
    }
    result["teacher"] = {
        "id": str(teacher.id) if teacher else str(session.teacher_id),
        "name": teacher.name if teacher else "Unknown",
    }
    result["chat_id"] = str(chat.id) if chat else None

    return result


@router.put("/{session_id}/status")
async def update_status(
    session_id: str,
    body: UpdateStatusBody,
    user: User = Depends(get_current_user),
):
    session = await _require_participant(session_id, user)

    if session.status != "scheduled":
        raise HTTPException(status_code=400, detail=f"Session is already {session.status}")

    session.status = body.status
    if body.reason:
        session.cancellation_reason = body.reason
    session.updated_at = datetime.utcnow()
    await session.save()

    return _session_dict(session, user)


@router.put("/{session_id}/practice-task")
async def set_practice_task(
    session_id: str,
    body: PracticeTaskBody,
    user: User = Depends(get_current_user),
):
    session = await _require_participant(session_id, user)

    if user.id != session.teacher_id:
        raise HTTPException(status_code=403, detail="Only the teacher can assign practice tasks")

    session.practice_task = body.practice_task
    session.updated_at = datetime.utcnow()
    await session.save()

    return await _session_dict(session, user)


@router.put("/{session_id}/practice-submit")
async def submit_practice(
    session_id: str,
    body: PracticeSubmitBody,
    user: User = Depends(get_current_user),
):
    session = await _require_participant(session_id, user)

    if user.id != session.learner_id:
        raise HTTPException(status_code=403, detail="Only the learner can submit practice")

    if not session.practice_task:
        raise HTTPException(status_code=400, detail="No practice task assigned yet")

    session.practice_submission = body.practice_submission
    session.practice_reviewed = False
    session.practice_feedback = None
    session.updated_at = datetime.utcnow()
    await session.save()

    return await _session_dict(session, user)


@router.put("/{session_id}/practice-review")
async def review_practice(
    session_id: str,
    body: PracticeReviewBody,
    user: User = Depends(get_current_user),
):
    session = await _require_participant(session_id, user)

    if user.id != session.teacher_id:
        raise HTTPException(status_code=403, detail="Only the teacher can review practice")

    if not session.practice_submission:
        raise HTTPException(status_code=400, detail="No submission to review yet")

    session.practice_feedback = body.practice_feedback
    session.practice_reviewed = body.practice_reviewed
    session.updated_at = datetime.utcnow()
    await session.save()

    return await _session_dict(session, user)


@router.post("/{session_id}/review", status_code=201)
async def submit_review(
    session_id: str,
    body: ReviewBody,
    user: User = Depends(get_current_user),
):
    session = await _require_participant(session_id, user)

    if session.status != "completed":
        raise HTTPException(status_code=400, detail="Can only review completed sessions")

    existing = await Review.find_one(
        Review.session_id == session.id,
        Review.from_user_id == user.id,
    )
    if existing:
        raise HTTPException(status_code=400, detail="You have already reviewed this session")

    if body.rating < 1 or body.rating > 5:
        raise HTTPException(status_code=400, detail="Rating must be between 1 and 5")

    to_user_id = session.teacher_id if user.id == session.learner_id else session.learner_id

    review = Review(
        session_id=session.id,
        from_user_id=user.id,
        to_user_id=to_user_id,
        skill=session.skill,
        rating=body.rating,
        feedback_text=body.feedback_text,
    )
    await review.insert()

    from app.services.rating import recalculate_skill_rating
    new_avg = await recalculate_skill_rating(to_user_id, session.skill)

    return {
        "id": str(review.id),
        "rating": review.rating,
        "skill": review.skill,
        "rating_avg": new_avg,
        "message": "Review submitted",
    }


# ── WebRTC signaling WebSocket ────────────────────────────────────

class SignalManager:
    def __init__(self):
        self.rooms: dict[str, dict[str, WebSocket]] = {}

    async def join(self, session_id: str, user_id: str, ws: WebSocket):
        await ws.accept()
        self.rooms.setdefault(session_id, {})[user_id] = ws

    def leave(self, session_id: str, user_id: str):
        if session_id in self.rooms:
            self.rooms[session_id].pop(user_id, None)
            if not self.rooms[session_id]:
                del self.rooms[session_id]

    async def send_to_peer(self, session_id: str, from_user: str, data: dict):
        room = self.rooms.get(session_id, {})
        for uid, ws in room.items():
            if uid != from_user:
                try:
                    await ws.send_json(data)
                except Exception:
                    pass

    def peer_count(self, session_id: str) -> int:
        return len(self.rooms.get(session_id, {}))


signal_manager = SignalManager()


@router.websocket("/ws/{session_id}/signal")
async def session_signal(websocket: WebSocket, session_id: str):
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

    session = await Session.get(session_id)
    if not session or user.id not in (session.teacher_id, session.learner_id):
        await websocket.close(code=4003, reason="Not authorized")
        return

    await signal_manager.join(session_id, user_id, websocket)

    try:
        await websocket.send_json({
            "type": "peer_count",
            "count": signal_manager.peer_count(session_id),
        })

        await signal_manager.send_to_peer(session_id, user_id, {
            "type": "peer_joined",
            "peer_id": user_id,
            "peer_name": user.name,
            "peer_count": signal_manager.peer_count(session_id),
        })

        while True:
            data = await websocket.receive_json()
            sig_type = data.get("type")

            if sig_type in ("offer", "answer", "ice-candidate"):
                await signal_manager.send_to_peer(session_id, user_id, {
                    "type": sig_type,
                    "from": user_id,
                    **{k: v for k, v in data.items() if k != "type"},
                })

            elif sig_type == "end-call":
                await signal_manager.send_to_peer(session_id, user_id, {
                    "type": "call-ended",
                    "from": user_id,
                })

    except WebSocketDisconnect:
        signal_manager.leave(session_id, user_id)
        await signal_manager.send_to_peer(session_id, user_id, {
            "type": "peer_left",
            "peer_id": user_id,
            "peer_count": signal_manager.peer_count(session_id),
        })
    except Exception:
        signal_manager.leave(session_id, user_id)
