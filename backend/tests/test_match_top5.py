"""Automated tests: the match API returns MULTIPLE AI recommendations —
the top 5, sorted by score (highest first), deduplicated by user.

Covered scenarios (see the project spec):

TEST 1 - 5 valid candidates → 5 recommendations (service + GET /api/match?limit=5)
TEST 2 - Results are sorted by score, highest → lowest
TEST 3 - 8 candidates → only the top 5 are returned
TEST 4 - Only 3 candidates → 3 recommendations (dynamic, no padding)
TEST 5 - Duplicate user_ids are deduplicated, keeping the highest score
TEST 6 - No eligible candidates → empty list (Gemini never called)
TEST 7 - Cached (legacy, unsorted/duplicated) results are normalized on read
TEST 8 - Gemini ranks fewer than eligible → remaining eligible users are
         topped up with local weighted scores (5 eligible → always 5)

Gemini ranking is faked per-test (monkeypatched `_gemini_rank`) so scores are
deterministic; no network access.

Run from the backend directory:

    venv\\Scripts\\python.exe -m pytest -v
"""
from datetime import datetime

import httpx
import pytest

from app.main import app
from app.core.security import get_current_user
from app.models.user import User, TeachingSkill
from app.services import matching as matching_svc

from .conftest import run

# Unique lowercase skills (the Mongo skill prefilter is case-sensitive on the
# stored value, and these must never collide with real seed/test data).
SKILL_FIVE = "zztop5_alpha"
SKILL_EIGHT = "zztop5_beta"
SKILL_THREE = "zztop5_gamma"
SKILL_TWO = "zztop5_delta"
SKILL_NONE = "zztop5_nobody"


# ──────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────
async def _purge_leftovers():
    await User.get_motor_collection().delete_many(
        {"email": {"$regex": "^top5_"}}
    )


async def _make_user(tag, skills_teaching=None, skills_learning=None):
    user = User(
        first_name="Top5",
        last_name=tag,
        email=f"top5_{tag}@skillsphere.test",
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

    learners = {}
    teachers = {}
    for key, skill, count in (
        ("five", SKILL_FIVE, 5),
        ("eight", SKILL_EIGHT, 8),
        ("three", SKILL_THREE, 3),
        ("two", SKILL_TWO, 2),
    ):
        learners[key] = await _make_user(f"learner_{key}", skills_learning=[skill])
        teachers[key] = [
            await _make_user(f"teacher_{key}_{i}", skills_teaching=[skill])
            for i in range(count)
        ]
    learners["none"] = await _make_user("learner_none", skills_learning=[SKILL_NONE])
    return {"learners": learners, "teachers": teachers}


@pytest.fixture(scope="module")
def pool():
    users = run(_build_pool())
    yield users
    run(_purge_leftovers())


def _rank_factory(pairs):
    """Fake `_gemini_rank` returning entries exactly in the given order."""
    async def _fake_rank(candidates_data, learner_context):
        return [
            {"user_id": uid, "score": float(score), "reason": f"AI ranked {score}"}
            for uid, score in pairs
        ]
    return _fake_rank


def _scores(matches):
    return [m["score"] for m in matches]


def _login(user):
    app.dependency_overrides[get_current_user] = lambda: user


def _logout():
    app.dependency_overrides.pop(get_current_user, None)


async def _get_matches(limit, force=False):
    url = f"/api/match?limit={limit}" + ("&force=true" if force else "")
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.get(url)


# ──────────────────────────────────────────────────────────────────────
# TEST 1 — 5 candidates → 5 recommendations (service + API)
# ──────────────────────────────────────────────────────────────────────
def test_five_candidates_return_five_recommendations(pool, monkeypatch):
    learner = pool["learners"]["five"]
    teacher_ids = sorted(str(t.id) for t in pool["teachers"]["five"])

    pairs = list(zip(teacher_ids, [95, 91, 87, 82, 78]))
    monkeypatch.setattr(matching_svc, "_gemini_rank", _rank_factory(pairs))

    matches = run(
        matching_svc.get_matches_for_user(str(learner.id), limit=5, force=True)
    )
    assert len(matches) == 5
    assert {m["user_id"] for m in matches} == set(teacher_ids)

    # The HTTP endpoint must expose the same 5 recommendations.
    try:
        _login(learner)
        resp = run(_get_matches(5, force=True))
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["count"] == 5
        assert len(data["matches"]) == 5
        assert {m["user_id"] for m in data["matches"]} == set(teacher_ids)
    finally:
        _logout()


# ──────────────────────────────────────────────────────────────────────
# TEST 2 — results sorted by score, highest → lowest
# ──────────────────────────────────────────────────────────────────────
def test_results_are_sorted_highest_first(pool, monkeypatch):
    learner = pool["learners"]["five"]
    teacher_ids = [str(t.id) for t in pool["teachers"]["five"]]

    # Gemini returns scores in scrambled order.
    scrambled = [71, 95, 82, 90, 76]
    pairs = list(zip(teacher_ids, scrambled))
    monkeypatch.setattr(matching_svc, "_gemini_rank", _rank_factory(pairs))

    matches = run(
        matching_svc.get_matches_for_user(str(learner.id), limit=5, force=True)
    )
    assert _scores(matches) == [95, 90, 82, 76, 71]


# ──────────────────────────────────────────────────────────────────────
# TEST 3 — 8 candidates → only the top 5
# ──────────────────────────────────────────────────────────────────────
def test_eight_candidates_return_top_five(pool, monkeypatch):
    learner = pool["learners"]["eight"]
    teacher_ids = [str(t.id) for t in pool["teachers"]["eight"]]

    pairs = list(zip(teacher_ids, [55, 66, 77, 88, 99, 61, 72, 84]))
    monkeypatch.setattr(matching_svc, "_gemini_rank", _rank_factory(pairs))

    matches = run(
        matching_svc.get_matches_for_user(str(learner.id), limit=5, force=True)
    )
    assert len(matches) == 5
    assert _scores(matches) == [99, 88, 84, 77, 72]
    assert set(m["user_id"] for m in matches) <= set(teacher_ids)


# ──────────────────────────────────────────────────────────────────────
# TEST 4 — only 3 candidates → 3 recommendations (no padding)
# ──────────────────────────────────────────────────────────────────────
def test_three_candidates_return_three(pool, monkeypatch):
    learner = pool["learners"]["three"]
    teacher_ids = [str(t.id) for t in pool["teachers"]["three"]]

    pairs = list(zip(teacher_ids, [80, 65, 95]))
    monkeypatch.setattr(matching_svc, "_gemini_rank", _rank_factory(pairs))

    matches = run(
        matching_svc.get_matches_for_user(str(learner.id), limit=5, force=True)
    )
    assert len(matches) == 3
    assert _scores(matches) == [95, 80, 65]
    assert {m["user_id"] for m in matches} == set(teacher_ids)


# ──────────────────────────────────────────────────────────────────────
# TEST 5 — duplicate user_ids deduplicated, highest score kept
# ──────────────────────────────────────────────────────────────────────
def test_duplicate_user_ids_are_deduplicated(pool, monkeypatch):
    # Only 2 eligible users for this learner, but Gemini emits A twice.
    learner = pool["learners"]["two"]
    teacher_ids = [str(t.id) for t in pool["teachers"]["two"]]

    pairs = [(teacher_ids[0], 95), (teacher_ids[0], 82), (teacher_ids[1], 90)]
    monkeypatch.setattr(matching_svc, "_gemini_rank", _rank_factory(pairs))

    matches = run(
        matching_svc.get_matches_for_user(str(learner.id), limit=5, force=True)
    )
    result_ids = [m["user_id"] for m in matches]
    assert len(matches) == 2
    assert len(set(result_ids)) == 2
    assert result_ids[0] == teacher_ids[0]
    assert _scores(matches) == [95, 90]


# ──────────────────────────────────────────────────────────────────────
# TEST 6 — no eligible candidates → empty list (Gemini never called)
# ──────────────────────────────────────────────────────────────────────
def test_no_candidates_returns_empty_list(pool, monkeypatch):
    learner = pool["learners"]["none"]

    async def _rank_must_not_run(*args, **kwargs):
        raise AssertionError("Gemini must not run when there are no candidates")

    monkeypatch.setattr(matching_svc, "_gemini_rank", _rank_must_not_run)

    matches = run(
        matching_svc.get_matches_for_user(str(learner.id), limit=5, force=True)
    )
    assert matches == []


# ──────────────────────────────────────────────────────────────────────
# TEST 7 — cached results are normalized (deduped + sorted) on read
# ──────────────────────────────────────────────────────────────────────
def test_cached_results_are_deduped_and_sorted_on_read(pool):
    learner = pool["learners"]["eight"]
    teacher_ids = [str(t.id) for t in pool["teachers"]["eight"]]

    def entry(uid, score):
        return {
            "user_id": uid,
            "name": "Cached",
            "location": None,
            "experience_level": "Beginner",
            "profile_photo": None,
            "score": score,
            "reason": "cached",
        }

    # Simulate a legacy cache written unsorted with a duplicate entry.
    learner.cached_matches = [
        entry(teacher_ids[1], 70),
        entry(teacher_ids[0], 95),
        entry(teacher_ids[1], 85),
    ]
    learner.cached_matches_signature = matching_svc._matches_signature(learner)
    learner.cached_matches_updated_at = datetime.utcnow()
    run(learner.save())

    matches = run(
        matching_svc.get_matches_for_user(str(learner.id), limit=5)
    )
    assert _scores(matches) == [95, 85]
    assert len({m["user_id"] for m in matches}) == 2


# ──────────────────────────────────────────────────────────────────────
# TEST 8 — Gemini ranks fewer than eligible → topped up with local scores
# ──────────────────────────────────────────────────────────────────────
def test_backfill_when_gemini_ranks_only_two(pool, monkeypatch):
    learner = pool["learners"]["five"]
    teacher_ids = sorted(str(t.id) for t in pool["teachers"]["five"])

    # Gemini only ranks 2 of the 5 eligible candidates.
    pairs = [(teacher_ids[0], 95), (teacher_ids[1], 91)]
    monkeypatch.setattr(matching_svc, "_gemini_rank", _rank_factory(pairs))

    matches = run(
        matching_svc.get_matches_for_user(str(learner.id), limit=5, force=True)
    )
    assert len(matches) == 5
    assert set(m["user_id"] for m in matches) == set(teacher_ids)
    assert _scores(matches) == sorted(_scores(matches), reverse=True)
    assert _scores(matches)[:2] == [95, 91]
