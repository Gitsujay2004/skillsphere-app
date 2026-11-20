import json
import traceback
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.models.user import User
from app.models.quiz_result import QuizResult
from app.models.quiz_cache import QuizCache
from app.core.security import get_current_user
from app.core.gemini import get_gemini_client
from app.services.resume_analysis import current_analysis_for_user

router = APIRouter()


class QuizRequest(BaseModel):
    skill: str


class QuizSubmitRequest(BaseModel):
    skill: str
    questions: list[dict]
    answers: list[int]


def get_detected_quiz_skills(user: User) -> list[str]:
    """Skills extracted from the CURRENT user's latest resume analysis.

    This is the single source of truth for which skills a quiz may be
    generated for. It is never a hardcoded, default, or global skill list.
    """
    analysis = current_analysis_for_user(user) or {}
    raw = analysis.get("resume_skills") or []
    if not isinstance(raw, list):
        return []
    return [s.strip() for s in raw if isinstance(s, str) and s.strip()]


def match_detected_skill(detected: list[str], requested: str) -> str | None:
    """Return the canonical detected skill matching `requested` (case-insensitive),
    or None when the skill is not part of the current resume analysis."""
    wanted = (requested or "").strip().casefold()
    if not wanted:
        return None
    for skill in detected:
        if skill.casefold() == wanted:
            return skill
    return None


def _cache_filters(user: User, skill: str):
    filters = [
        QuizCache.user_id == str(user.id),
        QuizCache.skill == skill,
    ]
    content_hash = getattr(user, "resume_content_hash", None)
    if content_hash:
        filters.append(QuizCache.resume_content_hash == content_hash)
    return filters


QUIZ_PROMPT = """You are a technical interview coach. Generate a skill quiz for the following:

Skill: {skill}
User experience level: {experience_level}

Generate exactly 8 multiple-choice questions. Each question should test practical knowledge of {skill}.

Respond with ONLY valid JSON (no markdown, no explanation) in this exact format:
{{
  "questions": [
    {{
      "question": "Question text here?",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "correct_index": 0,
      "explanation": "Brief explanation of the correct answer"
    }}
  ]
}}

Guidelines:
- Mix difficulty: some foundational, some intermediate, some advanced based on the experience level.
- Focus on practical, real-world scenarios rather than trivia.
- Each question must have exactly 4 options.
- correct_index is 0-based (0 = first option).
- Explanations should be concise (1-2 sentences).
"""


@router.post("")
async def generate_quiz(
    body: QuizRequest,
    regenerate: bool = Query(False),
    user: User = Depends(get_current_user),
):
    detected_skills = get_detected_quiz_skills(user)
    if not detected_skills:
        raise HTTPException(
            status_code=400,
            detail="No skills detected from your resume — upload and analyse your resume before taking a quiz",
        )
    skill = match_detected_skill(detected_skills, body.skill)
    if skill is None:
        raise HTTPException(
            status_code=400,
            detail=f"'{body.skill.strip()}' is not a skill detected in your resume — only detected resume skills can be quizzed",
        )

    if not regenerate:
        cached = await QuizCache.find_one(*_cache_filters(user, skill))
        if cached:
            return {"questions": cached.questions, "cached": True}

    model = get_gemini_client()
    if not model:
        raise HTTPException(status_code=503, detail="AI features are currently unavailable — Gemini API key is not configured")

    try:
        response = model.generate_content(
            QUIZ_PROMPT.format(
                skill=skill,
                experience_level=user.experience_level,
            )
        )
        raw = response.text.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1] if "\n" in raw else raw[3:]
            if raw.endswith("```"):
                raw = raw[:-3]
            raw = raw.strip()
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Could not generate quiz — please try again")
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Quiz generation failed — please try again later")

    questions = data.get("questions", [])
    if not questions:
        raise HTTPException(status_code=500, detail="No questions were generated — please try again")

    existing = await QuizCache.find_one(*_cache_filters(user, skill))
    if existing:
        existing.questions = questions
        existing.experience_level = user.experience_level
        existing.resume_content_hash = getattr(user, "resume_content_hash", None)
        existing.created_at = datetime.utcnow()
        await existing.save()
    else:
        cache = QuizCache(
            user_id=str(user.id),
            skill=skill,
            experience_level=user.experience_level,
            resume_content_hash=getattr(user, "resume_content_hash", None),
            questions=questions,
        )
        await cache.insert()

    return {"questions": questions}


@router.post("/submit")
async def submit_quiz(body: QuizSubmitRequest, user: User = Depends(get_current_user)):
    score = 0
    for i, q in enumerate(body.questions):
        if i < len(body.answers) and body.answers[i] == q.get("correct_index", -1):
            score += 1

    result = QuizResult(
        user_id=str(user.id),
        skill=body.skill,
        score=score,
        total=len(body.questions),
        questions=body.questions,
        answers=body.answers,
    )
    await result.insert()

    return {
        "id": str(result.id),
        "skill": body.skill,
        "score": score,
        "total": len(body.questions),
        "created_at": result.created_at.isoformat(),
    }


@router.get("/results")
async def get_quiz_results(user: User = Depends(get_current_user)):
    results = await QuizResult.find(
        QuizResult.user_id == str(user.id)
    ).sort(-QuizResult.created_at).to_list()

    return {
        "results": [
            {
                "id": str(r.id),
                "skill": r.skill,
                "score": r.score,
                "total": r.total,
                "created_at": r.created_at.isoformat(),
            }
            for r in results
        ]
    }
