"""Regression test: two users with different learning skills must receive
different, personalized match results — never the same shared set.

Run from backend/:
    venv\\Scripts\\python.exe tests\\test_matching_personalization.py

This creates temporary users in the configured database and removes them on
completion (best-effort cleanup).
"""
import asyncio
import logging
import os
import sys

logging.basicConfig(level=logging.WARNING)

# `app` lives in backend/app — one level up from this file (backend/tests/),
# so direct execution from the backend directory works too.
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.database import init_db
from app.models.user import User, TeachingSkill
from app.services import matching as matching_svc


async def main():
    await init_db()

    created = []

    # ── Candidate teachers (email_verified + profile_complete) ─────────────
    def teacher(first, last, email, teaches):
        return User(
            first_name=first,
            last_name=last,
            email=email,
            email_verified=True,
            profile_complete=True,
            skills_teaching=[
                TeachingSkill(skill_name=s, rating_avg=4.5, sessions_taught=10,
                              video_quality_score=8.0)
                for s in teaches
            ],
        )

    t1 = teacher("Alice", "Teacher", "alice.test@example.com", ["Python"])
    t2 = teacher("Bob", "Teacher", "bob.test@example.com", ["Guitar"])
    t3 = teacher("Carol", "Teacher", "carol.test@example.com", ["Cooking"])

    # ── Two learners with DIFFERENT learning skills ─────────────────────────
    learner_a = User(
        first_name="Learner", last_name="A", email="learner.a.test@example.com",
        email_verified=True, profile_complete=True,
        skills_learning=["python", "cooking"],
    )
    learner_b = User(
        first_name="Learner", last_name="B", email="learner.b.test@example.com",
        email_verified=True, profile_complete=True,
        skills_learning=["guitar"],
    )

    for u in [t1, t2, t3, learner_a, learner_b]:
        await u.insert()
        created.append(u.id)

    # Disable Gemini so the deterministic local weighted fallback runs.
    async def _no_gemini(*args, **kwargs):
        return []

    matching_svc._gemini_rank = _no_gemini

    matches_a = await matching_svc.get_matches_for_user(str(learner_a.id), limit=20, force=True)
    matches_b = await matching_svc.get_matches_for_user(str(learner_b.id), limit=20, force=True)

    ids_a = sorted(m["user_id"] for m in matches_a)
    ids_b = sorted(m["user_id"] for m in matches_b)

    taught_a = [t.id for t in (t1, t3)]  # Python + Cooking teachers
    taught_b = [t2.id]                  # Guitar teacher

    print("=" * 70)
    print("Learner A (learns: python, cooking) matches:", [m["name"] for m in matches_a])
    print("Learner B (learns: guitar)        matches:", [m["name"] for m in matches_b])
    print("[LEARNER_A] received:", ids_a)
    print("[LEARNER_B] received:", ids_b)
    print("=" * 70)

    failures = []

    # 1) Results must be personalized (different sets) — NOT an identical shared list.
    if ids_a == ids_b:
        failures.append("FAIL: both users received the SAME match set")

    # 2) Learner A must only see teachers of what A wants to learn (Python/Cooking),
    #    and must see at least one of them.
    if not ids_a:
        failures.append("FAIL: learner A got no matches (expected Python/Cooking teachers)")
    for uid in ids_a:
        if uid not in [str(x) for x in taught_a]:
            failures.append(f"FAIL: learner A received teacher {uid} who does not teach A's skills")

    # 3) Learner B must only see the Guitar teacher.
    if ids_b != [str(t2.id)]:
        failures.append(
            f"FAIL: learner B expected only the Guitar teacher, got {ids_b}"
        )

    # 4) No user may be recommended to themselves.
    for uid_a, uid_b in zip([learner_a.id], [learner_b.id]):
        if uid_a in [m["user_id"] for m in matches_a] or uid_b in [m["user_id"] for m in matches_b]:
            failures.append("FAIL: a user received themselves in their own recommendations")

    # 5) Each learner's cached_matches must be stored separately (per-user cache).
    await learner_a.reload()
    await learner_b.reload()
    if (learner_a.cached_matches or []) == (learner_b.cached_matches or []):
        failures.append("FAIL: per-user cache appears shared (identical cached_matches)")

    # Cleanup (best effort).
    for uid in created:
        try:
            u = await User.get(uid)
            if u:
                await u.delete()
        except Exception:
            pass

    if failures:
        print("RESULT: FAILED")
        for f in failures:
            print("  -", f)
        return 1

    print("RESULT: PASSED — personalized per-user matches confirmed")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
