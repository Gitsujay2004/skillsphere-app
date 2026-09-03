import json
import os
import re
import logging
from datetime import datetime, timezone
from typing import Optional

from app.models.user import User, TeachingSkill
from app.core.gemini import get_gemini_client, get_gemini_vision_model

logger = logging.getLogger(__name__)

EXPERIENCE_SCORES = {"Beginner": 1, "Intermediate": 2, "Expert": 3}

LOCAL_WEIGHTS = {"rating": 0.4, "experience": 0.3, "video_quality": 0.3}

MATCH_CACHE_TTL_SECONDS = 24 * 60 * 60


def _matches_signature(user: User) -> str:
    """Canonical signature of the inputs that drive match scoring."""
    teaching = sorted(s.skill_name.lower().strip() for s in user.skills_teaching)
    learning = sorted(s.lower().strip() for s in user.skills_learning)
    return "::".join(teaching) + "|" + "::".join(learning)


def invalidate_matches_cache(user: User) -> None:
    """Drop the cached match results (caller is responsible for saving)."""
    user.cached_matches = None
    user.cached_matches_updated_at = None
    user.cached_matches_signature = None


async def _cache_matches(user: User, signature: str, matches: list) -> None:
    if not matches:
        return
    user.cached_matches = matches
    user.cached_matches_signature = signature
    user.cached_matches_updated_at = datetime.utcnow()
    await user.save()


def _local_score(candidate: dict) -> float:
    rating = candidate.get("rating") or 0
    rating_norm = rating / 5.0

    exp = candidate.get("experience_level", "Beginner")
    exp_norm = EXPERIENCE_SCORES.get(exp, 1) / 3.0

    vq = candidate.get("video_quality_score")
    vq_norm = (vq / 10.0) if vq is not None else 0.5

    has_cert = 0.05 if candidate.get("has_certificate") else 0.0

    return (
        LOCAL_WEIGHTS["rating"] * rating_norm
        + LOCAL_WEIGHTS["experience"] * exp_norm
        + LOCAL_WEIGHTS["video_quality"] * vq_norm
        + has_cert
    )


async def _db_filter(user: User) -> list[User]:
    """Return candidate users relevant to the CURRENT user.

    Candidates teach a skill the current user wants to learn, OR want to learn a
    skill the current user teaches. Candidate selection is driven entirely by the
    current user's own skills (never a static/global "top teachers" set), and the
    current user is always excluded from their own pool.
    """
    user_learning = {s.lower() for s in user.skills_learning}
    user_teaching = {s.skill_name.lower() for s in user.skills_teaching}

    if not user_learning and not user_teaching:
        return []

    current_user_id = str(user.id)

    # Skill-driven prefilter (instead of "first N users"): query users whose
    # nested teaching/learning skill lists intersect the current user's skills.
    # This keeps the candidate pool personalized and avoids a global truncation.
    collection = User.get_motor_collection()
    teach_names = [s.lower() for s in user_learning]
    learn_names = [s.lower() for s in user_teaching]

    query = {
        "email_verified": True,
        "profile_complete": True,
        "_id": {"$ne": user.id},
    }
    if teach_names and learn_names:
        query["$or"] = [
            {"skills_teaching.skill_name": {"$in": teach_names}},
            {"skills_learning": {"$in": learn_names}},
        ]
    elif teach_names:
        query["skills_teaching.skill_name"] = {"$in": teach_names}
    elif learn_names:
        query["skills_learning"] = {"$in": learn_names}

    all_users = [u async for u in collection.find(query).limit(500)]

    candidates = []
    for u in all_users:
        if str(u["_id"]) == current_user_id:
            continue

        try:
            model = User.model_validate(u)
        except Exception:
            continue

        u_teach = {s.skill_name.lower() for s in model.skills_teaching}
        u_learn = {s.lower() for s in model.skills_learning}

        teaches_what_i_learn = u_teach & user_learning
        learns_what_i_teach = u_learn & user_teaching

        if teaches_what_i_learn or learns_what_i_teach:
            candidates.append(model)

    return candidates


async def _score_video_quality(video_url: str, skill_name: str) -> Optional[float]:
    if not video_url:
        return None

    file_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "uploads",
        video_url.lstrip("/api/uploads/"),
    )

    if not os.path.exists(file_path):
        logger.warning(f"Video file not found: {file_path}")
        return None

    try:
        model = get_gemini_vision_model()
        if not model:
            return None

        with open(file_path, "rb") as f:
            video_data = f.read()

        ext = file_path.rsplit(".", 1)[-1].lower()
        mime_map = {
            "mp4": "video/mp4",
            "webm": "video/webm",
            "ogg": "video/ogg",
            "mov": "video/quicktime",
        }
        mime_type = mime_map.get(ext, "video/mp4")

        response = model.generate_content(
            [
                f"You are evaluating a demo video for the skill '{skill_name}'. "
                "Analyze the video and score it from 1 to 10 based on these criteria:\n"
                "- Clarity: How clearly is the content explained?\n"
                "- Structure: Is the content well-organized and logical?\n"
                "- Depth: How thorough and informative is the content?\n\n"
                "Return ONLY a JSON object in this exact format, nothing else:\n"
                '{"score": <number 1-10>, "reason": "<brief explanation>"}',
                {"inline_data": {"mime_type": mime_type, "data": video_data}},
            ],
            generation_config={"temperature": 0.2},
        )

        text = response.text.strip()
        match = re.search(r'\{[^}]+\}', text)
        if match:
            data = json.loads(match.group())
            score = float(data.get("score", 5))
            return max(1.0, min(10.0, score))

    except Exception as e:
        logger.error(f"Video quality scoring failed for {video_url}: {e}")

    return None


async def _gemini_rank(candidates_data: list[dict], learner_context: dict) -> list[dict]:
    if not candidates_data:
        return []

    prompt = (
        "You are a skill-matching AI for a peer-to-peer learning platform called SkillSphere. "
        "Rank the following candidates based on how good a match they would be for the LEARNER"
        " described below. "
        "Consider: Rating (40% weight), Experience level (30% weight), Demo video quality (30% weight). "
        "A certificate is a minor bonus but never required. "
        "Prefer candidates whose skills align with what the learner wants to learn.\n\n"
        f"LEARNER CONTEXT (this is the specific user requesting matches):\n"
        f"{json.dumps(learner_context, indent=2)}\n\n"
        "Candidate data:\n"
        f"{json.dumps(candidates_data, indent=2)}\n\n"
        "Return a JSON array ONLY, no markdown, no explanation. Each object must have:\n"
        '- "user_id": the candidate ID string\n'
        '- "score": a float from 0 to 100\n'
        '- "reason": a short string (max 100 chars) explaining why this candidate was ranked this way\n\n'
        "Return at most 20 results. Return ONLY the JSON array."
    )

    try:
        model = get_gemini_client()
        if not model:
            return []
        response = model.generate_content(
            prompt,
            generation_config={"temperature": 0.2, "max_output_tokens": 4096},
        )

        text = response.text.strip()
        match = re.search(r'\[[\s\S]*\]', text)
        if match:
            results = json.loads(match.group())
            validated = []
            for r in results:
                if "user_id" in r and "score" in r and "reason" in r:
                    validated.append({
                        "user_id": str(r["user_id"]),
                        "score": float(r["score"]),
                        "reason": str(r["reason"])[:200],
                    })
            return validated

    except Exception as e:
        logger.error(f"Gemini ranking failed: {e}")

    return []


async def get_matches_for_user(user_id: str, limit: int = 20, force: bool = False) -> list[dict]:
    user = await User.get(user_id)
    if not user:
        return []

    current_user_id = str(user.id)

    signature = _matches_signature(user)

    # ── Cache lookup: same results for Dashboard and Discover ──
    if (
        not force
        and user.cached_matches
        and user.cached_matches_signature == signature
        and user.cached_matches_updated_at
    ):
        updated_at = user.cached_matches_updated_at
        if updated_at.tzinfo is not None:
            updated_at = updated_at.astimezone(timezone.utc).replace(tzinfo=None)
        age = (datetime.utcnow() - updated_at).total_seconds()
        if age < MATCH_CACHE_TTL_SECONDS:
            return list(user.cached_matches)[:limit]

    # ── Step 1: DB Filter ──
    candidates = await _db_filter(user)
    if not candidates:
        return []

    # ── Step 3: Video Quality Scoring (before ranking, so scores are available) ──
    for candidate in candidates:
        for skill in candidate.skills_teaching:
            if skill.video_quality_score is None and skill.demo_video_url:
                score = await _score_video_quality(skill.demo_video_url, skill.skill_name)
                if score is not None:
                    skill.video_quality_score = score
                    await candidate.save()

    # ── Step 2: Build candidate data for Gemini ──
    user_learning = {s.lower() for s in user.skills_learning}
    user_teaching = {s.skill_name.lower() for s in user.skills_teaching}

    candidates_data = []
    for c in candidates:
        relevant_skills = []
        for s in c.skills_teaching:
            if s.skill_name.lower() in user_learning:
                relevant_skills.append({
                    "skill_name": s.skill_name,
                    "rating": s.rating_avg,
                    "sessions_taught": s.sessions_taught,
                    "has_certificate": len(s.certificates) > 0,
                    "video_quality_score": s.video_quality_score,
                })

        if not relevant_skills and c.skills_teaching:
            teach_names = {s.skill_name.lower() for s in c.skills_teaching}
            overlap = teach_names & {s.lower() for s in user.skills_learning}
            if overlap:
                for s in c.skills_teaching:
                    if s.skill_name.lower() in overlap:
                        relevant_skills.append({
                            "skill_name": s.skill_name,
                            "rating": s.rating_avg,
                            "sessions_taught": s.sessions_taught,
                            "has_certificate": len(s.certificates) > 0,
                            "video_quality_score": s.video_quality_score,
                        })

        if not relevant_skills:
            continue

        best = max(relevant_skills, key=lambda x: x.get("rating") or 0)

        candidates_data.append({
            "user_id": str(c.id),
            "name": c.name,
            "location": c.location,
            "experience_level": c.experience_level,
            "relevant_skills": relevant_skills,
            "best_skill": best["skill_name"],
            "rating": best.get("rating"),
            "has_certificate": best.get("has_certificate", False),
            "video_quality_score": best.get("video_quality_score"),
        })

    if not candidates_data:
        return []

    # Learner context passed to Gemini so ranking is personalized to the requestor.
    learner_context = {
        "user_id": current_user_id,
        "wants_to_learn": sorted(user.skills_learning),
        "teaches": sorted(s.skill_name for s in user.skills_teaching),
        "experience_level": user.experience_level,
        "interests": user.interests,
        "location": user.location,
    }
    # ── Step 2: Gemini Ranking ──
    gemini_results = await _gemini_rank(candidates_data, learner_context)

    if gemini_results:
        user_map = {str(c.id): c for c in candidates}
        ranked = []
        for r in gemini_results:
            if r["user_id"] == current_user_id:
                continue
            candidate = user_map.get(r["user_id"])
            if candidate:
                ranked.append({
                    "user_id": r["user_id"],
                    "name": candidate.name,
                    "location": candidate.location,
                    "experience_level": candidate.experience_level,
                    "profile_photo": candidate.profile_photo,
                    "score": r["score"],
                    "reason": r["reason"],
                })
        await _cache_matches(user, signature, ranked)
        return ranked[:limit]

    # ── Step 4: Fallback — Local weighted sort (already skill-filtered candidates) ──
    local_ranked = []
    for c in candidates_data:
        if c["user_id"] == current_user_id:
            continue
        score = _local_score(c) * 100
        candidate = next(
            (x for x in candidates if str(x.id) == c["user_id"]), None
        )
        if candidate:
            local_ranked.append({
                "user_id": c["user_id"],
                "name": candidate.name,
                "location": candidate.location,
                "experience_level": candidate.experience_level,
                "profile_photo": candidate.profile_photo,
                "score": round(score, 1),
                "reason": _build_local_reason(c),
            })

    local_ranked.sort(key=lambda x: x["score"], reverse=True)
    await _cache_matches(user, signature, local_ranked)
    return local_ranked[:limit]


def _build_local_reason(c: dict) -> str:
    parts = []
    r = c.get("rating")
    if r:
        parts.append(f"rated {r}/5")
    exp = c.get("experience_level", "Beginner")
    parts.append(f"{exp} level")
    vq = c.get("video_quality_score")
    if vq is not None:
        parts.append(f"video quality {vq}/10")
    if c.get("has_certificate"):
        parts.append("certified")
    return ", ".join(parts) if parts else "Good match"
