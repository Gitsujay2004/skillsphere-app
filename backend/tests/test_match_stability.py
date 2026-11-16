"""Stability regression tests for deterministic AI matching.

The match percentage must be stable for unchanged data and must change only
when a scoring input changes (skills, rating/reviews, experience, demo video).

Run from the backend directory:

    venv\\Scripts\\python.exe -m pytest -v tests\\test_match_stability.py
"""
import pytest

from app.models.user import User, TeachingSkill
from app.services import matching as matching_svc

from .conftest import run

SKILL_MAIN = "zzstab_main"
SKILL_EXTRA = "zzstab_extra"


# ──────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────
async def _purge_leftovers():
    await User.get_motor_collection().delete_many({"email": {"$regex": "^stab_"}})


async def _make_user(tag, *, teaching=None, learning=None, experience="Beginner"):
    user = User(
        first_name="Stability",
        last_name=tag,
        email=f"stab_{tag}@skillsphere.test",
        email_verified=True,
        profile_complete=True,
        experience_level=experience,
        skills_teaching=list(teaching or []),
        skills_learning=list(learning or []),
    )
    await user.insert()
    return user


async def _make_teacher(tag, skill, rating=4.0, video=8.0, experience="Intermediate"):
    return await _make_user(
        tag,
        teaching=[TeachingSkill(
            skill_name=skill,
            rating_avg=rating,
            video_quality_score=video,
        )],
        experience=experience,
    )


async def _cleanup(users):
    for u in users:
        try:
            fresh = await User.get(u.id)
            if fresh:
                await fresh.delete()
        except Exception:
            pass


def _scores(matches):
    return [m["score"] for m in matches]


async def _reasons_for_all(candidates_data, learner_context):
    return [
        {"user_id": c["user_id"], "reason": f"explained {c['score']}"}
        for c in candidates_data
    ]


async def _llm_failure(candidates_data, learner_context):
    raise RuntimeError("simulated Gemini outage")


@pytest.fixture()
def db_clean():
    run(_purge_leftovers())
    yield
    run(_purge_leftovers())


# ──────────────────────────────────────────────────────────────────────
# 1) Same inputs -> same score, 10 times (including force recomputes)
# ──────────────────────────────────────────────────────────────────────
def test_same_inputs_give_same_score_ten_times(db_clean, monkeypatch):
    async def scenario():
        learner = await _make_user("same_learner", learning=[SKILL_MAIN])
        teacher = await _make_teacher("same_teacher", SKILL_MAIN)
        try:
            monkeypatch.setattr(matching_svc, "_gemini_rank", _reasons_for_all)

            scores = []
            reasons = []
            for _ in range(10):
                matches = await matching_svc.get_matches_for_user(
                    str(learner.id), limit=5, force=True
                )
                scores.append(_scores(matches))
                reasons.append([m["reason"] for m in matches])

            assert len({tuple(s) for s in scores}) == 1
            assert scores[0] == [76]
            # Templated fallback is stable too when the LLM is unavailable.
            monkeypatch.setattr(matching_svc, "_gemini_rank", _llm_failure)
            fallback_matches = await matching_svc.get_matches_for_user(
                str(learner.id), limit=5, force=True
            )
            assert _scores(fallback_matches) == scores[0]
        finally:
            await _cleanup([learner, teacher])

    run(scenario())


# ──────────────────────────────────────────────────────────────────────
# 2) Score changes only after relevant data changes (rating/reviews)
# ──────────────────────────────────────────────────────────────────────
def test_score_changes_only_after_rating_change(db_clean, monkeypatch):
    async def scenario():
        learner = await _make_user("rate_learner", learning=[SKILL_MAIN])
        teacher = await _make_teacher("rate_teacher", SKILL_MAIN, rating=4.0)
        try:
            monkeypatch.setattr(matching_svc, "_gemini_rank", _llm_failure)

            first = await matching_svc.get_matches_for_user(
                str(learner.id), limit=5, force=True
            )
            assert _scores(first) == [76]

            # No data change: non-force request is served from cache.
            cached = await matching_svc.get_matches_for_user(
                str(learner.id), limit=5, force=False
            )
            assert _scores(cached) == [76]

            # A new review recalculates rating_avg -> score must change even
            # without an explicit force (inputs_hash detects it).
            fresh_teacher = await User.get(teacher.id)
            fresh_teacher.skills_teaching[0].rating_avg = 5.0
            await fresh_teacher.save()

            after = await matching_svc.get_matches_for_user(
                str(learner.id), limit=5, force=False
            )
            assert _scores(after) == [84]
        finally:
            await _cleanup([learner, teacher])

    run(scenario())


# ──────────────────────────────────────────────────────────────────────
# 3) Tie ordering is stable: score desc, rating desc, user_id asc
# ──────────────────────────────────────────────────────────────────────
def test_tie_ordering_is_stable(db_clean, monkeypatch):
    async def scenario():
        learner = await _make_user("tie_learner", learning=[SKILL_MAIN])
        teachers = [
            await _make_teacher(f"tie_teacher_{i}", SKILL_MAIN, rating=4.0)
            for i in range(3)
        ]
        try:
            monkeypatch.setattr(matching_svc, "_gemini_rank", _llm_failure)

            expected_ids = sorted(str(t.id) for t in teachers)
            for _ in range(5):
                matches = await matching_svc.get_matches_for_user(
                    str(learner.id), limit=5, force=True
                )
                assert _scores(matches) == [76, 76, 76]
                assert [m["user_id"] for m in matches] == expected_ids

            # Direct check of the rating tie-break (same score, higher rating
            # first; then user_id ascending).
            ordered = matching_svc._dedupe_and_sort([
                {"user_id": "b", "score": 80, "_rating": 4.0},
                {"user_id": "a", "score": 80, "_rating": 4.0},
                {"user_id": "c", "score": 80, "_rating": 5.0},
            ])
            assert [m["user_id"] for m in ordered] == ["c", "a", "b"]
        finally:
            await _cleanup([learner] + teachers)

    run(scenario())


# ──────────────────────────────────────────────────────────────────────
# 4) force=true recomputes but yields the same score for the same data
# ──────────────────────────────────────────────────────────────────────
def test_force_recomputes_but_same_score(db_clean, monkeypatch):
    async def scenario():
        learner = await _make_user("force_learner", learning=[SKILL_MAIN])
        teacher = await _make_teacher("force_teacher", SKILL_MAIN)
        try:
            monkeypatch.setattr(matching_svc, "_gemini_rank", _reasons_for_all)

            first = await matching_svc.get_matches_for_user(
                str(learner.id), limit=5, force=False
            )
            forced = []
            for _ in range(3):
                forced.append(
                    await matching_svc.get_matches_for_user(
                        str(learner.id), limit=5, force=True
                    )
                )

            assert _scores(first) == [76]
            assert all(_scores(m) == [76] for m in forced)
        finally:
            await _cleanup([learner, teacher])

    run(scenario())


# ──────────────────────────────────────────────────────────────────────
# 5) LLM failure does not change scores
# ──────────────────────────────────────────────────────────────────────
def test_llm_failure_does_not_change_scores(db_clean, monkeypatch):
    async def scenario():
        learner = await _make_user("llm_learner", learning=[SKILL_MAIN])
        teacher = await _make_teacher("llm_teacher", SKILL_MAIN)
        try:
            monkeypatch.setattr(matching_svc, "_gemini_rank", _reasons_for_all)
            with_llm = await matching_svc.get_matches_for_user(
                str(learner.id), limit=5, force=True
            )

            monkeypatch.setattr(matching_svc, "_gemini_rank", _llm_failure)
            without_llm = await matching_svc.get_matches_for_user(
                str(learner.id), limit=5, force=True
            )

            assert _scores(with_llm) == _scores(without_llm) == [76]
            assert all(m["reason"] for m in without_llm)
        finally:
            await _cleanup([learner, teacher])

    run(scenario())


# ──────────────────────────────────────────────────────────────────────
# 6) Cache is invalidated after a skill update (new candidate appears)
# ──────────────────────────────────────────────────────────────────────
def test_cache_recomputed_after_skill_update(db_clean, monkeypatch):
    async def scenario():
        learner = await _make_user("skill_learner", learning=[SKILL_MAIN])
        main_teacher = await _make_teacher("skill_teacher_main", SKILL_MAIN)
        extra_teacher = await _make_teacher("skill_teacher_extra", SKILL_EXTRA)
        try:
            monkeypatch.setattr(matching_svc, "_gemini_rank", _llm_failure)

            before = await matching_svc.get_matches_for_user(
                str(learner.id), limit=5, force=True
            )
            assert {m["user_id"] for m in before} == {str(main_teacher.id)}

            # Add a new learning skill -> candidate set changes.
            fresh_learner = await User.get(learner.id)
            fresh_learner.skills_learning.append(SKILL_EXTRA)
            matching_svc.invalidate_matches_cache(fresh_learner)
            await fresh_learner.save()

            after = await matching_svc.get_matches_for_user(
                str(learner.id), limit=5, force=False
            )
            assert {m["user_id"] for m in after} == {
                str(main_teacher.id),
                str(extra_teacher.id),
            }
        finally:
            await _cleanup([learner, main_teacher, extra_teacher])

    run(scenario())
