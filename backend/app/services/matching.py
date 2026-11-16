import asyncio
import hashlib
import json
import logging
import math
import os
import re
import threading
from datetime import datetime
from typing import Optional

from app.models.user import User, TeachingSkill
from app.core.gemini import get_gemini_client, get_gemini_vision_model

logger = logging.getLogger(__name__)

EXPERIENCE_SCORES = {"Beginner": 1, "Intermediate": 2, "Expert": 3}

# Final score is a deterministic weighted formula (rating 40%, experience 30%,
# demo video 30%). No LLM ever produces or adjusts the number.
LOCAL_WEIGHTS = {"rating": 0.4, "experience": 0.3, "video_quality": 0.3}

# Demo video is OPTIONAL. This neutral score (on the same 0-10 scale Gemini
# returns) is used for the demo-video component when the user has not uploaded
# a video, or when Gemini analysis of the video failed for any reason.
DEFAULT_VIDEO_SCORE = 5.0

# Kept for backward compatibility. Cache freshness is now decided by
# ``cached_matches_inputs_hash`` only (stable results must not change just
# because 24 hours elapsed).
MATCH_CACHE_TTL_SECONDS = 24 * 60 * 60

# Bump when candidate eligibility / payload format / scoring inputs change so
# stale cached match lists written by older logic are never served.
MATCH_CACHE_VERSION = 3

_REASON_MAX_LEN = 200

# One lock per requesting user so concurrent requests (React StrictMode mounts,
# Discover + Dashboard, retries) cannot run two LLM/pipeline passes at once.
_user_locks: dict[str, asyncio.Lock] = {}
_user_locks_guard = threading.Lock()


def _normalize_skill(name: Optional[str]) -> str:
    """Canonical skill name used by the match gate: lowercase + trimmed."""
    return (name or "").strip().lower()


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _matches_signature(user: User) -> str:
    """Legacy signature of the requesting user's skills.

    Retained for backward-compatible cache documents/tests. The authoritative
    freshness key is ``_inputs_hash`` below, which also covers candidate data.
    """
    teaching = sorted(_normalize_skill(s.skill_name) for s in user.skills_teaching)
    learning = sorted(_normalize_skill(s) for s in user.skills_learning)
    return f"v{MATCH_CACHE_VERSION}|" + "::".join(teaching) + "|" + "::".join(learning)


def invalidate_matches_cache(user: User) -> None:
    """Drop the cached match results (caller is responsible for saving)."""
    user.cached_matches = None
    user.cached_matches_updated_at = None
    user.cached_matches_signature = None
    user.cached_matches_inputs_hash = None


async def invalidate_matches_for_candidate(candidate_id) -> None:
    """Invalidate every user's cache that contains ``candidate_id``.

    Used when data that feeds a candidate's score changes (rating/review,
    experience level, teaching/learning skills, demo-video score). The
    ``inputs_hash`` check is the safety net; this hook makes the change visible
    immediately for all affected learners.
    """
    cid = str(candidate_id)
    try:
        await User.get_motor_collection().update_many(
            {"cached_matches.user_id": cid},
            {
                "$set": {
                    "cached_matches": None,
                    "cached_matches_updated_at": None,
                    "cached_matches_signature": None,
                    "cached_matches_inputs_hash": None,
                }
            },
        )
    except Exception as exc:  # never fail the mutation that triggered this
        logger.warning("[MATCH] Failed to invalidate caches for candidate %s: %s", cid, exc)


async def _cache_matches(user: User, inputs_hash: str, matches: list) -> None:
    user.cached_matches = matches
    user.cached_matches_inputs_hash = inputs_hash
    user.cached_matches_signature = _matches_signature(user)
    user.cached_matches_updated_at = datetime.utcnow()
    await user.save()


def _dedupe_and_sort(matches: list[dict]) -> list[dict]:
    """One entry per user (highest score wins), ordered stably.

    Ordering: score desc, rating desc, user_id asc. The final user_id key makes
    ties deterministic even when Mongo/Gemini return candidates in a different
    order.
    """
    best: dict[str, dict] = {}
    for m in matches:
        uid = str(m.get("user_id"))
        prev = best.get(uid)
        if prev is None or (m.get("score") or 0) > (prev.get("score") or 0):
            best[uid] = m

    return sorted(
        best.values(),
        key=lambda x: (
            -(x.get("score") or 0),
            -(x.get("_rating") or 0),
            str(x.get("user_id") or ""),
        ),
    )


def _public_matches(matches: list[dict], limit: int) -> list[dict]:
    """Sort, dedupe, slice, and strip internal (underscore-prefixed) fields."""
    return [
        {k: v for k, v in m.items() if not str(k).startswith("_")}
        for m in _dedupe_and_sort(list(matches))[:limit]
    ]


def _local_score(candidate: dict) -> float:
    """Normalized 0..1 deterministic score component calculation."""
    rating = _clamp(float(candidate.get("rating") or 0.0), 0.0, 5.0)
    rating_norm = rating / 5.0

    exp = candidate.get("experience_level", "Beginner")
    exp_score = EXPERIENCE_SCORES.get(exp, EXPERIENCE_SCORES["Beginner"])
    exp_norm = exp_score / 3.0

    vq = candidate.get("video_quality_score")
    vq_value = DEFAULT_VIDEO_SCORE if vq is None else _clamp(float(vq), 0.0, 10.0)
    vq_norm = vq_value / 10.0

    return (
        LOCAL_WEIGHTS["rating"] * rating_norm
        + LOCAL_WEIGHTS["experience"] * exp_norm
        + LOCAL_WEIGHTS["video_quality"] * vq_norm
    )


def _score_to_int(raw_score: float) -> int:
    """Convert the 0..1 weighted score to an integer percentage (half-up)."""
    return max(0, min(100, int(math.floor(raw_score * 100.0 + 0.5))))


def _effective_video_score(skill: TeachingSkill) -> float:
    """Demo-video component used for ranking this teaching skill.

    - Gemini-generated score → when analysis succeeded (cached on the skill).
    - DEFAULT_VIDEO_SCORE (5.0/10) → when no demo video exists, or when the
      Gemini analysis failed.

    Users are never excluded or zero-scored for missing a demo video.
    """
    if skill.video_quality_score is not None:
        return float(skill.video_quality_score)
    return DEFAULT_VIDEO_SCORE


def _skill_inputs(candidate: User) -> list[dict]:
    skills = []
    for s in candidate.skills_teaching:
        skills.append({
            "skill_name": _normalize_skill(s.skill_name),
            "demo_video_url": s.demo_video_url or "",
            "rating": round(float(s.rating_avg or 0.0), 6),
            "video_quality_score": round(float(_effective_video_score(s)), 6),
        })
    return sorted(
        skills,
        key=lambda x: (
            x["skill_name"],
            x["demo_video_url"],
            x["rating"],
            x["video_quality_score"],
        ),
    )


def _inputs_hash(user: User, candidates: list[User]) -> str:
    """Hash every input that can change a match score.

    Key = requesting user + their skills/experience + the candidate set and
    each candidate's scoring inputs (skills, rating, experience, demo video,
    demo-video score). Pure metadata (timestamps, limit) is deliberately
    excluded so ``limit`` changes never recompute or reshuffle results.
    """
    payload = {
        "version": MATCH_CACHE_VERSION,
        "user_id": str(user.id),
        "learning": sorted(_normalize_skill(s) for s in user.skills_learning),
        "teaching": sorted(_normalize_skill(s.skill_name) for s in user.skills_teaching),
        "experience_level": user.experience_level,
        "candidates": [
            {
                "user_id": str(c.id),
                "experience_level": c.experience_level,
                "teaching": _skill_inputs(c),
                "learning": sorted(_normalize_skill(s) for s in c.skills_learning),
            }
            for c in sorted(candidates, key=lambda x: str(x.id))
        ],
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def _db_filter(user: User) -> list[User]:
    """Return candidate users relevant to the CURRENT user.

    Candidates teach a skill the current user wants to learn, OR want to learn a
    skill the current user teaches. Candidate selection is driven entirely by the
    current user's own skills (never a static/global "top teachers" set), and the
    current user is always excluded from their own pool. Results are sorted by
    ``_id`` so the candidate set itself is deterministic.
    """
    user_learning = {_normalize_skill(s) for s in user.skills_learning}
    user_teaching = {_normalize_skill(s.skill_name) for s in user.skills_teaching}

    if not user_learning and not user_teaching:
        return []

    current_user_id = str(user.id)

    # Skill-driven prefilter. Patterns are case-insensitive and tolerate stored
    # whitespace, matching the Python-level normalized comparison below.
    collection = User.get_motor_collection()
    teach_names = [
        re.compile(rf"^\s*{re.escape(s)}\s*$", re.IGNORECASE) for s in sorted(user_learning)
    ]
    learn_names = [
        re.compile(rf"^\s*{re.escape(s)}\s*$", re.IGNORECASE) for s in sorted(user_teaching)
    ]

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

    all_users = [
        u async for u in collection.find(query).sort("_id", 1).limit(500)
    ]

    candidates = []
    for u in all_users:
        if str(u["_id"]) == current_user_id:
            continue

        try:
            model = User.model_validate(u)
        except Exception:
            continue

        u_teach = {_normalize_skill(s.skill_name) for s in model.skills_teaching}
        u_learn = {_normalize_skill(s) for s in model.skills_learning}

        teaches_what_i_learn = u_teach & user_learning
        learns_what_i_teach = u_learn & user_teaching

        if teaches_what_i_learn or learns_what_i_teach:
            candidates.append(model)

    candidates.sort(key=lambda c: str(c.id))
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

        response = await asyncio.to_thread(
            model.generate_content,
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
            generation_config={"temperature": 0.0, "top_p": 0.0},
        )

        text = response.text.strip()
        match = re.search(r'\{[^}]+\}', text)
        if match:
            data = json.loads(match.group())
            score = float(data.get("score", DEFAULT_VIDEO_SCORE))
            return round(_clamp(score, 1.0, 10.0), 2)

    except Exception as e:
        logger.error(f"Video quality scoring failed for {video_url}: {e}")

    return None


async def _gemini_rank(candidates_data: list[dict], learner_context: dict) -> list[dict]:
    """Generate explanation text only. NEVER produces or changes scores.

    Returns ``[{"user_id", "reason"}]``. The caller ignores any ``score`` field,
    so an LLM failure (or a hallucinated score) cannot alter match numbers.
    """
    if not candidates_data:
        return []

    prompt = (
        "You write short, factual explanations for precomputed peer-learning match scores "
        "on a platform called SkillSphere. "
        "The score (0-100) has ALREADY been calculated by a deterministic formula: "
        "rating 40%, experience 30%, demo video quality 30%. "
        "NEVER invent, change, or recompute a score. Use only the numbers provided.\n\n"
        f"LEARNER CONTEXT:\n{json.dumps(learner_context, indent=2, sort_keys=True)}\n\n"
        "CANDIDATES (each already has its final 'score'):\n"
        f"{json.dumps(candidates_data, indent=2, sort_keys=True)}\n\n"
        "Return a JSON array ONLY, no markdown, no commentary. Each object must have:\n"
        '- "user_id": the candidate ID string (copied exactly)\n'
        '- "reason": a short string (max 140 chars) explaining the provided score\n\n'
        "Return at most one result per candidate. Return ONLY the JSON array."
    )

    try:
        model = get_gemini_client()
        if not model:
            return []
        response = await asyncio.to_thread(
            model.generate_content,
            prompt,
            generation_config={"temperature": 0.0, "top_p": 0.0, "max_output_tokens": 4096},
        )

        text = response.text.strip()
        match = re.search(r'\[[\s\S]*\]', text)
        if match:
            results = json.loads(match.group())
            validated = []
            for r in results:
                if not isinstance(r, dict):
                    continue
                if "user_id" in r and "reason" in r:
                    reason = str(r["reason"]).strip()
                    if reason:
                        validated.append({
                            "user_id": str(r["user_id"]),
                            "reason": reason[:_REASON_MAX_LEN],
                        })
            return validated

    except Exception as e:
        logger.warning(f"Gemini explanation generation failed: {e}")

    return []


def _best_teaching_skill(candidate: User) -> Optional[TeachingSkill]:
    """Best teaching skill with a deterministic tie-break (rating, then name)."""
    if not candidate.skills_teaching:
        return None
    return sorted(
        candidate.skills_teaching,
        key=lambda s: (-(s.rating_avg or 0.0), _normalize_skill(s.skill_name)),
    )[0]


def _skill_entry(skill: TeachingSkill, match_direction: str, display_name: str) -> dict:
    return {
        "skill_name": display_name,
        "rating": skill.rating_avg,
        "sessions_taught": skill.sessions_taught,
        "has_certificate": len(skill.certificates) > 0,
        "video_quality_score": _effective_video_score(skill),
        "match_direction": match_direction,
    }


def _relevant_skills(candidate: User, user_learning: set[str], user_teaching: set[str]):
    """Return (relevant_skills, best_entry, direction) or (None, None, None)."""
    # Direction 1: candidate teaches something the current user wants to learn.
    direction_one = [
        _skill_entry(s, "they_teach_you", s.skill_name)
        for s in candidate.skills_teaching
        if _normalize_skill(s.skill_name) in user_learning
    ]
    if direction_one:
        best = sorted(
            direction_one,
            key=lambda x: (-(x.get("rating") or 0.0), _normalize_skill(x["skill_name"])),
        )[0]
        return direction_one, best, "they_teach_you"

    # Direction 2: candidate wants to learn something the current user teaches.
    matched_learning = [
        s for s in candidate.skills_learning if _normalize_skill(s) in user_teaching
    ]
    if not matched_learning:
        return None, None, None

    best_teach = _best_teaching_skill(candidate)
    relevant = []
    for learned in sorted(matched_learning, key=_normalize_skill):
        if best_teach is not None:
            entry = _skill_entry(best_teach, "they_learn_from_you", learned)
        else:
            entry = {
                "skill_name": learned,
                "rating": None,
                "sessions_taught": 0,
                "has_certificate": False,
                "video_quality_score": DEFAULT_VIDEO_SCORE,
                "match_direction": "they_learn_from_you",
            }
        relevant.append(entry)

    best = sorted(
        relevant,
        key=lambda x: (-(x.get("rating") or 0.0), _normalize_skill(x["skill_name"])),
    )[0]
    return relevant, best, "they_learn_from_you"


def _build_candidates_data(user: User, candidates: list[User]) -> list[dict]:
    user_learning = {_normalize_skill(s) for s in user.skills_learning}
    user_teaching = {_normalize_skill(s.skill_name) for s in user.skills_teaching}

    candidates_data = []
    for candidate in candidates:
        relevant_skills, best, direction = _relevant_skills(
            candidate, user_learning, user_teaching
        )
        if not relevant_skills or best is None:
            continue

        raw_score = _local_score({
            "rating": best.get("rating"),
            "experience_level": candidate.experience_level,
            "video_quality_score": best.get("video_quality_score"),
        })
        score = _score_to_int(raw_score)

        item = {
            "user_id": str(candidate.id),
            "name": candidate.name,
            "location": candidate.location,
            "experience_level": candidate.experience_level,
            "profile_photo": candidate.profile_photo,
            "relevant_skills": relevant_skills,
            "best_skill": best.get("skill_name", ""),
            "rating": best.get("rating"),
            "has_certificate": best.get("has_certificate", False),
            "video_quality_score": best.get(
                "video_quality_score", DEFAULT_VIDEO_SCORE
            ),
            "match_direction": direction,
            "score": score,
        }
        candidates_data.append(item)

    candidates_data.sort(key=lambda x: str(x["user_id"]))
    return candidates_data


def _build_local_reason(c: dict) -> str:
    """Deterministic templated explanation used when the LLM is unavailable."""
    parts = []
    skill = c.get("best_skill")
    if skill:
        parts.append(f"{skill} match")

    rating = c.get("rating")
    if rating is not None:
        parts.append(f"rated {float(rating):g}/5")
    else:
        parts.append("no ratings yet")

    parts.append(f"{c.get('experience_level', 'Beginner')} level")

    vq = c.get("video_quality_score")
    if vq is not None:
        parts.append(f"demo video {float(vq):g}/10")
    else:
        parts.append(f"demo video {DEFAULT_VIDEO_SCORE:g}/10 (default)")

    if c.get("has_certificate"):
        parts.append("certified")

    return ", ".join(parts)[:_REASON_MAX_LEN] or "Good match"


def _get_user_lock(user_id: str) -> asyncio.Lock:
    with _user_locks_guard:
        lock = _user_locks.get(user_id)
        if lock is None:
            lock = asyncio.Lock()
            _user_locks[user_id] = lock
        return lock


async def get_matches_for_user(user_id: str, limit: int = 20, force: bool = False) -> list[dict]:
    user = await User.get(user_id)
    if not user:
        return []

    lock = _get_user_lock(str(user.id))
    async with lock:
        return await _get_matches_for_user_locked(user, limit=limit, force=force)


async def _get_matches_for_user_locked(user: User, limit: int, force: bool) -> list[dict]:
    current_user_id = str(user.id)

    # ── Step 1: deterministic skill-driven candidate retrieval ──────────
    candidates = await _db_filter(user)
    if not candidates:
        logger.info(
            "[MATCH] user=%s cache_miss reason=no_candidates source=formula",
            current_user_id,
        )
        return []

    # ── Step 2: cache lookup keyed by the full inputs hash ──────────────
    inputs_hash = _inputs_hash(user, candidates)
    if (
        not force
        and user.cached_matches is not None
        and user.cached_matches_inputs_hash == inputs_hash
    ):
        logger.info(
            "[MATCH] user=%s cache_hit inputs_hash=%s source=formula reason_source=cache",
            current_user_id,
            inputs_hash,
        )
        return _public_matches(list(user.cached_matches), limit)

    logger.info(
        "[MATCH] user=%s cache_miss inputs_hash=%s force=%s source=formula",
        current_user_id,
        inputs_hash,
        force,
    )

    # ── Step 3: lazy demo-video scoring (only on recompute) ─────────────
    # Demo video is OPTIONAL: Gemini is only called when a demo video exists
    # and has not been scored yet. No-video users use DEFAULT_VIDEO_SCORE.
    for candidate in candidates:
        candidate_changed = False
        for skill in candidate.skills_teaching:
            if skill.video_quality_score is not None or not skill.demo_video_url:
                continue
            try:
                score = await _score_video_quality(skill.demo_video_url, skill.skill_name)
                if score is not None:
                    skill.video_quality_score = score
                    await candidate.save()
                    candidate_changed = True
            except Exception as e:
                logger.warning(
                    f"Demo video analysis failed for {skill.demo_video_url}: {e}"
                )
        if candidate_changed:
            await invalidate_matches_for_candidate(str(candidate.id))

    # Recompute the hash after any video score was persisted so the next
    # request hits the cache instead of re-running video analysis.
    inputs_hash = _inputs_hash(user, candidates)

    # ── Step 4: deterministic Python scoring ───────────────────────────
    candidates_data = _build_candidates_data(user, candidates)
    if not candidates_data:
        await _cache_matches(user, inputs_hash, [])
        logger.info(
            "[MATCH] user=%s source=formula reason_source=none inputs_hash=%s results=0",
            current_user_id,
            inputs_hash,
        )
        return []

    # Learner context is used for explanation text only.
    learner_context = {
        "user_id": current_user_id,
        "wants_to_learn": sorted(_normalize_skill(s) for s in user.skills_learning),
        "teaches": sorted(_normalize_skill(s.skill_name) for s in user.skills_teaching),
        "experience_level": user.experience_level,
        "interests": user.interests,
        "location": user.location,
    }

    # ── Step 5: optional LLM explanation (never touches the score) ─────
    try:
        explanation_results = await _gemini_rank(candidates_data, learner_context)
    except Exception as exc:
        logger.warning("[MATCH] Explanation generation failed: %s", exc)
        explanation_results = []
    reason_map = {
        str(r["user_id"]): r["reason"]
        for r in explanation_results
        if r.get("user_id") and r.get("reason")
    }
    reason_source = "llm_explanation" if reason_map else "fallback"

    entries = []
    for c in candidates_data:
        entries.append({
            "user_id": c["user_id"],
            "name": c["name"],
            "location": c["location"],
            "experience_level": c["experience_level"],
            "profile_photo": c["profile_photo"],
            "score": c["score"],
            "reason": reason_map.get(c["user_id"]) or _build_local_reason(c),
            "_rating": c.get("rating") or 0,
        })

    ranked = _dedupe_and_sort(entries)
    await _cache_matches(user, inputs_hash, ranked)

    logger.info(
        "[MATCH] user=%s source=formula reason_source=%s inputs_hash=%s results=%d",
        current_user_id,
        reason_source,
        inputs_hash,
        len(ranked),
    )
    return _public_matches(ranked, limit)
