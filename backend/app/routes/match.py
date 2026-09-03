from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Literal
from beanie.operators import In

from app.models.user import User
from app.models.match_request import MatchRequest
from app.models.session import Session
from app.core.security import get_current_user
from app.services.matching import get_matches_for_user

router = APIRouter()


async def find_accepted_connection(learner_id, teacher_id, skill: str):
    """Single source of truth: do ``learner_id`` and ``teacher_id`` have an
    accepted match request for ``skill``?

    This is the same relationship the profile page's "Connected!" status shows
    (an accepted request where ``from_user_id`` == learner and ``to_user_id`` ==
    teacher), implemented robustly:

    - IDs are matched in BOTH their BSON ObjectId form and their plain hex-string
      form, because this database has records (seed/test/migrated) whose id
      fields were persisted as hex strings — those silently miss an ObjectId-only
      query (see ``live_sessions._find_user_live_sessions``).
    - The skill is compared tolerantly (case/spelling) via ``_skills_match``, the
      same matcher the skills page uses, so the teacher's listing spelling need
      not byte-match the request's stored skill string.

    Returns the raw match_requests document or None.
    """
    from bson import ObjectId

    from app.routes.skills import _skills_match

    def _oid(value):
        try:
            return ObjectId(value)
        except Exception:
            return None

    collection = MatchRequest.get_motor_collection()
    learner_oid = _oid(learner_id)
    teacher_oid = _oid(teacher_id)

    docs = [
        doc async for doc in collection.find({
            "status": "accepted",
            "to_user_id": {"$in": [teacher_oid, teacher_id]} if teacher_oid else teacher_id,
            "from_user_id": {"$in": [learner_oid, learner_id]} if learner_oid else learner_id,
        })
    ]
    for doc in docs:
        if _skills_match(skill, doc.get("skill") or ""):
            return doc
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

        if status == "incoming":
            requests = await MatchRequest.find(
                MatchRequest.to_user_id == uid,
                In(MatchRequest.status, ["pending", "accepted", "rejected"]),
            ).sort(-MatchRequest.created_at).to_list()
        elif status == "outgoing":
            requests = await MatchRequest.find(
                MatchRequest.from_user_id == uid,
                In(MatchRequest.status, ["pending", "accepted", "rejected"]),
            ).sort(-MatchRequest.created_at).to_list()
        else:
            incoming = await MatchRequest.find(
                MatchRequest.to_user_id == uid,
            ).sort(-MatchRequest.created_at).to_list()
            outgoing = await MatchRequest.find(
                MatchRequest.from_user_id == uid,
            ).sort(-MatchRequest.created_at).to_list()
            requests = incoming + outgoing

        results = []
        for r in requests:
            # Never surface a self-referencing request (from_user == to_user).
            # Such records are invalid and were historically created before the
            # self-request guard existed; showing them makes a user appear as
            # their own student/teacher/connection.
            if str(r.from_user_id) == str(r.to_user_id):
                continue
            try:
                from_user = await User.get(str(r.from_user_id))
            except Exception:
                from_user = None
            try:
                to_user = await User.get(str(r.to_user_id))
            except Exception:
                to_user = None

            session_id = None
            if r.status == "accepted":
                try:
                    session = await Session.find_one(Session.match_request_id == r.id)
                    if session:
                        session_id = str(session.id)
                except Exception:
                    pass

            results.append({
                "id": str(r.id),
                "from_user_id": str(r.from_user_id),
                "from_user_name": from_user.name if from_user else "Unknown",
                "from_user_photo": from_user.profile_photo if from_user else None,
                "to_user_id": str(r.to_user_id),
                "to_user_name": to_user.name if to_user else "Unknown",
                "to_user_photo": to_user.profile_photo if to_user else None,
                "skill": r.skill,
                "status": r.status,
                "session_id": session_id,
                "created_at": r.created_at.isoformat() if r.created_at else "",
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
