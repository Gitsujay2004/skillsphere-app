"""Tests for GEMINI_MODEL-driven model selection in app/core/gemini.py.

Verified behaviour (see the project spec):

TEST 1 - GEMINI_MODEL is read from settings (.env -> Settings field)
TEST 2 - A configured model is preferred as the first candidate
TEST 3 - Duplicate candidates are avoided (GEMINI_MODEL matching a fallback)
TEST 4 - Empty GEMINI_MODEL keeps the existing fallback candidates
TEST 5 - Model resolution prefers the configured model when available
TEST 6 - Existing discovery logic still falls back when the configured
         model is not in the API model list (or enumeration fails)
TEST 7 - _active_model_name caching behaviour is preserved
TEST 8 - All Gemini consumers go through app/core/gemini.py (no direct
         model names or GenerativeModel instantiation elsewhere)

Run from the backend directory:

    venv\\Scripts\\python.exe -m pytest -v
"""
from app.core import gemini as gemini_mod
from app.core.config import BACKEND_DIR, Settings, settings

FALLBACKS = ["gemini-3.5-flash", "gemini-flash-latest"]

CONSUMER_SOURCES = [
    "app/routes/quiz.py",
    "app/routes/resume.py",
    "app/services/progress.py",
    "app/services/session_notes.py",
    "app/services/matching.py",
]


def _read_env_file():
    env_path = BACKEND_DIR / ".env"
    assert env_path.exists(), "backend/.env not found"
    values = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def _fake_model(short_name):
    class _Model:
        name = f"models/{short_name}"
        supported_generation_methods = ["generateContent"]

    return _Model()


# ──────────────────────────────────────────────────────────────────────
# TEST 1 — GEMINI_MODEL is read from settings
# ──────────────────────────────────────────────────────────────────────
def test_gemini_model_field_defaults_to_empty():
    fresh = Settings(_env_file=None)
    assert fresh.gemini_model == ""


def test_gemini_model_is_loaded_from_env_file():
    env_values = _read_env_file()
    assert "GEMINI_MODEL" in env_values, "GEMINI_MODEL missing from backend/.env"
    assert env_values["GEMINI_MODEL"] == "gemini-3.5-flash-lite"
    # The live settings instance must expose the value from .env.
    assert settings.gemini_model == env_values["GEMINI_MODEL"]


# ──────────────────────────────────────────────────────────────────────
# TEST 2 — configured model is the first candidate
# ──────────────────────────────────────────────────────────────────────
def test_configured_model_is_first_candidate(monkeypatch):
    monkeypatch.setattr(settings, "gemini_model", "gemini-2.5-flash-lite")
    assert gemini_mod._model_candidates() == [
        "gemini-2.5-flash-lite",
        *FALLBACKS,
    ]


# ──────────────────────────────────────────────────────────────────────
# TEST 3 — duplicate candidates are avoided
# ──────────────────────────────────────────────────────────────────────
def test_duplicate_configured_model_is_not_repeated(monkeypatch):
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.5-flash")
    assert gemini_mod._model_candidates() == FALLBACKS

    monkeypatch.setattr(settings, "gemini_model", "gemini-flash-latest")
    assert gemini_mod._model_candidates() == [
        "gemini-flash-latest",
        "gemini-3.5-flash",
    ]


# ──────────────────────────────────────────────────────────────────────
# TEST 4 — empty GEMINI_MODEL keeps the existing fallback behaviour
# ──────────────────────────────────────────────────────────────────────
def test_empty_gemini_model_keeps_fallbacks(monkeypatch):
    monkeypatch.setattr(settings, "gemini_model", "")
    assert gemini_mod._model_candidates() == FALLBACKS

    monkeypatch.setattr(settings, "gemini_model", "   ")
    assert gemini_mod._model_candidates() == FALLBACKS


# ──────────────────────────────────────────────────────────────────────
# TEST 5 — resolution prefers the configured model
# ──────────────────────────────────────────────────────────────────────
def test_resolution_prefers_configured_model(monkeypatch):
    monkeypatch.setattr(settings, "gemini_model", "gemini-2.5-flash-lite")
    monkeypatch.setattr(gemini_mod, "_active_model_name", None)
    monkeypatch.setattr(
        gemini_mod.genai,
        "list_models",
        lambda: [
            _fake_model("gemini-3.5-flash"),
            _fake_model("gemini-flash-latest"),
            _fake_model("gemini-2.5-flash-lite"),
        ],
    )
    assert gemini_mod._resolve_model_name() == "gemini-2.5-flash-lite"


# ──────────────────────────────────────────────────────────────────────
# TEST 6 — existing discovery/fallback logic is unchanged
# ──────────────────────────────────────────────────────────────────────
def test_resolution_falls_back_when_configured_model_not_listed(monkeypatch):
    monkeypatch.setattr(settings, "gemini_model", "gemini-2.5-flash-lite")
    monkeypatch.setattr(gemini_mod, "_active_model_name", None)
    monkeypatch.setattr(
        gemini_mod.genai,
        "list_models",
        lambda: [_fake_model("gemini-3.5-flash"), _fake_model("gemini-flash-latest")],
    )
    # Discovery logic unchanged: first AVAILABLE candidate wins.
    assert gemini_mod._resolve_model_name() == "gemini-3.5-flash"


def test_resolution_when_enumeration_fails(monkeypatch):
    def _boom():
        raise RuntimeError("network down")

    monkeypatch.setattr(settings, "gemini_model", "gemini-2.5-flash-lite")
    monkeypatch.setattr(gemini_mod, "_active_model_name", None)
    monkeypatch.setattr(gemini_mod.genai, "list_models", _boom)
    # First candidate (the configured model) is used without crashing.
    assert gemini_mod._resolve_model_name() == "gemini-2.5-flash-lite"

    monkeypatch.setattr(settings, "gemini_model", "")
    monkeypatch.setattr(gemini_mod, "_active_model_name", None)
    assert gemini_mod._resolve_model_name() == "gemini-3.5-flash"


# ──────────────────────────────────────────────────────────────────────
# TEST 7 — _active_model_name caching is preserved
# ──────────────────────────────────────────────────────────────────────
def test_resolved_model_name_is_cached(monkeypatch):
    calls = {"count": 0}

    def _list_models():
        calls["count"] += 1
        return [_fake_model("gemini-2.5-flash-lite")]

    monkeypatch.setattr(settings, "gemini_model", "gemini-2.5-flash-lite")
    monkeypatch.setattr(gemini_mod, "_active_model_name", None)
    monkeypatch.setattr(gemini_mod.genai, "list_models", _list_models)

    assert gemini_mod._resolve_model_name() == "gemini-2.5-flash-lite"
    assert gemini_mod._resolve_model_name() == "gemini-2.5-flash-lite"
    assert calls["count"] == 1, "list_models must only be called once per process"


# ──────────────────────────────────────────────────────────────────────
# TEST 8 — all consumers use the centralized resolution in app/core/gemini.py
# ──────────────────────────────────────────────────────────────────────
def test_consumers_use_centralized_model_resolution():
    for rel_path in CONSUMER_SOURCES:
        source = (BACKEND_DIR / rel_path).read_text(encoding="utf-8")
        assert "from app.core.gemini import" in source, (
            f"{rel_path} must import its Gemini client from app.core.gemini"
        )
        assert "GenerativeModel" not in source, (
            f"{rel_path} must not instantiate models directly"
        )
        assert "genai.configure" not in source
        assert "google.generativeai" not in source
        assert "gemini-" not in source, (
            f"{rel_path} must not hardcode a Gemini model name"
        )

    # Only app/core/gemini.py may talk to the SDK directly.
    core_source = (BACKEND_DIR / "app/core/gemini.py").read_text(encoding="utf-8")
    assert "_model_candidates()" in core_source
    assert "settings.gemini_model" in core_source
