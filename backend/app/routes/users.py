from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional

from app.models.user import User
from app.models.review import Review
from app.models.match_request import MatchRequest
from app.models.session import Session
from app.core.security import get_current_user

router = APIRouter()


def _serialize_skill(s):
    return {
        "skill_name": s.skill_name,
        "demo_video_url": s.demo_video_url,
        "certificates": [
            {"url": c.url, "title": c.title, "uploaded_at": c.uploaded_at.isoformat()}
            for c in s.certificates
        ],
        "experience_certificates": [
            {"url": c.url, "title": c.title, "uploaded_at": c.uploaded_at.isoformat()}
            for c in s.experience_certificates
        ],
        "rating_avg": s.rating_avg,
        "sessions_taught": s.sessions_taught,
    }


async def _user_summary(u: User, current_user_id: str = None) -> dict:
    top_skills = [
        {
            "skill_name": s.skill_name,
            "rating_avg": s.rating_avg,
            "sessions_taught": s.sessions_taught,
        }
        for s in u.skills_teaching[:5]
    ]
    best_rating = None
    for s in u.skills_teaching:
        if s.rating_avg is not None:
            if best_rating is None or s.rating_avg > best_rating:
                best_rating = s.rating_avg

    request_status = None
    request_id = None
    if current_user_id:
        from bson import ObjectId

        uid_vals = [ObjectId(current_user_id), str(current_user_id)] if ObjectId.is_valid(str(current_user_id)) else [str(current_user_id)]
        to_vals = [u.id, str(u.id)]
        existing = await MatchRequest.get_motor_collection().find_one({
            "from_user_id": {"$in": uid_vals},
            "to_user_id": {"$in": to_vals},
            "status": "pending",
        })
        if existing:
            request_status = "pending"
            request_id = str(existing["_id"])

    return {
        "id": str(u.id),
        "name": u.name,
        "location": u.location,
        "experience_level": u.experience_level,
        "profile_photo": u.profile_photo,
        "bio": u.bio,
        "skills_teaching": top_skills,
        "skills_learning": u.skills_learning,
        "rating_avg": best_rating,
        "interests": u.interests,
        "request_status": request_status,
        "request_id": request_id,
    }


@router.get("/browse")
async def browse_users(
    learn: Optional[str] = Query(None, description="Skill you want to learn — finds teachers (matches OTHER users' skills_teaching)"),
    teach: Optional[str] = Query(None, description="Skill you can teach — finds learners (matches OTHER users' skills_learning)"),
    experience: Optional[str] = Query(None, description="Filter by experience level"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=50),
    user: User = Depends(get_current_user),
):
    query_filters = [
        User.email_verified == True,
        User.profile_complete == True,
        User.id != user.id,
    ]

    if experience and experience in ("Beginner", "Intermediate", "Expert"):
        query_filters.append(User.experience_level == experience)

    all_users = await User.find_many(*query_filters).limit(200).to_list()

    current_user_id = str(user.id)
    results = []
    for u in all_users:
        if str(u.id) == current_user_id:
            continue

        # learn  → the user teaches this skill (someone I want to learn FROM).
        # teach  → the user wants to learn this skill (someone I can teach TO).
        # Both are matched against OTHER users' data only, never the current user's own skills.
        if learn and learn.strip():
            learn_lower = learn.strip().lower()
            if not any(learn_lower in s.skill_name.lower() for s in u.skills_teaching):
                continue

        if teach and teach.strip():
            teach_lower = teach.strip().lower()
            if not any(teach_lower in l.lower() for l in u.skills_learning):
                continue

        results.append(await _user_summary(u, str(user.id)))

    total = len(results)
    start = (page - 1) * limit
    paged = results[start : start + limit]

    return {
        "users": paged,
        "total": total,
        "page": page,
        "pages": (total + limit - 1) // limit if total > 0 else 1,
    }


@router.get("/{user_id}")
async def get_user_profile(
    user_id: str,
    current_user: User = Depends(get_current_user),
):
    target = await User.get(user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    all_reviews = await Review.find(Review.to_user_id == target.id).to_list()
    review_list = []
    for r in all_reviews[:20]:
        from_user = await User.get(r.from_user_id)
        review_list.append({
            "from_user_name": from_user.name if from_user else "Unknown",
            "from_user_photo": from_user.profile_photo if from_user else None,
            "skill": r.skill,
            "rating": r.rating,
            "feedback_text": r.feedback_text,
            "created_at": r.created_at.isoformat(),
        })

    # Accurate per-skill review counts (computed over ALL reviews, not just the
    # 20 shown in review_list) so the profile UI can display "4.5 (12 reviews)".
    skill_review_counts = {}
    for r in all_reviews:
        key = (r.skill or "").lower()
        skill_review_counts[key] = skill_review_counts.get(key, 0) + 1

    skills_teaching = []
    for s in target.skills_teaching:
        ser = _serialize_skill(s)
        ser["review_count"] = skill_review_counts.get(s.skill_name.lower(), 0)
        skills_teaching.append(ser)

    from_vals = [current_user.id, str(current_user.id)]
    to_vals = [target.id, str(target.id)]
    existing_docs = [
        doc async for doc in MatchRequest.get_motor_collection().find({
            "from_user_id": {"$in": from_vals},
            "to_user_id": {"$in": to_vals},
            "status": {"$in": ["pending", "accepted"]},
        }).sort("created_at", -1)
    ]
    existing_request = existing_docs[0] if existing_docs else None

    session_id = None
    if existing_request and existing_request.get("status") == "accepted":
        req_oid = existing_request.get("_id")
        session_doc = await Session.get_motor_collection().find_one({
            "match_request_id": {"$in": [req_oid, str(req_oid)]}
        })
        if session_doc:
            session_id = str(session_doc["_id"])

    return {
        "id": str(target.id),
        "name": target.name,
        "profile_photo": target.profile_photo,
        "bio": target.bio,
        "location": target.location,
        "github_url": target.github_url,
        "linkedin_url": target.linkedin_url,
        "portfolio_url": target.portfolio_url,
        "experience_level": target.experience_level,
        "education_details": [
            {
                "degree": e.degree,
                "institution": e.institution,
                "field_of_study": e.field_of_study,
                "year_of_completion": e.year_of_completion,
            }
            for e in target.education_details
        ],
        "interests": target.interests,
        "availability": (
            [
                {"day": a.day, "start_time": a.start_time, "end_time": a.end_time}
                for a in target.availability
            ]
            if target.settings.show_availability
            else []
        ),
        "skills_teaching": skills_teaching,
        "skills_learning": target.skills_learning,
        "reviews": review_list,
        "request_status": existing_request.get("status") if existing_request else None,
        "request_id": str(existing_request.get("_id")) if existing_request else None,
        "session_id": session_id,
        "skills_they_can_teach": [s.skill_name for s in target.skills_teaching],
        "created_at": target.created_at.isoformat(),
    }
