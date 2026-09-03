from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.models.user import User
from app.core.security import get_current_user

router = APIRouter()

MAX_USERS = 300
MAX_RESULTS = 6


@router.get("")
async def global_search(
    q: str = Query("", min_length=1),
    user: User = Depends(get_current_user),
):
    """Quick search across skills and users for the global header search bar.

    Returns up to ``MAX_RESULTS`` matching skill names and matching users so
    the frontend can show a small dropdown as the user types. A skill matches
    when it appears in any other user's ``skills_teaching``/``skills_learning``
    and contains the query (case-insensitive). A user matches by name or by
    teaching/learning a skill that matches the query.
    """
    query = q.strip().lower()
    if not query:
        return {"skills": [], "users": []}

    all_users = await User.find_many(
        User.email_verified == True,
        User.profile_complete == True,
        User.id != user.id,
    ).limit(MAX_USERS).to_list()

    skills_seen: dict[str, str] = {}
    users: list[dict] = []

    for u in all_users:
        for s in u.skills_teaching:
            name = s.skill_name
            key = name.lower()
            if query in key and key not in skills_seen:
                skills_seen[key] = name

        for l in u.skills_learning:
            key = l.lower()
            if query in key and key not in skills_seen:
                skills_seen[key] = l

        matched_name = query in (u.name or "").lower()
        matched_skill = (
            any(query in s.skill_name.lower() for s in u.skills_teaching)
            or any(query in l.lower() for l in u.skills_learning)
        )
        if matched_name or matched_skill:
            users.append({
                "id": str(u.id),
                "name": u.name,
                "profile_photo": u.profile_photo,
                "location": u.location,
            })

    return {
        "skills": list(skills_seen.values())[:MAX_RESULTS],
        "users": users[:MAX_RESULTS],
    }
