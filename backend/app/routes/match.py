from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Literal, Optional

from app.models.user import User
from app.models.match_request import MatchRequest
from app.models.session import Session
from app.core.security import get_current_user
from app.services.matching import get_matches_for_user

router = APIRouter()


async def find_accepted_connection(
    learner_id,
    teacher_id,
    skill: str,
):
    """Single source of truth: do ``learner_id`` and ``teacher_id`` have an
    active teaching connection for ``skill``?

    Checks:
    1. ``match_requests`` where ``to_user_id`` == teacher, ``from_user_id`` ==
       learner, and ``_skills_match(skill, doc["skill"])``. Returns an
       ``accepted`` record; returns ``None`` immediately if the student
       explicitly ``cancelled`` this skill (unless a newer accepted record
       exists).
    2. Falls back to non-cancelled ``sessions`` (``teacher_id``, ``learner_id``)
       and ``live_sessions`` (``teacher_id``, ``student_id``) matching ``skill``
       via ``_skills_match`` — keeping the Hub's "My Students" list and live
       session scheduling aligned on one source of truth.

    IDs are matched in both BSON ``ObjectId`` and plain hex-string forms.
    """
    from bson import ObjectId

    from app.models.live_session import LiveSession
    from app.routes.skills import _skills_match

    def _oid(value):
        try:
            return ObjectId(value)
        except Exception:
            return None

    learner_oid = _oid(learner_id)
    teacher_oid = _oid(teacher_id)
    learner_vals = [learner_oid, str(learner_id)] if learner_oid else [str(learner_id)]
    teacher_vals = [teacher_oid, str(teacher_id)] if teacher_oid else [str(teacher_id)]

    collection = MatchRequest.get_motor_collection()
    docs = [
        doc async for doc in collection.find({
            "to_user_id": {"$in": teacher_vals},
            "from_user_id": {"$in": learner_vals},
        })
    ]
    cancelled_match = False
    for doc in docs:
        status_val = (doc.get("status") or "").strip().lower()
        if _skills_match(skill, doc.get("skill") or ""):
            if status_val == "accepted":
                return doc
            if status_val == "cancelled":
                cancelled_match = True

    if cancelled_match:
        return None

    for session_doc in [
        d async for d in Session.get_motor_collection().find({
            "teacher_id": {"$in": teacher_vals},
            "learner_id": {"$in": learner_vals},
            "status": {"$ne": "cancelled"},
        })
    ]:
        if _skills_match(skill, session_doc.get("skill") or ""):
            return session_doc

    for ls_doc in [
        d async for d in LiveSession.get_motor_collection().find({
            "teacher_id": {"$in": teacher_vals},
            "student_id": {"$in": learner_vals},
            "status": {"$ne": "cancelled"},
        })
    ]:
        if _skills_match(skill, ls_doc.get("skill") or ""):
            return ls_doc

    return None


class RequestBody(BaseModel):
    to_user_id: str
    skill: str


@router.get("")
async def find_matches(
    limit: int = 20,
    force: bool = Query(False),
    user: User = Depends(get_current_user),
):
    if not user.skills_learning and not user.skills_teaching:
        raise HTTPException(
            status_code=400,
            detail="Add at least one skill to teach or learn before finding matches",
        )

    matches = await get_matches_for_user(str(user.id), limit=min(limit, 50), force=force)

    return {
        "matches": matches,
        "count": len(matches),
    }


@router.post("/request", status_code=201)
async def send_request(body: RequestBody, user: User = Depends(get_current_user)):
    target = await User.get(body.to_user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    if str(target.id) == str(user.id):
        raise HTTPException(status_code=400, detail="Cannot send request to yourself")

    target_teach = {s.skill_name.lower() for s in target.skills_teaching}
    if body.skill.lower() not in target_teach:
        raise HTTPException(
            status_code=400,
            detail=f"{target.name} does not teach {body.skill}",
        )

    existing = await MatchRequest.find_one(
        MatchRequest.from_user_id == user.id,
        MatchRequest.to_user_id == target.id,
        MatchRequest.skill == body.skill,
        MatchRequest.status == "pending",
    )
    if existing:
        raise HTTPException(status_code=400, detail="Request already pending for this skill")

    req = MatchRequest(
        from_user_id=user.id,
        to_user_id=target.id,
        skill=body.skill,
    )
    await req.insert()

    return {
        "id": str(req.id),
        "from_user_id": str(req.from_user_id),
        "to_user_id": str(req.to_user_id),
        "skill": req.skill,
        "status": req.status,
        "created_at": req.created_at.isoformat(),
    }


@router.get("/requests")
async def get_requests(
    status: Literal["incoming", "outgoing", "all"] = "all",
    user: User = Depends(get_current_user),
):
    try:
        uid = user.id
        uid_str = str(uid)
        id_vals = [uid, uid_str]
        collection = MatchRequest.get_motor_collection()
        session_collection = Session.get_motor_collection()

        if status == "incoming":
            raw_docs = [
                doc async for doc in collection.find({
                    "to_user_id": {"$in": id_vals},
                    "status": {"$in": ["pending", "accepted", "rejected"]},
                }).sort("created_at", -1)
            ]
        elif status == "outgoing":
            raw_docs = [
                doc async for doc in collection.find({
                    "from_user_id": {"$in": id_vals},
                    "status": {"$in": ["pending", "accepted", "rejected"]},
                }).sort("created_at", -1)
            ]
        else:
            raw_docs = [
                doc async for doc in collection.find({
                    "$or": [
                        {"to_user_id": {"$in": id_vals}},
                        {"from_user_id": {"$in": id_vals}},
                    ]
                }).sort("created_at", -1)
            ]

        seen_ids = set()
        results = []
        for doc in raw_docs:
            req_id = str(doc.get("_id"))
            if req_id in seen_ids:
                continue
            seen_ids.add(req_id)

            from_id = doc.get("from_user_id")
            to_id = doc.get("to_user_id")
            # Never surface a self-referencing request (from_user == to_user).
            if not from_id or not to_id or str(from_id) == str(to_id):
                continue

            try:
                from_user = await User.get(str(from_id))
            except Exception:
                from_user = None
            try:
                to_user = await User.get(str(to_id))
            except Exception:
                to_user = None

            session_id = None
            if doc.get("status") == "accepted":
                try:
                    req_oid = doc.get("_id")
                    sess_doc = await session_collection.find_one({
                        "match_request_id": {"$in": [req_oid, req_id]}
                    })
                    if sess_doc:
                        session_id = str(sess_doc["_id"])
                except Exception:
                    pass

            created_at = doc.get("created_at")
            if isinstance(created_at, datetime):
                created_at_str = created_at.isoformat()
            elif isinstance(created_at, str):
                created_at_str = created_at
            else:
                created_at_str = ""

            results.append({
                "id": req_id,
                "from_user_id": str(from_id),
                "from_user_name": from_user.name if from_user else "Unknown",
                "from_user_photo": from_user.profile_photo if from_user else None,
                "to_user_id": str(to_id),
                "to_user_name": to_user.name if to_user else "Unknown",
                "to_user_photo": to_user.profile_photo if to_user else None,
                "skill": doc.get("skill", ""),
                "status": doc.get("status", "pending"),
                "session_id": session_id,
                "created_at": created_at_str,
            })

        return {"requests": results}
    except Exception:
        import traceback
        traceback.print_exc()
        return {"requests": []}


@router.put("/requests/{request_id}/accept")
async def accept_request(
    request_id: str,
    user: User = Depends(get_current_user),
):
    req = await MatchRequest.get(request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")

    if str(req.to_user_id) != str(user.id):
        raise HTTPException(status_code=403, detail="Only the recipient can accept")

    if req.status != "pending":
        raise HTTPException(status_code=400, detail="Request is not pending")

    req.status = "accepted"
    req.updated_at = datetime.utcnow()
    await req.save()

    session = Session(
        match_request_id=req.id,
        teacher_id=req.to_user_id,
        learner_id=req.from_user_id,
        skill=req.skill,
    )
    await session.insert()

    teacher = await User.get(req.to_user_id)
    if teacher:
        for s in teacher.skills_teaching:
            if s.skill_name.lower() == req.skill.lower():
                s.sessions_taught += 1
                break
        await teacher.save()

    return {
        "id": str(req.id),
        "status": req.status,
        "session_id": str(session.id),
        "message": "Request accepted. Session created.",
    }


@router.put("/requests/{request_id}/reject")
async def reject_request(
    request_id: str,
    user: User = Depends(get_current_user),
):
    req = await MatchRequest.get(request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")

    if str(req.to_user_id) != str(user.id):
        raise HTTPException(status_code=403, detail="Only the recipient can reject")

    if req.status != "pending":
        raise HTTPException(status_code=400, detail="Request is not pending")

    req.status = "rejected"
    req.updated_at = datetime.utcnow()
    await req.save()

    alternatives = await get_matches_for_user(str(req.from_user_id), limit=5)

    return {
        "id": str(req.id),
        "status": req.status,
        "alternatives": alternatives,
        "message": "Request rejected.",
    }


@router.delete("/requests/{request_id}")
async def cancel_request(
    request_id: str,
    user: User = Depends(get_current_user),
):
    req = await MatchRequest.get(request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")

    if str(req.from_user_id) != str(user.id):
        raise HTTPException(status_code=403, detail="Only the sender can cancel a request")

    if req.status != "pending":
        raise HTTPException(status_code=400, detail="Only pending requests can be cancelled")

    await req.delete()
    return {"message": "Request cancelled"}
