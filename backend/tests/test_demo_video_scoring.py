"""Demo-video scoring regression test for the skill-matching system.

Scenarios:
  Test 1 — user HAS a demo video and Gemini analysis SUCCEEDS
           => video_quality_score = Gemini score (e.g. 8.5)
  Test 2 — user HAS a demo video but Gemini analysis FAILS
           => video_quality_score = 5.0 and matching continues
  Test 3 — user has NO demo video
           => video_quality_score = 5.0 and Gemini video analysis is NOT called

Also verifies:
  * users without a demo video are still included in match recommendations
  * POST /api/skills/teach succeeds without a demo video (optional field)
  * GET /api/match still returns successful recommendations
  * match requests (POST /api/match/request) still work

Run from backend/:
    venv\\Scripts\\python.exe tests\\test_demo_video_scoring.py

The test creates temporary users/files in the configured database and removes
them on completion (best-effort cleanup).
"""
import asyncio
import logging
import os
import sys

logging.basicConfig(level=logging.WARNING)

# `app` lives in backend/app — one level up from this file (backend/tests/),
# so direct execution (`python tests\test_demo_video_scoring.py`) works too.
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import httpx

from app.core.database import init_db
from app.core.security import get_current_user
from app.models.user import User, TeachingSkill
from app.services import matching as matching_svc
from app.main import app

VIDEO_DIR = os.path.join(BACKEND_DIR, "uploads", "videos")

GOOD_VIDEO = os.path.join(VIDEO_DIR, "__test_good_video.mp4")
BAD_VIDEO = os.path.join(VIDEO_DIR, "__test_bad_video.mp4")

gemini_calls = []          # every video-analysis request made to "Gemini"
captured_candidates = {}   # candidate payload actually used for ranking


class _FakeResponse:
    def __init__(self, text):
        self.text = text


class _FakeGeminiVideoModel:
    """Stands in for the Gemini vision model.

    Reads the inline video bytes from the prompt so different videos can
    simulate success (returns a score) and failure (raises) in the SAME run.
    """

    def generate_content(self, prompt, generation_config=None, **kwargs):
        video_bytes = b""
        for part in prompt:
            if isinstance(part, dict) and "inline_data" in part:
                video_bytes = part["inline_data"]["data"]
        gemini_calls.append(video_bytes[:16])

        if b"GOODVIDEO" in video_bytes:
            return _FakeResponse('{"score": 8.5, "reason": "clear and well structured"}')
        if b"BADVIDEO" in video_bytes:
            raise RuntimeError("simulated Gemini API failure / timeout")
        raise RuntimeError("unexpected video passed to Gemini")


async def _spy_rank(candidates_data, learner_context):
    """Records the candidate payload (incl. effective video scores) and then
    disables the ranking Gemini call so results are deterministic."""
    captured_candidates["data"] = candidates_data
    return []


async def main():
    await init_db()

    # Best-effort cleanup of leftovers from a previous (crashed) run.
    for u in await User.find({
        "email": {"$in": [
            "demo.match.tester@example.com",
            "demo.good.video@example.com",
            "demo.bad.video@example.com",
            "demo.no.video@example.com",
        ]}
    }).to_list():
        await u.delete()

    os.makedirs(VIDEO_DIR, exist_ok=True)
    with open(GOOD_VIDEO, "wb") as f:
        f.write(b"GOODVIDEO " + b"x" * 64)
    with open(BAD_VIDEO, "wb") as f:
        f.write(b"BADVIDEO " + b"y" * 64)

    good_url = "/api/uploads/videos/__test_good_video.mp4"
    bad_url = "/api/uploads/videos/__test_bad_video.mp4"

    failures = []
    created = []

    # ── Users ──────────────────────────────────────────────────────────────
    learner = User(
        first_name="Match", last_name="Tester", email="demo.match.tester@example.com",
        email_verified=True, profile_complete=True,
        skills_learning=["python"],
    )

    # Test 1: demo video + Gemini succeeds
    teacher_good = User(
        first_name="Good", last_name="Video", email="demo.good.video@example.com",
        email_verified=True, profile_complete=True,
        experience_level="Expert",
        skills_teaching=[TeachingSkill(
            skill_name="python", demo_video_url=good_url,
            rating_avg=4.6, sessions_taught=12,
        )],
    )
    # Test 2: demo video + Gemini fails
    teacher_bad = User(
        first_name="Bad", last_name="Video", email="demo.bad.video@example.com",
        email_verified=True, profile_complete=True,
        experience_level="Expert",
        skills_teaching=[TeachingSkill(
            skill_name="python", demo_video_url=bad_url,
            rating_avg=4.6, sessions_taught=12,
        )],
    )
    # Test 3: NO demo video
    teacher_none = User(
        first_name="No", last_name="Video", email="demo.no.video@example.com",
        email_verified=True, profile_complete=True,
        experience_level="Expert",
        skills_teaching=[TeachingSkill(
            skill_name="python", demo_video_url=None,
            rating_avg=4.6, sessions_taught=12,
        )],
    )

    for u in (learner, teacher_good, teacher_bad, teacher_none):
        await u.insert()
        created.append(u.id)

    # ── Patch Gemini: fake vision model + spy (disabled) ranking ───────────
    real_vision_factory = matching_svc.get_gemini_vision_model
    matching_svc.get_gemini_vision_model = lambda: _FakeGeminiVideoModel()
    matching_svc._gemini_rank = _spy_rank

    # ── Run matching ───────────────────────────────────────────────────────
    try:
        matches = await matching_svc.get_matches_for_user(
            str(learner.id), limit=20, force=True
        )
    except Exception as e:  # the request must never crash
        failures.append(f"FAIL: get_matches_for_user raised: {e}")
        matches = []

    data_by_name = {c["name"]: c for c in captured_candidates.get("data", [])}
    match_ids = {m["user_id"] for m in matches}

    print("=" * 70)

    # ── Test 1: video exists + Gemini succeeds => Gemini score used ────────
    good_data = data_by_name.get("Good Video")
    good_score = good_data["video_quality_score"] if good_data else None
    print(f"[TEST 1] video exists + Gemini OK   -> video_quality_score = {good_score}")
    if good_score != 8.5:
        failures.append(f"FAIL Test 1: expected Gemini score 8.5, got {good_score}")

    # ── Test 2: video exists + Gemini fails => 5.0, matching continues ─────
    bad_data = data_by_name.get("Bad Video")
    bad_score = bad_data["video_quality_score"] if bad_data else None
    print(f"[TEST 2] video exists + Gemini FAIL -> video_quality_score = {bad_score}")
    if bad_score != 5.0:
        failures.append(f"FAIL Test 2: expected fallback 5.0, got {bad_score}")
    if str(teacher_bad.id) not in match_ids:
        failures.append("FAIL Test 2: user excluded from matching after Gemini failure")

    # ── Test 3: no video => 5.0 and Gemini video analysis NOT called ───────
    none_data = data_by_name.get("No Video")
    none_score = none_data["video_quality_score"] if none_data else None
    print(f"[TEST 3] no demo video             -> video_quality_score = {none_score}")
    if none_score != 5.0:
        failures.append(f"FAIL Test 3: expected default 5.0, got {none_score}")

    # Exactly 2 Gemini video calls: GOOD + BAD videos only (never the no-video user)
    if len(gemini_calls) != 2:
        failures.append(
            f"FAIL Test 3: expected exactly 2 Gemini video calls (good+bad), "
            f"got {len(gemini_calls)}"
        )

    # ── Users without a video must still appear in recommendations ─────────
    print(f"[MATCHES] returned: {[m['name'] for m in matches]}")
    for teacher in (teacher_good, teacher_bad, teacher_none):
        if str(teacher.id) not in match_ids:
            failures.append(
                f"FAIL: {teacher.name} (video_score="
                f"{'none' if teacher is teacher_none else 'present'}) "
                f"missing from recommendations"
            )

    # ── Persistence behaviour ──────────────────────────────────────────────
    teacher_good = await User.get(teacher_good.id)
    teacher_bad = await User.get(teacher_bad.id)
    teacher_none = await User.get(teacher_none.id)
    if teacher_good.skills_teaching[0].video_quality_score != 8.5:
        failures.append("FAIL: successful Gemini score was not persisted")
    if teacher_bad.skills_teaching[0].video_quality_score is not None:
        failures.append("FAIL: failed analysis should not persist a score (retry allowed)")

    # ── Local weighted fallback path (Gemini ranking unavailable) ──────────
    # _local_score must never zero a user for a missing video.
    zero_check = matching_svc._local_score({
        "rating": 4.6, "experience_level": "Expert",
        "video_quality_score": None, "has_certificate": False,
    })
    expected_floor = 0.4 * (4.6 / 5.0) + 0.3 * (3 / 3.0) + 0.3 * 0.5
    if abs(zero_check - expected_floor) > 1e-9:
        failures.append(f"FAIL: local score with no video changed unexpectedly: {zero_check}")

    # ── HTTP endpoints (same event loop via ASGI transport) ────────────────
    app.dependency_overrides[get_current_user] = lambda: learner
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Profile/teaching-skill creation WITHOUT a demo video must succeed.
            r = await client.post("/api/skills/teach", data={"skill_name": "Guitar"})
            body = r.json() if "application/json" in r.headers.get("content-type", "") else {}
            print(f"[HTTP] POST /api/skills/teach (no video)  -> {r.status_code} {body}")
            if r.status_code != 201:
                failures.append(f"FAIL: teach without demo video returned {r.status_code}: {r.text}")
            elif body.get("demo_video_url") is not None:
                failures.append("FAIL: demo_video_url should be null when no video uploaded")

            # ...and WITH a demo video must still work.
            r = await client.post(
                "/api/skills/teach",
                data={"skill_name": "Cooking"},
                files={"demo_video": ("clip.mp4", b"GOODVIDEO" + b"z" * 32, "video/mp4")},
            )
            print(f"[HTTP] POST /api/skills/teach (with video) -> {r.status_code}")
            if r.status_code != 201:
                failures.append(f"FAIL: teach with demo video returned {r.status_code}: {r.text}")

            # GET /api/match — recommendations still returned.
            r = await client.get("/api/match?limit=20&force=true")
            payload = r.json() if r.status_code == 200 else {}
            print(f"[HTTP] GET  /api/match                  -> {r.status_code}, count={payload.get('count')}")
            if r.status_code != 200 or not payload.get("matches"):
                failures.append(f"FAIL: GET /api/match returned {r.status_code}: {r.text[:200]}")

            # Match request flow must be unaffected.
            r = await client.post("/api/match/request", json={
                "to_user_id": str(teacher_good.id), "skill": "python",
            })
            print(f"[HTTP] POST /api/match/request          -> {r.status_code}")
            if r.status_code != 201:
                failures.append(f"FAIL: match request returned {r.status_code}: {r.text[:200]}")
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    # ── Restore + cleanup ──────────────────────────────────────────────────
    matching_svc.get_gemini_vision_model = real_vision_factory

    for uid in created:
        try:
            u = await User.get(uid)
            if u:
                for s in u.skills_teaching:
                    if s.demo_video_url and s.demo_video_url.startswith("/api/uploads/"):
                        leftover = os.path.join(
                            BACKEND_DIR, "uploads", s.demo_video_url.lstrip("/api/uploads/")
                        )
                        if os.path.exists(leftover):
                            os.remove(leftover)
                await u.delete()
        except Exception:
            pass
    from app.models.match_request import MatchRequest
    try:
        await MatchRequest.find({"skill": {"$in": ["python", "guitar", "cooking"]}}).delete()
    except Exception:
        pass
    for path in (GOOD_VIDEO, BAD_VIDEO):
        if os.path.exists(path):
            os.remove(path)

    print("=" * 70)
    if failures:
        print("RESULT: FAILED")
        for f in failures:
            print("  -", f)
        return 1
    print("RESULT: PASSED — all demo-video scoring scenarios verified")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
