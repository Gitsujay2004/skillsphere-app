import json
import re
import logging
from datetime import datetime, timezone

from app.models.user import User
from app.models.session import Session
from app.models.review import Review
from app.core.gemini import get_gemini_client

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 3600


def invalidate_recommendations_cache(user: User) -> None:
    """Drop cached AI recommendations (caller is responsible for saving)."""
    user.cached_recommendations = None
    user.recommendations_updated_at = None


async def _gather_user_context(user: User) -> dict:
    sessions_as_teacher = await Session.find(
        Session.teacher_id == user.id,
        Session.status == "completed",
    ).to_list()

    sessions_as_learner = await Session.find(
        Session.learner_id == user.id,
        Session.status == "completed",
    ).to_list()

    all_reviews = await Review.find(
        Review.from_user_id == user.id,
    ).to_list()

    skills_taught = []
    for s in user.skills_teaching:
        skill_reviews = await Review.find(
            Review.to_user_id == user.id,
            Review.skill == s.skill_name,
        ).to_list()
        skills_taught.append({
            "skill": s.skill_name,
            "sessions_taught": s.sessions_taught,
            "rating_avg": s.rating_avg,
            "review_count": len(skill_reviews),
        })

    skills_learned = []
    learned_skill_names = {s.skill for s in sessions_as_learner}
    for skill_name in sorted(learned_skill_names):
        skill_sessions = [s for s in sessions_as_learner if s.skill == skill_name]
        skill_reviews = await Review.find(
            Review.from_user_id == user.id,
            Review.skill == skill_name,
        ).to_list()
        avg_rating = None
        if skill_reviews:
            avg_rating = round(sum(r.rating for r in skill_reviews) / len(skill_reviews), 2)
        skills_learned.append({
            "skill": skill_name,
            "sessions_completed": len(skill_sessions),
            "average_rating_given": avg_rating,
        })

    return {
        "name": user.name,
        "experience_level": user.experience_level,
        "interests": user.interests,
        "skills_teaching": skills_taught,
        "skills_learning_wanted": user.skills_learning,
        "skills_actually_learned": skills_learned,
        "total_sessions_taught": len(sessions_as_teacher),
        "total_sessions_learned": len(sessions_as_learner),
        "reviews_given": [
            {"skill": r.skill, "rating": r.rating} for r in all_reviews
        ],
    }


async def get_ai_recommendations(user: User) -> dict:
    if user.cached_recommendations and user.recommendations_updated_at:
        updated_at = user.recommendations_updated_at
        # Ensure UTC-naive for consistent comparison
        if updated_at.tzinfo is not None:
            updated_at = updated_at.astimezone(timezone.utc).replace(tzinfo=None)
        age = (datetime.utcnow() - updated_at).total_seconds()
        if age < CACHE_TTL_SECONDS:
            return user.cached_recommendations

    context = await _gather_user_context(user)

    prompt = (
        "You are an AI learning advisor on SkillSphere, a peer-to-peer skill exchange platform.\n"
        "Analyze this user's learning journey and provide personalized recommendations.\n\n"
        "User context:\n"
        f"{json.dumps(context, indent=2)}\n\n"
        "Provide recommendations as a JSON object with these fields:\n"
        '- "learning_path": an array of 3-5 recommended skills to learn next, each with "skill_name", "reason" (why this skill), and "difficulty" ("Beginner"/"Intermediate"/"Expert")\n'
        '- "skill_gaps": an array of 0-3 skills where the user has teaching skills but could benefit from complementary learning (e.g. teaches Python but should learn Data Structures), each with "skill_name" and "reason"\n'
        '- "next_session_tip": a short string (max 150 chars) with a specific tip for their next learning session based on their history\n'
        '- "growth_summary": a short paragraph (max 200 chars) summarizing their progress and where they can grow\n\n'
        "Consider: skills they teach, skills they want to learn, skills they've learned, session counts, ratings they gave, and their interests.\n"
        "Return ONLY the JSON object, no markdown, no explanation."
    )

    try:
        model = get_gemini_client()
        if not model:
            return None
        response = model.generate_content(
            prompt,
            generation_config={"temperature": 0.4, "max_output_tokens": 2048},
        )

        text = response.text.strip()
        match = re.search(r'\{[\s\S]*\}', text)
        if match:
            result = json.loads(match.group())
            user.cached_recommendations = result
            user.recommendations_updated_at = datetime.utcnow()
            await user.save()
            return result

    except Exception as e:
        logger.error(f"Gemini recommendations failed for user {user.id}: {e}")

    fallback = {
        "learning_path": [],
        "skill_gaps": [],
        "next_session_tip": "Try scheduling your next session within a week to maintain momentum.",
        "growth_summary": "Keep exploring new skills and connecting with other learners on SkillSphere.",
    }
    user.cached_recommendations = fallback
    user.recommendations_updated_at = datetime.utcnow()
    await user.save()
    return fallback
