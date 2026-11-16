from typing import Optional

from app.models.review import Review
from app.models.user import User


async def recalculate_skill_rating(to_user_id, skill_name: str) -> Optional[float]:
    """Recompute a teacher's rating_avg for ONE specific skill.

    The average is calculated from every Review received by ``to_user_id`` for
    ``skill_name`` (case-insensitive — never a global average across all the
    teacher's skills) and written back to the matching ``skills_teaching[]``
    entry. Returns the new average, or None when no reviews exist.
    """
    skill_lower = skill_name.lower()

    skill_reviews = await Review.find(
        Review.to_user_id == to_user_id,
    ).to_list()
    skill_reviews = [r for r in skill_reviews if (r.skill or "").lower() == skill_lower]

    avg = None
    if skill_reviews:
        avg = round(sum(r.rating for r in skill_reviews) / len(skill_reviews), 2)

    teacher = await User.get(to_user_id)
    if teacher:
        for s in teacher.skills_teaching:
            if s.skill_name.lower() == skill_lower:
                s.rating_avg = avg
                await teacher.save()
                break

    # The new average feeds the 40% rating component for every learner who has
    # this teacher in their cached match list.
    from app.services.matching import invalidate_matches_for_candidate

    await invalidate_matches_for_candidate(str(to_user_id))

    return avg
