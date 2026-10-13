"""Automated tests: the candidate pipeline must feed Gemini ALL eligible
users (not just one direction / one case variant), and stale single-entry
caches from older logic must be recomputed.

Root cause this guards against: `_db_filter` marks a user eligible when they
teach what I want to learn OR want to learn what I teach, but the Gemini
payload builder only looked at the first direction (and the Mongo prefilter
was case-sensitive), collapsing e.g. 4 eligible candidates down to 1 — so the
AI Recommended section displayed a single user.

TEST A - Candidates eligible via "learns what I teach" reach Gemini + results
TEST B - Mixed-case stored skills are still retrieved ("ZZCase_Lang" / "zzcase_lang")
TEST C - A stale old-format cache entry (single recommendation) is ignored
         and recomputed instead of being served for 24h

Run from the backend directory:

    venv\\Scripts\\python.exe -m pytest -v
"""
from datetime import datetime

import pytest

from app.models.user import User, TeachingSkill
from app.services import matching as matching_svc

from .conftest import run

SKILL_MY_TEACH = "zzdir_myteach"
SKILL_MY_LEARN = "zzdir_mylearn"
SKILL_UNRELATED = "zzdir_unrelated"
SKILL_CASE_LEARN = "zzcase_lang"
SKILL_CASE_TEACH = "ZZCase_Lang"


# ──────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────
async def _purge_leftovers():
    await User.get_motor_collection().delete_many(
        {"email": {"$regex": "^matchc_"}}
    )


async def _make_user(tag, skills_teaching=None, skills_learning=None):
    user = User(
        first_name="MatchC",
        last_name=tag,
        email=f"matchc_{tag}@skillsphere.test",
        email_verified=True,
        profile_complete=True,
        skills_teaching=[
            TeachingSkill(skill_name=s, rating_avg=4.5)
            for s in (skills_teaching or [])
        ],
        skills_learning=list(skills_learning or []),
    )
    await user.insert()
    return user


async def _build_pool():
    await _purge_leftovers()

    users = {}
    users["requester"] = await _make_user(
        "requester",
        skills_teaching=[SKILL_MY_TEACH],
        skills_learning=[SKILL_MY_LEARN],
    )
    # Direction 1: teaches what the requester wants to learn.
    users["teacher_cand"] = await _make_user(
        "teacher_cand", skills_teaching=[SKILL_MY_LEARN]
    )
    # Direction 2: wants to learn what the requester teaches (teaches nothing
    # the requester wants — this is the direction that used to be dropped).
    users["student_cand"] = await _make_user(
        "student_cand",
        skills_teaching=[SKILL_UNRELATED],
        skills_learning=[SKILL_MY_TEACH],
    )
    users["student_bare"] = await _make_user(
        "student_bare", skills_learning=[SKILL_MY_TEACH]
    )
    # Mixed-case pair for the case-insensitivity test.
    users["case_requester"] = await _make_user(
        "case_requester", skills_learning=[SKILL_CASE_LEARN]
    )
    users["case_teacher"] = await _make_user(
        "case_teacher", skills_teaching=[SKILL_CASE_TEACH]
    )
    return users


@pytest.fixture(scope="module")
def users():
    pool = run(_build_pool())
    yield pool
    run(_purge_leftovers())


def _spy_factory():
    """Fake `_gemini_rank` that records the payload and ranks everyone in it."""
    captured = {"candidates_data": None, "learner_context": None}

    async def _fake_rank(candidates_data, learner_context):
        captured["candidates_data"] = candidates_data
        captured["learner_context"] = learner_context
        return [
            {
                "user_id": c["user_id"],
                "score": float(100 - i * 5),
                "reason": "spy rank",
            }
            for i, c in enumerate(candidates_data)
        ]

    return _fake_rank, captured


def _run_matches(user, monkeypatch, force=True):
    fake_rank, captured = _spy_factory()
    monkeypatch.setattr(matching_svc, "_gemini_rank", fake_rank)
    matches = run(
        matching_svc.get_matches_for_user(str(user.id), limit=5, force=force)
    )
    return matches, captured


# ──────────────────────────────────────────────────────────────────────
# TEST A — both eligibility directions reach Gemini and the results
# ──────────────────────────────────────────────────────────────────────
def test_both_eligibility_directions_reach_gemini(users, monkeypatch):
    requester = users["requester"]
    matches, captured = _run_matches(requester, monkeypatch)

    eligible = {
        str(users["teacher_cand"].id),
        str(users["student_cand"].id),
        str(users["student_bare"].id),
    }
    payload_ids = {c["user_id"] for c in captured["candidates_data"]}

    # Nothing eligible was dropped on the way to the AI ranking stage.
    assert payload_ids == eligible
    assert {m["user_id"] for m in matches} == eligible
    assert len(matches) == 3
    scores = [m["score"] for m in matches]
    assert scores == sorted(scores, reverse=True)

    by_id = {c["user_id"]: c for c in captured["candidates_data"]}
    assert (
        by_id[str(users["teacher_cand"].id)]["relevant_skills"][0]["match_direction"]
        == "they_teach_you"
    )
    assert (
        by_id[str(users["student_cand"].id)]["relevant_skills"][0]["match_direction"]
        == "they_learn_from_you"
    )
    assert (
        by_id[str(users["student_bare"].id)]["relevant_skills"][0]["match_direction"]
        == "they_learn_from_you"
    )


# ──────────────────────────────────────────────────────────────────────
# TEST B — mixed-case stored skills are still retrieved
# ──────────────────────────────────────────────────────────────────────
def test_candidate_retrieval_is_case_insensitive(users, monkeypatch):
    case_requester = users["case_requester"]
    case_teacher_id = str(users["case_teacher"].id)

    matches, captured = _run_matches(case_requester, monkeypatch)

    assert case_teacher_id in {c["user_id"] for c in captured["candidates_data"]}
    assert case_teacher_id in {m["user_id"] for m in matches}
    assert len(matches) == 1


# ──────────────────────────────────────────────────────────────────────
# TEST C — stale old-format single-entry cache is recomputed, not served
# ──────────────────────────────────────────────────────────────────────
def test_stale_old_format_cache_is_recomputed(users, monkeypatch):
    requester = users["requester"]

    # Simulate a cache written by the old logic: one recommendation and the
    # pre-versioning signature format ("teach|learn").
    requester.cached_matches = [{
        "user_id": str(users["teacher_cand"].id),
        "name": "Stale",
        "location": None,
        "experience_level": "Beginner",
        "profile_photo": None,
        "score": 42.0,
        "reason": "stale single entry",
    }]
    teaching = sorted(s.skill_name.lower().strip() for s in requester.skills_teaching)
    learning = sorted(s.lower().strip() for s in requester.skills_learning)
    requester.cached_matches_signature = "::".join(teaching) + "|" + "::".join(learning)
    requester.cached_matches_updated_at = datetime.utcnow()
    run(requester.save())

    # No force: the old signature must NOT match, so a fresh multi-candidate
    # computation runs instead of serving the stale single recommendation.
    matches, captured = _run_matches(requester, monkeypatch, force=False)

    assert len(matches) == 3
    assert len(captured["candidates_data"]) == 3
    assert all(m["reason"] != "stale single entry" for m in matches)
