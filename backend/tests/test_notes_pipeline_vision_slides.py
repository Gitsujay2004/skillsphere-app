"""Tests for visual-only slide and whiteboard notes pipeline (no audio)."""

import asyncio
from datetime import datetime, timedelta
import io
import json
import logging
import re
from types import SimpleNamespace
import uuid
from typing import Any

from bson import ObjectId
from PIL import Image
import numpy as np
import pytest

import app.core.database as core_database
from app.core.config import settings
from app.models.live_session import LiveSession
from app.models.user import TeachingSkill, User
from app.services import local_notes
from app.services.notes_pdf import render_notes_pdf
from tests.conftest import run


def _create_test_image(color: tuple[int, int, int] = (255, 255, 255), text_pattern: int = 1) -> bytes:
    """Create a simple PNG image buffer for testing."""
    img = Image.new("RGB", (320, 240), color)
    arr = np.array(img)
    # Add simple variation so variance is not 0 (not blank)
    arr[20:100, 20:100] = (text_pattern * 40 % 255, 50, 150)
    out = io.BytesIO()
    Image.fromarray(arr).save(out, format="PNG")
    return out.getvalue()


async def _user(first_name: str) -> User:
    user = User(
        first_name=first_name,
        last_name="VisionTester",
        email=f"vision_{first_name.lower()}_{uuid.uuid4().hex[:8]}@skillsphere.test",
        password_hash="hashed",
        email_verified=True,
        profile_complete=True,
    )
    await user.insert()
    return user


async def _session(teacher: User, learner: User, **kwargs) -> LiveSession:
    now = datetime.utcnow()
    values = dict(
        teacher_id=teacher.id,
        student_id=learner.id,
        skill="Python",
        title="Python Data Structures",
        description="1. Lists and Tuples\n2. Dictionaries\n3. Advanced Generators",
        scheduled_time=now - timedelta(minutes=30),
        class_started_at=now - timedelta(minutes=20),
        duration_minutes=45,
        status="completed",
        room_id=f"room_{uuid.uuid4().hex[:8]}",
    )
    values.update(kwargs)
    session = LiveSession(**values)
    await session.insert()
    return session


async def _cleanup(users: list[User], sessions: list[LiveSession]):
    await LiveSession.get_motor_collection().delete_many({"_id": {"$in": [s.id for s in sessions]}})
    await User.get_motor_collection().delete_many({"_id": {"$in": [u.id for u in users]}})


# ── 1. Frame Deduplication ──────────────────────────────────────────

def test_frame_deduplication_prefers_last_frame_of_stable_runs():
    # 2 frames of Slide A (same color/content)
    img_a1 = _create_test_image((240, 240, 240), text_pattern=1)
    img_a2 = _create_test_image((240, 240, 240), text_pattern=1)
    # 2 frames of Slide B (different color/content)
    img_b1 = _create_test_image((50, 100, 150), text_pattern=5)
    img_b2 = _create_test_image((50, 100, 150), text_pattern=5)

    snapshots = [
        {"bytes": img_a1, "type": "screen", "t_offset_ms": 1000, "label": "Slide A (draft)"},
        {"bytes": img_a2, "type": "screen", "t_offset_ms": 2000, "label": "Slide A (final)"},
        {"bytes": img_b1, "type": "screen", "t_offset_ms": 5000, "label": "Slide B (draft)"},
        {"bytes": img_b2, "type": "screen", "t_offset_ms": 6000, "label": "Slide B (final)"},
    ]

    deduped = local_notes.deduplicate_and_sample_frames(snapshots, max_frames=30)
    assert len(deduped) == 2
    # Prefers the last frame of each stable run
    assert deduped[0]["label"] == "Slide A (final)"
    assert deduped[1]["label"] == "Slide B (final)"


class _FakeDownloadStream:
    def __init__(self, data: bytes):
        self._buffer = io.BytesIO(data)

    async def read(self, size: int = -1) -> bytes:
        return self._buffer.read(size)

    def close(self) -> None:
        self._buffer.close()


class _FakeSnapshotCursor:
    def __init__(self, docs: list[dict]):
        self._docs = docs

    def sort(self, key: str, direction: int = 1):
        self._docs.sort(key=lambda doc: doc.get(key) or datetime.min, reverse=direction < 0)
        return self

    async def to_list(self, length: int) -> list[dict]:
        return self._docs[:length]


class _FakeSnapshotGridFS:
    def __init__(self, files: dict[ObjectId, dict]):
        self.files = files

    def find(self, query: dict):
        clauses = query.get("$or") or [query]
        docs = [
            {
                "_id": file_id,
                "filename": spec["filename"],
                "uploadDate": spec["uploadDate"],
                "metadata": spec["metadata"],
            }
            for file_id, spec in self.files.items()
        ]
        matched = [
            doc for doc in docs
            if any(self._matches(clause, doc) for clause in clauses)
        ]
        return _FakeSnapshotCursor(matched)

    @staticmethod
    def _matches(clause: dict, doc: dict) -> bool:
        for key, expected in clause.items():
            if key == "metadata.session_id":
                actual = (doc.get("metadata") or {}).get("session_id")
                if str(actual) != str(expected):
                    return False
            elif key == "filename" and isinstance(expected, dict) and "$regex" in expected:
                if not re.search(expected["$regex"], str(doc.get("filename") or "")):
                    return False
            elif doc.get(key) != expected:
                return False
        return True

    async def open_download_stream(self, file_id: ObjectId) -> _FakeDownloadStream:
        spec = self.files.get(file_id)
        if spec is None:
            raise KeyError(file_id)
        return _FakeDownloadStream(spec["bytes"])


def test_gridfs_fallback_loads_snapshots_when_session_document_is_stale(monkeypatch):
    async def _case():
        session_id = ObjectId()
        other_session_id = ObjectId()
        snapshot_bytes = _create_test_image((235, 235, 235), text_pattern=7)
        uploaded_at = datetime.utcnow()
        fake_gridfs = _FakeSnapshotGridFS({
            ObjectId(): {
                "bytes": snapshot_bytes,
                "filename": f"snapshot_screen_{session_id}_abc123.jpg",
                "uploadDate": uploaded_at,
                "metadata": {
                    "session_id": str(session_id),
                    "kind": "snapshot",
                    "type": "screen",
                    "t_offset_ms": 45000,
                },
            },
            ObjectId(): {
                "bytes": _create_test_image((120, 120, 120), text_pattern=8),
                "filename": f"snapshot_screen_{other_session_id}_other.jpg",
                "uploadDate": uploaded_at,
                "metadata": {
                    "session_id": str(other_session_id),
                    "kind": "snapshot",
                    "type": "screen",
                    "t_offset_ms": 1000,
                },
            },
        })
        monkeypatch.setattr(core_database, "get_gridfs_bucket", lambda: fake_gridfs)
        ls = SimpleNamespace(
            id=session_id,
            screen_snapshots=[],
            class_started_at=datetime.utcnow() - timedelta(minutes=10),
        )

        images = await local_notes.load_snapshot_images_for_notes(ls)

        assert len(images) == 1
        assert images[0]["bytes"] == snapshot_bytes
        assert images[0]["t_offset_ms"] == 45000
        assert images[0]["type"] == "screen"

    run(_case())


def test_blank_snapshot_frames_are_not_silently_dropped(caplog):
    blank = io.BytesIO()
    Image.new("RGB", (64, 64), (255, 255, 255)).save(blank, format="PNG")
    blank_bytes = blank.getvalue()
    snapshots = [
        {"bytes": blank_bytes, "type": "screen", "t_offset_ms": 1000, "label": "Blank 1"},
        {"bytes": blank_bytes, "type": "screen", "t_offset_ms": 2000, "label": "Blank 2"},
    ]

    with caplog.at_level(logging.WARNING):
        deduped = local_notes.deduplicate_and_sample_frames(snapshots, max_frames=30)

    assert len(deduped) == 2
    assert "all snapshot frames were filtered as blank/duplicate" in caplog.text


def test_empty_ocr_from_stored_snapshots_logs_failure(monkeypatch, caplog):
    async def _case():
        monkeypatch.setattr(settings, "notes_use_audio", False)
        monkeypatch.setattr(settings, "notes_extract_provider", "ocr")
        monkeypatch.setattr(local_notes, "_gemini_available", lambda: False)
        local_notes.clear_frame_extraction_cache()

        teacher = await _user("EmptyTeacher")
        learner = await _user("EmptyLearner")
        session = await _session(teacher, learner)
        snapshot_bytes = _create_test_image((240, 240, 240), text_pattern=9)

        async def fake_load_snaps(_ls):
            return [{"bytes": snapshot_bytes, "type": "screen", "t_offset_ms": 10000, "label": "Slide 1"}]

        monkeypatch.setattr(local_notes, "load_snapshot_images_for_notes", fake_load_snaps)
        monkeypatch.setattr(local_notes, "extract_ocr_lines", lambda raw: [])

        try:
            with caplog.at_level(logging.INFO):
                notes, sources, warnings = await local_notes.build_notes_for_session(session)

            assert "[NOTES] Images successfully processed: 1" in caplog.text
            assert "[NOTES] OCR text extracted: 0 characters from 0 frame(s)" in caplog.text
            assert any("extracted no readable text" in warning for warning in warnings)
            assert sources["screen"] is True
            assert local_notes.validate_notes_payload(notes) is not None
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


# ── 2. Relevance Filtering ──────────────────────────────────────────

def test_relevance_filtering_identifies_off_topic_frames():
    # Technical on-topic slide
    assert not local_notes.is_off_topic_frame(
        "Python Functions def calculate_sum(a, b): return a + b",
        skill="Python",
        title="Functions",
        description="Learning functions in Python",
    )

    # Obvious off-topic window / tabs
    assert local_notes.is_off_topic_frame(
        "Inbox (42) - Gmail - Google Chrome",
        skill="Python",
        title="Functions",
        description="Learning functions",
    )
    assert local_notes.is_off_topic_frame(
        "Desktop Wallpaper Recycle Bin",
        skill="Python",
        title="Functions",
        description="Learning functions",
    )
    assert local_notes.is_off_topic_frame(
        "YouTube ad - Skip in 5 seconds",
        skill="Python",
        title="Functions",
        description="Learning functions",
    )


# ── 3. Coverage Analysis ────────────────────────────────────────────

def test_coverage_analysis_against_planned_topics():
    planned = ["Lists and Tuples", "Dictionaries", "Advanced Generators"]
    extracted = [
        {
            "source": "screen",
            "title": "Python Lists and Tuples",
            "bullets": ["Lists are mutable arrays", "Tuples are immutable sequences"],
            "t_ms": 120000,
        },
        {
            "source": "screen",
            "title": "Key-Value Dictionaries",
            "bullets": ["Dict keys must be hashable"],
            "t_ms": 300000,
        },
    ]

    coverage = local_notes.analyze_plan_coverage(planned, extracted)
    assert len(coverage) == 3

    # Topic 1: Lists and Tuples -> covered with timestamp
    assert coverage[0]["topic"] == "Lists and Tuples"
    assert coverage[0]["status"] == "covered"
    assert "02:00" in coverage[0]["evidence"]

    # Topic 2: Dictionaries -> covered
    assert coverage[1]["topic"] == "Dictionaries"
    assert coverage[1]["status"] == "covered"

    # Topic 3: Advanced Generators -> not covered (never invent coverage)
    assert coverage[2]["topic"] == "Advanced Generators"
    assert coverage[2]["status"] == "not_covered"
    assert "Not covered" in coverage[2]["evidence"]


# ── 4. Empty Description Plan Derivation ────────────────────────────

def test_empty_description_plan_derivation():
    timeline = [
        {"t_ms": 5000, "source": "screen", "text": "Slide 1: Variables and Integers"},
        {"t_ms": 15000, "source": "screen", "text": "Slide 2: Control Flow If Else"},
    ]

    notes = local_notes.build_deterministic_notes(
        skill="Python",
        title="Python Basics and Control Flow",
        timeline=timeline,
        description="",  # empty description!
    )

    plan = notes.get("plan_vs_covered")
    assert isinstance(plan, list) and len(plan) > 0
    # Topics derived from title + slide titles
    topics = [item["topic"] for item in plan]
    assert any("Control Flow" in t or "Variables" in t or "Basics" in t for t in topics)


# ── 5. Gemini Vision Fallback to OCR on Invalid Key ─────────────────

def test_gemini_vision_fallback_to_ocr_on_invalid_key(monkeypatch):
    async def _case():
        img = _create_test_image(color=(255, 255, 255))
        snap = {"bytes": img, "type": "screen", "t_offset_ms": 5000, "label": "Test Slide"}

        def raise_invalid_key(*args, **kwargs):
            raise ValueError("API_KEY_INVALID: API key not valid. Please pass a valid API key.")

        monkeypatch.setattr(local_notes, "_gemini_vision_extract", raise_invalid_key)
        monkeypatch.setattr(local_notes, "extract_ocr_lines", lambda b: [{"text": "Python Slide", "confidence": 0.9}])

        # Should NOT crash; gracefully falls back to OCR lines
        res = await local_notes.extract_visual_frame(
            snap, skill="Python", title="Intro", description="Intro", provider="auto"
        )
        assert res is not None
        assert "Python Slide" in res["bullets"] or res["title"] == "Python Slide"

    run(_case())


# ── 6. Full Visual Notes Pipeline (No Audio) ────────────────────────

def test_full_visual_notes_pipeline_no_audio(monkeypatch):
    async def _case():
        monkeypatch.setattr(settings, "notes_use_audio", False)
        monkeypatch.setattr(settings, "notes_extract_provider", "ocr")

        teacher = await _user("VisTeacher")
        learner = await _user("VisLearner")
        session = await _session(teacher, learner)

        img_slide = _create_test_image((230, 230, 230), text_pattern=2)
        img_wb = _create_test_image((200, 255, 200), text_pattern=3)

        fake_snapshots = [
            {"bytes": img_slide, "type": "screen", "t_offset_ms": 10000, "label": "Slide 1"},
            {"bytes": img_wb, "type": "whiteboard", "t_offset_ms": 25000, "label": "Whiteboard Diagram"},
        ]

        async def fake_load_snaps(_ls):
            return fake_snapshots

        monkeypatch.setattr(local_notes, "load_snapshot_images_for_notes", fake_load_snaps)

        def fake_ocr(b):
            if b == img_slide:
                return [{"text": "Lists and Tuples", "confidence": 0.95}, {"text": "my_list = [1, 2, 3]", "confidence": 0.9}]
            return [{"text": "Memory Diagram for Lists", "confidence": 0.85}]

        monkeypatch.setattr(local_notes, "extract_ocr_lines", fake_ocr)

        try:
            notes, sources, warnings = await local_notes.build_notes_for_session(session)

            # Audio must NOT be in sources
            assert "audio" not in sources
            assert sources["screen"] is True
            assert sources["whiteboard"] is True

            # Schema must validate cleanly
            assert local_notes.validate_notes_payload(notes) is not None
            assert notes.get("plan_vs_covered")
            # Coverage must detect Lists and Tuples
            covered_topics = [i for i in notes["plan_vs_covered"] if i["status"] == "covered"]
            assert len(covered_topics) >= 1
            assert any("Lists" in t["topic"] for t in covered_topics)
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


# ── 7. Legacy / Empty Session (No Snapshots) Never Stuck ────────────

def test_legacy_session_no_snapshots_never_stuck(monkeypatch):
    async def _case():
        monkeypatch.setattr(settings, "notes_use_audio", False)

        teacher = await _user("LegacyTeacher")
        learner = await _user("LegacyLearner")
        session = await _session(teacher, learner)

        async def empty_snaps(_ls):
            return []

        monkeypatch.setattr(local_notes, "load_snapshot_images_for_notes", empty_snaps)

        try:
            notes, sources, warnings = await local_notes.build_notes_for_session(session)

            # Warning must clearly state no screen/whiteboard captured
            assert any("no screen or whiteboard" in w.lower() for w in warnings)
            assert sources == {
                "screen": False,
                "whiteboard": False,
                "chat": False,
                "presentation": False,
            }
            assert notes["summary"]
            # Valid schema produced, never stuck or failed
            assert local_notes.validate_notes_payload(notes) is not None
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


# ── 8. PDF Rendering with Planned vs Covered & Slide Notes ──────────

def test_pdf_rendering_with_plan_vs_covered_and_slide_notes():
    notes = {
        "title": "Python Advanced Session",
        "teacher": "Alice Teacher",
        "student": "Bob Learner",
        "date": "2026-11-17",
        "time": "14:00",
        "duration": "45m",
        "summary": "We covered Python lists, dicts, and memory layouts.",
        "key_concepts": ["Lists are dynamic arrays", "Dicts use hash tables"],
        "plan_vs_covered": [
            {"topic": "Python Lists", "status": "covered", "evidence": "Slide 1 at 02:15"},
            {"topic": "Dictionaries", "status": "partially_covered", "evidence": "Slide 2 at 05:00"},
            {"topic": "Generators", "status": "not_covered", "evidence": "Not covered in captured slides."},
        ],
        "slide_notes": [
            {"title": "Slide 1: Python Lists", "timestamp": "02:15", "notes": ["Dynamic array resizing"], "code": ["x = []"]},
            {"title": "Slide 2: Dictionaries", "timestamp": "05:00", "notes": ["Hash table collisions"], "code": ["d = {}"]},
        ],
        "sources": {"screen": True, "whiteboard": True, "chat": False},
        "warnings": ["1 off-topic screen capture was excluded."],
    }

    pdf_bytes = render_notes_pdf(notes, "Python")
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1000


# ── 9. Batch Vision Extraction & Token Tracking ──────────────────────

class MockGeminiResponse:
    def __init__(self, text: str, prompt_tokens: int = 150, candidates_tokens: int = 75):
        self.text = text
        self.usage_metadata = type(
            "UsageMetadata",
            (),
            {
                "prompt_token_count": prompt_tokens,
                "candidates_token_count": candidates_tokens,
                "total_token_count": prompt_tokens + candidates_tokens,
            },
        )()


def test_batch_gemini_vision_extraction(monkeypatch):
    async def _case():
        local_notes.clear_frame_extraction_cache()
        img1 = _create_test_image((210, 210, 210), text_pattern=1)
        img2 = _create_test_image((220, 220, 220), text_pattern=2)

        batch_frames = [
            {"bytes": img1, "type": "screen", "t_ms": 10000},
            {"bytes": img2, "type": "screen", "t_ms": 25000},
        ]

        extracted_json = [
            {
                "frame_index": 0,
                "t_ms": 10000,
                "source": "screen",
                "slide_title": "Slide 1: Variables",
                "bullets": ["x = 10", "Variables store data"],
                "code": ["x = 10"],
                "formulas": [],
                "diagram_description": "",
                "handwriting_text": "",
                "relevance": 1.0,
                "off_topic": False,
            },
            {
                "frame_index": 1,
                "t_ms": 25000,
                "source": "screen",
                "slide_title": "Slide 2: Functions",
                "bullets": ["def add(a, b): return a + b"],
                "code": ["def add(a, b): return a + b"],
                "formulas": [],
                "diagram_description": "",
                "handwriting_text": "",
                "relevance": 0.9,
                "off_topic": False,
            },
        ]

        calls = []

        def mock_generate(contents, **kwargs):
            calls.append(contents)
            return MockGeminiResponse(json.dumps(extracted_json), prompt_tokens=200, candidates_tokens=80)

        import app.core.gemini as core_gemini
        monkeypatch.setattr(core_gemini, "generate_with_fallback", mock_generate)
        monkeypatch.setattr(local_notes, "_gemini_available", lambda: True)

        tracker = local_notes.TimingTracker()
        deadline = local_notes.Deadline(60)

        results = await local_notes._extract_frames_batch_gemini(
            batch_frames,
            skill="Python",
            title="Python Functions",
            description="Variables and functions",
            tracker=tracker,
            deadline=deadline,
        )

        assert len(results) == 2
        assert len(calls) == 1  # Batched in 1 call!
        assert results[0]["slide_title"] == "Slide 1: Variables"
        assert results[1]["slide_title"] == "Slide 2: Functions"
        # Token usage tracked
        assert tracker.get("gemini_prompt_tokens") == 200
        assert tracker.get("gemini_candidates_tokens") == 80
        assert tracker.get("gemini_total_tokens") == 280

    run(_case())


# ── 10. Frame Cache Hit Avoids Gemini Call ──────────────────────────

def test_frame_cache_hit_avoids_gemini_call(monkeypatch):
    async def _case():
        local_notes.clear_frame_extraction_cache()
        img = _create_test_image((215, 215, 215), text_pattern=3)
        h = local_notes.hashlib.sha256(img).hexdigest()

        # Seed the cache
        local_notes.set_cached_frame_extraction(h, {
            "slide_title": "Cached Title",
            "bullets": ["Cached bullet"],
            "code": [],
            "formulas": [],
            "diagram_description": "",
            "handwriting_text": "",
            "relevance": 1.0,
            "off_topic": False,
        })

        call_count = 0

        def mock_generate(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return MockGeminiResponse("[]")

        import app.core.gemini as core_gemini
        monkeypatch.setattr(core_gemini, "generate_with_fallback", mock_generate)
        monkeypatch.setattr(local_notes, "_gemini_available", lambda: True)

        teacher = await _user("CacheTeacher")
        learner = await _user("CacheLearner")
        session = await _session(teacher, learner)

        async def fake_load_snaps(_ls):
            return [{"bytes": img, "type": "screen", "t_offset_ms": 10000}]

        monkeypatch.setattr(local_notes, "load_snapshot_images_for_notes", fake_load_snaps)

        # Mock summarizer to not make network call
        async def mock_summarize(*args, **kwargs):
            return {
                "summary": "Summary from cached slide.",
                "key_concepts": ["Cached concept"],
                "topics": [],
                "formulas_or_code": [],
                "hints": [],
                "common_mistakes": [],
                "revision_questions": [],
                "next_steps": [],
                "plan_vs_covered": [],
                "slide_notes": [],
            }

        monkeypatch.setattr(local_notes, "_gemini_summarize_and_compare", mock_summarize)

        try:
            notes, sources, warnings = await local_notes.build_notes_for_session(session)
            # generate_with_fallback for vision batch was NOT called because frame was in cache!
            assert call_count == 0
            assert sources["screen"] is True
            assert notes.get("slide_notes")
            assert notes["slide_notes"][0]["title"] == "Cached Title"
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


# ── 11. Gemini 429 Quota Retry & Backoff ────────────────────────────

def test_gemini_429_quota_retry_and_backoff(monkeypatch):
    async def _case():
        local_notes.clear_frame_extraction_cache()
        img = _create_test_image((225, 225, 225), text_pattern=4)
        batch = [{"bytes": img, "type": "screen", "t_ms": 5000}]

        call_count = 0

        def mock_generate(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise ValueError("429 ResourceExhausted: Quota exceeded for quota metric")
            return MockGeminiResponse(json.dumps([{
                "frame_index": 0,
                "t_ms": 5000,
                "source": "screen",
                "slide_title": "Recovered Slide",
                "bullets": ["Recovered after 429"],
                "code": [],
                "formulas": [],
                "diagram_description": "",
                "handwriting_text": "",
                "relevance": 1.0,
                "off_topic": False,
            }]))

        import app.core.gemini as core_gemini
        monkeypatch.setattr(core_gemini, "generate_with_fallback", mock_generate)
        monkeypatch.setattr(local_notes, "_gemini_available", lambda: True)

        # Speed up sleep in tests
        async def fast_sleep(s):
            pass
        monkeypatch.setattr(asyncio, "sleep", fast_sleep)

        tracker = local_notes.TimingTracker()
        deadline = local_notes.Deadline(60)

        results = await local_notes._extract_frames_batch_gemini(
            batch,
            skill="Python",
            title="Retry Test",
            description="Testing 429 backoff",
            tracker=tracker,
            deadline=deadline,
        )

        assert call_count == 2
        assert len(results) == 1
        assert results[0]["slide_title"] == "Recovered Slide"

    run(_case())


# ── 12. Summarize & Compare JSON Repair ─────────────────────────────

def test_gemini_summarize_and_compare_json_repair(monkeypatch):
    async def _case():
        call_count = 0

        def mock_generate(prompt, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                # Return non-JSON prose text that cannot be parsed locally
                return MockGeminiResponse("Here is a study notes summary in prose:\nVariables in Python are dynamically typed.\nFunctions use def.")
            # Repair attempt returns valid JSON
            valid_payload = {
                "summary": "Repaired summary of the live class.",
                "key_concepts": ["Concept A", "Concept B"],
                "plan_vs_covered": [
                    {"topic": "Variables", "status": "covered", "evidence": "Slide 1 at 01:00"}
                ],
                "topics": [
                    {"title": "Variables", "timestamp": "01:00", "notes": ["Variable assignment"], "code": ["x = 1"]}
                ],
                "formulas_or_code": ["x = 1"],
                "hints": [{"question": "What is x?", "hint": "Look at assignment", "difficulty": "easy"}],
                "common_mistakes": ["Type mismatch"],
                "revision_questions": [{"question": "How to define x?", "hint": "Use =" }],
                "next_steps": ["Practice more"],
                "slide_notes": [{"t_ms": 60000, "title": "Slide 1", "bullets": ["Variables"]}],
            }
            return MockGeminiResponse(json.dumps(valid_payload))

        import app.core.gemini as core_gemini
        monkeypatch.setattr(core_gemini, "generate_with_fallback", mock_generate)
        monkeypatch.setattr(local_notes, "_gemini_available", lambda: True)

        tracker = local_notes.TimingTracker()
        deadline = local_notes.Deadline(60)

        notes = await local_notes._gemini_summarize_and_compare(
            skill="Python",
            title="Variables Session",
            description="Learning variables",
            planned_topics=["Variables"],
            timeline_items=[{"source": "screen", "t_ms": 60000, "title": "Slide 1", "bullets": ["Variables"]}],
            chat_entries=[],
            tracker=tracker,
            deadline=deadline,
        )

        assert call_count == 2  # 1 initial + 1 repair call!
        assert notes is not None
        assert notes["summary"] == "Repaired summary of the live class."
        # Code disclaimer verified
        assert "# from slides, may contain errors" in notes["formulas_or_code"][0]

    run(_case())


# ── 13. Code Snippets Prepend Disclaimer ────────────────────────────

def test_code_snippets_prepended_with_slide_disclaimer():
    raw_payload = {
        "summary": "Session on sorting.",
        "key_concepts": ["Quicksort"],
        "plan_vs_covered": [],
        "topics": [
            {
                "title": "Quicksort Implementation",
                "timestamp": "05:00",
                "notes": ["Divide and conquer"],
                "code": ["def quicksort(arr): return arr"],
            }
        ],
        "formulas_or_code": ["pivot = arr[0]"],
        "hints": [],
        "common_mistakes": [],
        "revision_questions": [],
        "next_steps": [],
        "slide_notes": [],
    }

    validated = local_notes.validate_notes_payload(raw_payload)
    assert validated is not None
    # Code in formulas_or_code
    assert validated["formulas_or_code"][0].startswith("# from slides, may contain errors")
    # Code in topics
    assert validated["topics"][0]["code"][0].startswith("# from slides, may contain errors")
