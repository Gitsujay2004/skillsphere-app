from datetime import datetime
from typing import Optional

from app.models.skill_progress import SkillProgress


def unique_skill_names(names) -> list[str]:
    """Trim, drop blanks, and remove case-insensitive duplicates."""
    seen = set()
    result = []
    for raw in names:
        name = " ".join((raw or "").strip().split())
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(name)
    return result


def _progress_dict(p: SkillProgress) -> dict:
    return {
        "skill_name": p.skill_name,
        "status": p.status,
        "sessions_completed_for_this_skill": p.sessions_completed_for_this_skill,
        "started_at": p.started_at.isoformat() if p.started_at else None,
        "completed_at": p.completed_at.isoformat() if p.completed_at else None,
    }


async def find_progress(user_id, skill_name: str) -> Optional[SkillProgress]:
    key = skill_name.strip().lower()
    return await SkillProgress.find_one(
        SkillProgress.user_id == user_id,
        SkillProgress.skill_key == key,
    )


async def ensure_progress(user_id, skill_name: str) -> SkillProgress:
    """Return the progress entry for a skill, creating an in_progress one if missing."""
    stripped = skill_name.strip()
    if not stripped:
        stripped = skill_name
    p = await find_progress(user_id, stripped)
    if p is None:
        p = SkillProgress(
            user_id=user_id,
            skill_name=stripped,
            skill_key=stripped.lower(),
            status="in_progress",
            sessions_completed_for_this_skill=0,
            started_at=datetime.utcnow(),
        )
        await p.insert()
    return p


async def increment_progress(user_id, skill_name: str) -> Optional[SkillProgress]:
    """Bump the completed-session count for a learning skill.

    Creates the entry on first completion (e.g. the skill was seeded into
    ``skills_learning`` before this feature existed). A skill already marked
    acquired keeps its completed status but still counts extra sessions.
    The count is informational only — there is no fixed number of sessions
    implied for a skill; acquisition is marked manually by the user.
    """
    p = await ensure_progress(user_id, skill_name)
    p.sessions_completed_for_this_skill += 1
    if not p.started_at:
        p.started_at = datetime.utcnow()
    await p.save()
    return p


async def acquire_progress(user_id, skill_name: str) -> SkillProgress:
    """Mark a skill as acquired (creating the entry if missing)."""
    p = await ensure_progress(user_id, skill_name)
    if p.status != "completed":
        p.status = "completed"
        p.completed_at = datetime.utcnow()
        await p.save()
    return p


async def remove_progress(user_id, skill_name: str) -> None:
    p = await find_progress(user_id, skill_name)
    if p is not None:
        await p.delete()


async def list_progress(user_id) -> list[SkillProgress]:
    entries = await SkillProgress.find(
        SkillProgress.user_id == user_id,
    ).sort(-SkillProgress.started_at).to_list()

    # in_progress first, then acquired
    return sorted(entries, key=lambda p: p.status == "completed")


async def list_progress_dicts(user_id) -> list[dict]:
    return [_progress_dict(p) for p in await list_progress(user_id)]
