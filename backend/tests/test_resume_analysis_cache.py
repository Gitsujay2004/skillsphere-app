import asyncio
import json

import httpx
import pytest

from app.main import app
from app.core.security import get_current_user
from app.models.quiz_cache import QuizCache
from app.models.quiz_result import QuizResult
from app.models.resume_analysis import ResumeAnalysis
from app.models.user import User
from app.routes import resume as resume_routes
from app.services import resume_analysis as resume_service
from .conftest import run

RESUME_A = b"RESUME_A"
RESUME_B = b"RESUME_B"
RESUME_EMPTY = b"RESUME_EMPTY"

TEXT_BY_CONTENT = {
    RESUME_A: "Experienced Python developer.\nBuilt services with Django.\nStored data in MySQL.",
    RESUME_B: "Frontend engineer skilled in HTML, CSS, JavaScript and React.",
    RESUME_EMPTY: "Responsible for gardening and community volunteering.",
}

SKILLS_A = ["Python", "Django", "MySQL"]
SKILLS_B = ["HTML", "CSS", "JavaScript", "React"]


class _FakeResponse:
    def __init__(self, text):
        self.text = text


class _FakeGemini:
    def __init__(self):
        self.prompts = []

    def __call__(self, prompt, *, generation_config=None):
        self.prompts.append(prompt)
        if "You extract skills" in prompt:
            payload = {
                "skills": [
                    {
                        "name": "Python",
                        "category": "Programming Languages",
                        "evidence": "Python",
                    },
                    {
                        "name": "React",
                        "category": "Frontend Technologies",
                        "evidence": "React",
                    },
                ]
            }
        else:
            payload = {
                "summary": "Feedback based only on the uploaded resume.",
                "skill_gaps": ["Python", "React"],
                "recommended_skills_to_learn": [
                    {"skill": "Docker", "reason": "Useful for deployment."}
                ],
                "resume_feedback": {
                    "strengths": ["Clear structure."],
                    "weaknesses": [],
                    "formatting_suggestions": [],
                    "missing_sections": [],
                    "improvement_tips": [],
                },
            }
        return _FakeResponse(json.dumps(payload))


def _fake_extract(filepath):
    with open(filepath, "rb") as handle:
        content = handle.read()
    return TEXT_BY_CONTENT.get(content, ""), None


@pytest.fixture
def fake_ai(monkeypatch):
    model = _FakeGemini()
    monkeypatch.setattr(resume_service, "generate_with_fallback", model)
    monkeypatch.setattr(resume_routes, "_extract_resume_text", _fake_extract)
    return model


async def _create_user(tag):
    user = User(
        first_name="Resume",
        last_name=tag,
        email=f"resume_analysis_{tag}@skillsphere.test",
        phone_number="+910000000000",
    )
    await user.insert()
    return user


async def _purge(user):
    current = await User.get(user.id) or user
    if current.resume_url:
        resume_routes._delete_file(current.resume_url)
    await ResumeAnalysis.find(ResumeAnalysis.user_id == str(current.id)).delete()
    await QuizCache.find(QuizCache.user_id == str(current.id)).delete()
    await QuizResult.find(QuizResult.user_id == str(current.id)).delete()
    await current.delete()


def _login(user):
    app.dependency_overrides[get_current_user] = lambda: user


def _logout():
    app.dependency_overrides.pop(get_current_user, None)


async def _client():
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _upload(content):
    client = await _client()
    async with client:
        return await client.post(
            "/api/resume/upload",
            files={"resume": ("resume.pdf", content, "application/pdf")},
        )


async def _analyze(force=False):
    client = await _client()
    async with client:
        url = "/api/resume/analyze" + ("?force=true" if force else "")
        return await client.post(url)


def _skills(response):
    assert response.status_code == 200, response.text
    return response.json()["analysis"]["resume_skills"]


async def _fresh(user):
    return await User.get(user.id)


def test_a_same_resume_produces_only_its_own_skills(fake_ai):
    user = run(_create_user("a"))
    try:
        _login(user)
        assert run(_upload(RESUME_A)).status_code == 201
        first = run(_analyze())
        assert _skills(first) == SKILLS_A
        calls_after_first = len(fake_ai.prompts)

        second = run(_analyze())
        assert _skills(second) == SKILLS_A
        assert len(fake_ai.prompts) == calls_after_first
    finally:
        _logout()
        run(_purge(user))


def test_b_and_c_new_resume_replaces_skills_and_old_resume_restores_them(fake_ai):
    user = run(_create_user("bc"))
    try:
        _login(user)
        assert run(_upload(RESUME_A)).status_code == 201
        assert _skills(run(_analyze())) == SKILLS_A

        assert run(_upload(RESUME_B)).status_code == 201
        new_analysis = run(_analyze())
        assert _skills(new_analysis) == SKILLS_B
        for skill in SKILLS_A:
            assert skill not in _skills(new_analysis)

        assert run(_upload(RESUME_A)).status_code == 201
        restored = run(_analyze())
        assert _skills(restored) == SKILLS_A
        for skill in SKILLS_B:
            assert skill not in _skills(restored)
    finally:
        _logout()
        run(_purge(user))


def test_d_analysis_is_scoped_to_the_authenticated_user(fake_ai):
    user_a = run(_create_user("user_a"))
    user_b = run(_create_user("user_b"))
    try:
        _login(user_a)
        assert run(_upload(RESUME_A)).status_code == 201
        assert _skills(run(_analyze())) == SKILLS_A

        _login(user_b)
        assert run(_upload(RESUME_B)).status_code == 201
        assert _skills(run(_analyze())) == SKILLS_B

        _login(user_a)
        assert _skills(run(_analyze())) == SKILLS_A
    finally:
        _logout()
        run(_purge(user_a))
        run(_purge(user_b))


def test_e_resume_without_known_skills_does_not_invent_technical_skills(fake_ai):
    user = run(_create_user("empty"))
    try:
        _login(user)
        assert run(_upload(RESUME_EMPTY)).status_code == 201
        response = run(_analyze())
        analysis = response.json()["analysis"]
        assert analysis["resume_skills"] == []
        assert analysis["detected_skills"] == []
        assert analysis["skill_categories"] == {}
        assert analysis["evidence_snippets"] == {}
    finally:
        _logout()
        run(_purge(user))


def test_f_slow_analysis_cannot_overwrite_a_newer_upload(fake_ai, monkeypatch):
    user = run(_create_user("race"))
    original_build = resume_service.build_analysis
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_build(resume_text, resume_filename=""):
        started.set()
        await release.wait()
        return await original_build(resume_text, resume_filename)

    async def scenario():
        client = await _client()
        async with client:
            analyze_task = asyncio.create_task(client.post("/api/resume/analyze"))
            await started.wait()
            upload_task = asyncio.create_task(
                client.post(
                    "/api/resume/upload",
                    files={"resume": ("resume.pdf", RESUME_B, "application/pdf")},
                )
            )
            release.set()
            analyze_response, upload_response = await asyncio.gather(analyze_task, upload_task)
            return analyze_response, upload_response

    try:
        _login(user)
        assert run(_upload(RESUME_A)).status_code == 201
        monkeypatch.setattr(resume_service, "build_analysis", slow_build)

        analyze_response, upload_response = run(scenario())
        assert upload_response.status_code == 201
        assert analyze_response.status_code == 200

        current = run(_fresh(user))
        assert current.resume_analysis is None
        assert current.resume_content_hash == resume_service.hash_resume_content(RESUME_B)

        monkeypatch.setattr(resume_service, "build_analysis", original_build)
        assert _skills(run(_analyze())) == SKILLS_B
    finally:
        monkeypatch.setattr(resume_service, "build_analysis", original_build)
        _logout()
        run(_purge(user))
