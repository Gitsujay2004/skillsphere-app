"""Automated tests: quizzes are ONLY available for skills detected in the
CURRENT user's uploaded resume.

Covered scenarios (see the project spec):

TEST 1 - Quiz skill list comes exclusively from the current resume analysis
TEST 2 - A detected skill is accepted (200) and reaches Gemini
TEST 3 - A skill that is NOT in the resume is rejected (400, no Gemini call)
TEST 4 - A user with no resume analysis is rejected (400)
TEST 5 - Replacing the resume swaps the available quiz skills
TEST 6 - User isolation: each user only sees their own detected skills

Plus: a real resume re-upload clears old skills server-side, and quiz
submission/scoring still works (regression guard).

Run from the backend directory:

    venv\\Scripts\\python.exe -m pytest -v
"""
import json
from datetime import datetime

import httpx
import pytest

from app.main import app
from app.core.security import get_current_user
from app.models.user import User
from app.models.quiz_cache import QuizCache
from app.models.quiz_result import QuizResult
from app.routes import quiz as quiz_routes
from app.routes.quiz import get_detected_quiz_skills

from .conftest import run

DETECTED = ["Java", "SQL", "MongoDB"]
NOT_DETECTED = ["Python", "React", "Docker", "Angular", "JavaScript", "Spring Boot"]


# ──────────────────────────────────────────────────────────────────────
# Gemini fake — never hits the network; records every prompt it receives
# ──────────────────────────────────────────────────────────────────────
class _FakeResponse:
    def __init__(self, text):
        self.text = text


class _FakeGeminiModel:
    def __init__(self):
        self.prompts = []

    def generate_content(self, prompt):
        self.prompts.append(prompt)
        questions = [
            {
                "question": f"Question {i + 1}?",
                "options": ["Option A", "Option B", "Option C", "Option D"],
                "correct_index": i % 4,
                "explanation": "Because.",
            }
            for i in range(8)
        ]
        payload = json.dumps({"questions": questions})
        return _FakeResponse(f"```json\n{payload}\n```")


@pytest.fixture
def fake_gemini(monkeypatch):
    model = _FakeGeminiModel()
    monkeypatch.setattr(quiz_routes, "get_gemini_client", lambda: model)
    return model


# ────────────────
# Helpers
# ────────────────
async def _create_user(tag, skills=None):
    user = User(
        first_name="Quiz",
        last_name=tag,
        email=f"quiz_{tag}@skillsphere.test".lower(),
        phone_number="+910000000000",
    )
    if skills is not None:
        user.resume_url = "/api/uploads/resumes/test_resume.pdf"
        user.resume_analysis = {"resume_skills": skills, "summary": "test analysis"}
        user.resume_analysis_updated_at = datetime.utcnow()
    await user.insert()
    return user


async def _set_skills(user, skills):
    """Simulate a resume replacement: new analysis overwrites the old one."""
    user.resume_analysis = {"resume_skills": skills, "summary": "replaced analysis"}
    user.resume_analysis_updated_at = datetime.utcnow()
    user.updated_at = datetime.utcnow()
    await user.save()
    return await User.get(user.id)


async def _purge(*users):
    for user in users:
        uid = str(user.id)
        await QuizCache.find(QuizCache.user_id == uid).delete()
        await QuizResult.find(QuizResult.user_id == uid).delete()
        await user.delete()


def _login(user):
    app.dependency_overrides[get_current_user] = lambda: user


def _logout():
    app.dependency_overrides.pop(get_current_user, None)


async def _post_quiz(skill, regenerate=False):
    url = "/api/resume/quiz" + ("?regenerate=true" if regenerate else "")
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.post(url, json={"skill": skill})


async def _analyze():
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.post("/api/resume/analyze")


async def _cached_quiz_count(user):
    return await QuizCache.find(QuizCache.user_id == str(user.id)).count()


async def _upload_resume(user, filename="replacement_resume.pdf", content=b"%PDF-1.4\nfake resume body"):
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.post(
            "/api/resume/upload",
            files={"resume": (filename, content, "application/pdf")},
        )


async def _submit_quiz(skill, questions, answers):
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.post(
            "/api/resume/quiz/submit",
            json={"skill": skill, "questions": questions, "answers": answers},
        )


async def _remove_uploaded_file(user):
    if user.resume_url:
        from app.routes.resume import _delete_file

        _delete_file(user.resume_url)


# ──────────────────────────────────────────────────────────────────────
# TEST 1 — quiz skill list contains EXACTLY the detected skills
# ──────────────────────────────────────────────────────────────────────
def test_quiz_skill_list_is_only_detected_skills():
    user = run(_create_user("t1", DETECTED))
    try:
        detected = get_detected_quiz_skills(user)
        assert detected == DETECTED, f"expected {DETECTED}, got {detected}"

        # No hardcoded / default / popular skills leak into the list.
        for skill in NOT_DETECTED:
            assert skill not in detected

        # The analysis the frontend renders from (GET-style cached response)
        # exposes exactly the same skills.
        _login(user)
        resp = run(_analyze())
        assert resp.status_code == 200
        assert resp.json()["analysis"]["resume_skills"] == DETECTED
    finally:
        _logout()
        run(_purge(user))


# ──────────────────────────────────────────────────────────────────────
# TEST 2 — valid detected skill is accepted
# ──────────────────────────────────────────────────────────────────────
def test_detected_skill_is_accepted(fake_gemini):
    user = run(_create_user("t2", DETECTED))
    try:
        _login(user)

        resp = run(_post_quiz("Java"))
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert len(data["questions"]) == 8
        assert all(len(q["options"]) == 4 for q in data["questions"])

        # Gemini was called exactly once, for the requested skill.
        assert len(fake_gemini.prompts) == 1
        assert "Java" in fake_gemini.prompts[0]

        # Case-insensitive match still resolves to the canonical skill.
        resp_lower = run(_post_quiz("java"))
        assert resp_lower.status_code == 200, resp_lower.text

        # Cached under the canonical detected skill — no extra Gemini call.
        assert len(fake_gemini.prompts) == 1
        assert resp_lower.json().get("cached") is True
        assert run(_cached_quiz_count(user)) == 1
    finally:
        _logout()
        run(_purge(user))


# ──────────────────────────────────────────────────────────────────────
# TEST 3 — skill NOT in the resume is rejected (400, quiz never generated)
# ──────────────────────────────────────────────────────────────────────
def test_non_detected_skill_is_rejected(fake_gemini):
    user = run(_create_user("t3", DETECTED))
    try:
        _login(user)

        resp = run(_post_quiz("Python"))
        assert resp.status_code == 400, resp.text
        assert "not a skill detected in your resume" in resp.json()["detail"]

        # Quiz was NOT generated and NOT cached.
        assert fake_gemini.prompts == []
        assert run(_cached_quiz_count(user)) == 0
    finally:
        _logout()
        run(_purge(user))


# ──────────────────────────────────────────────────────────────────────
# TEST 4 — no resume analysis → 400
# ──────────────────────────────────────────────────────────────────────
def test_user_without_resume_analysis_is_rejected(fake_gemini):
    user = run(_create_user("t4", skills=None))
    try:
        _login(user)

        resp = run(_post_quiz("Java"))
        assert resp.status_code == 400, resp.text
        assert "No skills detected from your resume" in resp.json()["detail"]

        assert fake_gemini.prompts == []
        assert run(_cached_quiz_count(user)) == 0
    finally:
        _logout()
        run(_purge(user))


# ──────────────────────────────────────────────────────────────────────
# TEST 5 — replaced resume swaps the available quiz skills
# ──────────────────────────────────────────────────────────────────────
def test_replaced_resume_swaps_quiz_skills(fake_gemini):
    user = run(_create_user("t5", DETECTED))
    try:
        _login(user)

        # Old resume: old skills work.
        assert run(_post_quiz("Java")).status_code == 200

        # User replaces the resume → new analysis, new skills.
        user = run(_set_skills(user, ["Python", "FastAPI", "React"]))
        _login(user)

        assert get_detected_quiz_skills(user) == ["Python", "FastAPI", "React"]

        # Old skills are gone, even though a cached quiz for "Java" exists.
        assert run(_post_quiz("Java")).status_code == 400
        assert run(_post_quiz("MongoDB")).status_code == 400

        # New skills are available.
        resp = run(_post_quiz("Python"))
        assert resp.status_code == 200, resp.text
        assert "Python" in fake_gemini.prompts[-1]
    finally:
        _logout()
        run(_purge(user))


# ──────────────────────────────────────────────────────────────────────
# TEST 6 — user isolation
# ──────────────────────────────────────────────────────────────────────
def test_users_only_quiz_their_own_detected_skills(fake_gemini):
    user_a = run(_create_user("usera", ["Java", "SQL"]))
    user_b = run(_create_user("userb", ["Python", "React"]))
    try:
        assert get_detected_quiz_skills(user_a) == ["Java", "SQL"]
        assert get_detected_quiz_skills(user_b) == ["Python", "React"]

        # User A: Java allowed, Python (B's skill) rejected.
        _login(user_a)
        assert run(_post_quiz("Java")).status_code == 200
        assert run(_post_quiz("Python")).status_code == 400
        assert run(_post_quiz("React")).status_code == 400

        # User B: Python allowed, Java (A's skill) rejected.
        _login(user_b)
        assert run(_post_quiz("Python")).status_code == 200
        assert run(_post_quiz("Java")).status_code == 400
        assert run(_post_quiz("SQL")).status_code == 400

        # Each user's quiz cache only holds their own skills.
        assert run(_cached_quiz_count(user_a)) == 1
        assert run(_cached_quiz_count(user_b)) == 1
        cached_a = run(QuizCache.find_one(QuizCache.user_id == str(user_a.id)))
        cached_b = run(QuizCache.find_one(QuizCache.user_id == str(user_b.id)))
        assert cached_a.skill == "Java"
        assert cached_b.skill == "Python"
    finally:
        _logout()
        run(_purge(user_a, user_b))


# ──────────────────────────────────────────────────────────────────────
# TEST 5b — actually re-uploading a resume wipes the old skills server-side
# ──────────────────────────────────────────────────────────────────────
def test_uploading_new_resume_clears_old_quiz_skills(fake_gemini):
    user = run(_create_user("t5b", DETECTED))
    try:
        _login(user)
        assert run(_post_quiz("Java")).status_code == 200

        # Replace the resume: the upload endpoint clears the stored analysis,
        # so nothing from the old resume remains quizzable.
        resp = run(_upload_resume(user))
        assert resp.status_code == 201, resp.text

        user = run(User.get(user.id))
        _login(user)
        assert user.resume_analysis is None
        assert get_detected_quiz_skills(user) == []

        assert run(_post_quiz("Java")).status_code == 400
        assert run(_post_quiz("MongoDB")).status_code == 400
    finally:
        _logout()
        run(_remove_uploaded_file(user))
        run(_purge(user))


# ──────────────────────────────────────────────────────────────────────
# Regression — quiz submission/scoring still works after the validation change
# ──────────────────────────────────────────────────────────────────────
def test_quiz_submission_still_works(fake_gemini):
    user = run(_create_user("t7", DETECTED))
    try:
        _login(user)

        resp = run(_post_quiz("Java"))
        assert resp.status_code == 200, resp.text
        questions = resp.json()["questions"]
        answers = [q["correct_index"] for q in questions]

        submit = run(_submit_quiz("Java", questions, answers))
        assert submit.status_code == 200, submit.text
        data = submit.json()
        assert data["skill"] == "Java"
        assert data["score"] == len(questions)
        assert data["total"] == len(questions)

        results = run(QuizResult.find(QuizResult.user_id == str(user.id)).to_list())
        assert len(results) == 1
    finally:
        _logout()
        run(_purge(user))
