"""Regression tests for real presentation content flowing into AI notes and PDFs."""

import asyncio
import io
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import fitz
import httpx
import pytest
from bson import ObjectId
from PIL import Image, ImageDraw
from pptx import Presentation
from reportlab.pdfgen import canvas

from app.core.config import settings
from app.core.security import create_access_token
from app.main import app
from app.models.live_session import LiveSession
from app.models.user import User
import app.routes.live_sessions as live_sessions_route
from app.services import local_notes
from app.services.presentation_content import (
    PresentationExtractionError,
    extract_presentation_content,
    presentation_kind,
    presentation_to_slide_notes,
    presentation_to_timeline_items,
)
from app.services.reportlab_notes_pdf import (
    has_meaningful_note_content,
    render_notes_pdf_reportlab,
)
from tests.conftest import run


SLIDE_TITLES = [
    "Python Programming - Strings",
    "What is a String?",
    "String Operations",
    "Useful String Methods",
]


def _make_pptx() -> bytes:
    deck = Presentation()

    title_slide = deck.slides.add_slide(deck.slide_layouts[0])
    title_slide.shapes.title.text = SLIDE_TITLES[0]
    title_slide.placeholders[1].text = "Learn how strings work in Python."

    definition_slide = deck.slides.add_slide(deck.slide_layouts[1])
    definition_slide.shapes.title.text = SLIDE_TITLES[1]
    definition_slide.placeholders[1].text = (
        "String definition: a sequence of characters\n"
        "String creation: name = 'SkillSphere'\n"
        "String immutability: characters cannot be changed in place"
    )
    definition_slide.notes_slide.notes_text_frame.text = (
        "Emphasise that strings are immutable."
    )

    operations_slide = deck.slides.add_slide(deck.slide_layouts[1])
    operations_slide.shapes.title.text = SLIDE_TITLES[2]
    operations_slide.placeholders[1].text = (
        "Concatenation\nRepetition\nIndexing\nSlicing"
    )

    methods_slide = deck.slides.add_slide(deck.slide_layouts[1])
    methods_slide.shapes.title.text = SLIDE_TITLES[3]
    methods_slide.placeholders[1].text = (
        "upper()\nlower()\nstrip()\nreplace()\ntext = '  hello  '.strip().upper()"
    )

    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def _make_pdf() -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    pages = [
        ["Python Programming - Strings", "Learn how strings work in Python."],
        ["What is a String?", "String definition", "String immutability"],
    ]
    for lines in pages:
        y = 760
        for line in lines:
            pdf.drawString(60, y, line)
            y -= 24
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _make_image_bytes(color: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (400, 240), color)
    draw = ImageDraw.Draw(image)
    for y in range(0, 240, 20):
        draw.line((0, y, 400, y), fill=(255, 255, 255), width=2)
    draw.text((20, 20), "SLIDE TEXT", fill=(255, 255, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


class _FakeGridFSBucket:
    def __init__(self):
        self.files: dict[ObjectId, tuple[bytes, dict]] = {}

    async def upload_from_stream(self, filename: str, data: bytes, metadata: dict | None = None):
        file_id = ObjectId()
        self.files[file_id] = (data, metadata or {"filename": filename})
        return file_id

    async def open_download_stream(self, file_id: ObjectId):
        data, metadata = self.files[ObjectId(str(file_id))]

        class _Stream:
            length = len(data)

            def __init__(self):
                self._pos = 0

            async def read(self, size: int = -1) -> bytes:
                if size is None or size < 0:
                    chunk = data[self._pos:]
                    self._pos = len(data)
                    return chunk
                chunk = data[self._pos:self._pos + size]
                self._pos += len(chunk)
                return chunk

            def close(self):
                return None

        return _Stream()

    async def delete(self, file_id: ObjectId):
        self.files.pop(ObjectId(str(file_id)), None)


async def _user(first_name: str) -> User:
    user = User(
        first_name=first_name,
        last_name="SourceTester",
        email=f"source_{first_name.lower()}_{uuid.uuid4().hex[:8]}@skillsphere.test",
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
        title="Python Strings",
        description="Strings, operations and methods",
        scheduled_time=now - timedelta(minutes=20),
        class_started_at=now - timedelta(minutes=10),
        duration_minutes=45,
        status="completed",
        room_id=f"room_{uuid.uuid4().hex[:8]}",
    )
    values.update(kwargs)
    session = LiveSession(**values)
    await session.insert()
    return session


async def _cleanup(users: list[User], sessions: list[LiveSession]) -> None:
    await LiveSession.get_motor_collection().delete_many(
        {"_id": {"$in": [session.id for session in sessions]}}
    )
    await User.get_motor_collection().delete_many(
        {"_id": {"$in": [user.id for user in users]}}
    )


def test_presentation_kind_and_pptx_extraction():
    assert presentation_kind("deck.PPTX") == "pptx"
    assert presentation_kind("notes.PDF") == "pdf"
    with pytest.raises(PresentationExtractionError, match="Legacy .ppt"):
        presentation_kind("deck.ppt")

    extraction = extract_presentation_content("strings.pptx", _make_pptx())
    assert extraction["kind"] == "pptx"
    assert extraction["slide_count"] == 4
    assert [slide["title"] for slide in extraction["slides"]] == SLIDE_TITLES
    assert any("String immutability" in bullet for bullet in extraction["slides"][1]["bullets"])
    assert "immutable" in extraction["slides"][1]["speaker_notes"].lower()
    assert any("strip().upper()" in bullet for bullet in extraction["slides"][3]["bullets"])


def test_pdf_extraction_preserves_ordered_page_text():
    extraction = extract_presentation_content("strings.pdf", _make_pdf())
    assert extraction["kind"] == "pdf"
    assert extraction["slide_count"] == 2
    assert extraction["slides"][0]["title"] == "Python Programming - Strings"
    assert "String immutability" in extraction["slides"][1]["bullets"]


def test_presentation_helpers_keep_slide_order_and_source_content():
    extraction = extract_presentation_content("strings.pptx", _make_pptx())
    timeline = presentation_to_timeline_items(extraction)
    slide_notes = presentation_to_slide_notes(extraction)

    assert [item["slide_number"] for item in timeline] == [1, 2, 3, 4]
    assert all(item["source"] == "presentation" for item in timeline)
    assert [slide["slide_number"] for slide in slide_notes] == [1, 2, 3, 4]
    assert slide_notes[2]["title"] == "Slide 3: String Operations"
    assert "Slicing" in slide_notes[2]["notes"]
    assert any("strip().upper()" in code for code in slide_notes[3]["code"])


def test_content_validation_rejects_placeholders_and_accepts_source_presentation():
    extraction = extract_presentation_content("strings.pptx", _make_pptx())
    valid = local_notes.validate_extracted_content(
        raw_snapshots=[],
        presentation=extraction,
        timeline_items=presentation_to_timeline_items(extraction),
        analyzed_image_count=0,
    )
    assert valid["is_valid"] is True
    assert valid["source_slides"] == 4
    assert valid["source_paragraphs"] > 0
    assert valid["has_meaningful_text"] is True

    invalid = local_notes.validate_extracted_content(
        raw_snapshots=[{"bytes": b"image", "type": "screen"}],
        presentation=None,
        timeline_items=[{
            "source": "screen",
            "title": "No specific slide or whiteboard content was provided.",
            "text": "(none)",
        }],
        analyzed_image_count=1,
    )
    assert invalid["is_valid"] is False
    assert invalid["snapshots_uploaded"] == 1
    assert invalid["has_meaningful_text"] is False


def test_reportlab_pdf_preserves_presentation_text_and_exact_code():
    extraction = extract_presentation_content("strings.pptx", _make_pptx())
    notes = {
        "title": "Python Programming - Strings",
        "teacher": "Alice Teacher",
        "date": "2026-11-19",
        "summary": "Strings in Python, their operations and methods.",
        "slide_notes": presentation_to_slide_notes(extraction),
    }
    assert has_meaningful_note_content(notes) is True

    pdf_bytes, page_count = render_notes_pdf_reportlab(
        notes, "Python", return_page_count=True, require_content=True
    )
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        assert len(document) == page_count
        text = "\n".join(page.get_text() for page in document)

    for expected in (
        "Slide 1: Python Programming - Strings",
        "String immutability",
        "Slicing",
        "upper()",
        "text = '  hello  '.strip().upper()",
    ):
        assert expected in text


def test_educational_filtering_removes_classroom_noise_and_keeps_strings_content():
    context = "Python Programming - Strings; string methods and slicing"
    mixed = "\n".join([
        "String definition: a sequence of characters",
        "String creation: name = 'SkillSphere'",
        "String immutability: characters cannot be changed in place",
        "VITE v8.0.0 ready in 312 ms",
        "npm install react",
        "mongodb://localhost:27017/skillsphere connected",
        "API_KEY=abcdefghijklmnopqrstuvwxyz",
        "DevTools source map loaded",
    ])
    filtered = local_notes.filter_educational_text(mixed, context=context)
    assert "String definition: a sequence of characters" in filtered
    assert "String creation: name = 'SkillSphere'" in filtered
    assert "String immutability: characters cannot be changed in place" in filtered
    assert "VITE v8.0.0" not in filtered
    assert "npm install" not in filtered
    assert "mongodb://" not in filtered
    assert "API_KEY" not in filtered
    assert "DevTools" not in filtered

    frame = local_notes.normalize_frame_extraction(
        {
            "slide_title": "Python Strings",
            "bullets": [
                "Slicing returns a substring",
                "VITE v8.0.0 ready in 312 ms",
                "npm install react",
            ],
        },
        context=context,
    )
    assert frame["bullets"] == ["Slicing returns a substring"]
    assert frame["noise_filtered_lines"] == 2
    assert frame["off_topic"] is False


def test_educational_filtering_keeps_tool_logs_when_tool_is_the_lesson():
    context = "Learning the Vite build tool and frontend development workflow"
    text = "VITE v8.0.0 ready in 312 ms\nnpm install vite"
    filtered = local_notes.filter_educational_text(text, context=context)
    assert "VITE v8.0.0 ready in 312 ms" in filtered
    assert "npm install vite" in filtered


def test_reportlab_pdf_has_structured_beginner_sections_without_raw_ocr():
    notes = {
        "title": "Python Strings",
        "teacher": "Alice Teacher",
        "date": "2026-11-21",
        "learning_objectives": ["Explain what a Python string is"],
        "introduction": "Strings store text in Python.",
        "basic_concepts": ["A string is a sequence of characters"],
        "topic_explanations": [
            {
                "title": "String Slicing",
                "simple_definition": "Slicing selects part of a string.",
                "why_it_is_used": "It extracts only the needed characters.",
                "how_it_works": "Use start:end indexes inside square brackets.",
                "syntax": "text[start:end]",
                "simple_example": "text = 'SkillSphere'",
                "step_by_step": ["Create a string", "Choose start and end indexes"],
                "expected_output": "Skills",
                "real_world_application": "Extract a username from an email address.",
            }
        ],
        "code_examples": [
            {
                "title": "Strip and upper",
                "code": "text = '  hello  '.strip().upper()",
                "explanation": "Strip removes spaces, upper converts to capitals.",
                "expected_output": "HELLO",
            }
        ],
        "practice_questions": [
            {"category": "basic", "question": "What is a string?", "hint": "Think of text."}
        ],
        "conclusion": "Strings are used to store and process text.",
        "extracted_content": [
            {
                "title": "Raw OCR Frame",
                "paragraphs": ["VITE v8.0.0 ready in 312 ms"],
            }
        ],
    }
    pdf_bytes = render_notes_pdf_reportlab(notes, "Python")
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        text = "\n".join(page.get_text() for page in document)
    for expected in (
        "Table of Contents",
        "Learning Level",
        "Learning Objectives",
        "Introduction",
        "Basic Concepts",
        "Topic-wise Detailed Explanation",
        "Syntax and Code Examples",
        "Practice Questions",
        "Conclusion",
        "text = '  hello  '.strip().upper()",
    ):
        assert expected in text
    assert "Raw OCR Frame" not in text
    assert "VITE v8.0.0" not in text


def test_reportlab_empty_content_guard_is_opt_in():
    empty = {"title": "Session Notes", "summary": "No content was provided."}
    assert has_meaningful_note_content(empty) is False
    assert render_notes_pdf_reportlab(empty, "Python").startswith(b"%PDF-")
    with pytest.raises(ValueError, match="No presentation or screen content"):
        render_notes_pdf_reportlab(empty, "Python", require_content=True)


def test_visual_pipeline_prefers_uploaded_presentation(monkeypatch):
    monkeypatch.setattr(settings, "notes_use_audio", False)
    extraction = extract_presentation_content("strings.pptx", _make_pptx())

    async def no_snapshots(_ls):
        return []

    async def load_presentation(_ls):
        return extraction

    monkeypatch.setattr(local_notes, "load_snapshot_images_for_notes", no_snapshots)
    monkeypatch.setattr(local_notes, "load_presentation_extraction", load_presentation)

    session = SimpleNamespace(
        id="000000000000000000000001",
        skill="Python",
        title="Python Strings",
        description="Strings, operations and methods",
        screen_snapshots=[],
        whiteboard_data=[],
        transcript=[],
        presentation_file_id="0000000000000000000000aa",
    )

    notes, sources, _warnings = run(local_notes.build_notes_for_session(session))
    validation = notes["content_validation"]
    slide_notes = notes["slide_notes"]

    assert sources["presentation"] is True
    assert validation["is_valid"] is True
    assert validation["source_slides"] == 4
    assert [slide["slide_number"] for slide in slide_notes] == [1, 2, 3, 4]
    assert any("Slicing" in slide["notes"] for slide in slide_notes)
    assert all("Slide " in slide["title"] for slide in slide_notes)


def test_no_content_marks_session_not_available():
    async def _case():
        teacher = await _user("NoContentTeacher")
        learner = await _user("NoContentLearner")
        session = await _session(teacher, learner, notes_status="processing")
        validation = {
            "snapshots_captured": 0,
            "snapshots_uploaded": 0,
            "images_analyzed": 0,
            "source_slides": 0,
            "has_meaningful_text": False,
            "is_valid": False,
        }
        try:
            await local_notes._mark_notes_no_content(session.id, validation, ["No screen captured"])
            stored = await LiveSession.get(session.id)
            assert stored.notes_status == "not_available"
            assert stored.notes_error
            assert "No presentation text" in stored.notes_error
            assert stored.notes_content_validation == validation
            assert stored.notes_pdf_gridfs_id is None
        finally:
            await _cleanup([teacher, learner], [session])

    run(_case())


def test_presentation_upload_and_snapshot_permissions(monkeypatch):
    async def _case():
        gridfs = _FakeGridFSBucket()
        monkeypatch.setattr(live_sessions_route, "get_gridfs_bucket", lambda: gridfs)

        teacher = await _user("UploadTeacher")
        learner = await _user("UploadLearner")
        completed = await _session(teacher, learner, status="completed")
        live = await _session(teacher, learner, status="live")
        teacher_token = create_access_token(str(teacher.id))
        learner_token = create_access_token(str(learner.id))
        pptx_bytes = _make_pptx()
        screen_jpeg = _make_image_bytes((40, 120, 200))

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                teacher_headers = {"Authorization": f"Bearer {teacher_token}"}
                learner_headers = {"Authorization": f"Bearer {learner_token}"}

                uploaded = await client.post(
                    f"/api/live-sessions/{completed.id}/presentation",
                    headers=teacher_headers,
                    files={"file": ("strings.pptx", pptx_bytes, "application/octet-stream")},
                )
                assert uploaded.status_code == 200
                assert uploaded.json()["kind"] == "pptx"
                assert uploaded.json()["slide_count"] == 4

                details = await client.get(
                    f"/api/live-sessions/{completed.id}/presentation", headers=learner_headers
                )
                assert details.status_code == 200
                assert details.json()["filename"] == "strings.pptx"

                forbidden_upload = await client.post(
                    f"/api/live-sessions/{completed.id}/presentation",
                    headers=learner_headers,
                    files={"file": ("strings.pptx", pptx_bytes, "application/octet-stream")},
                )
                assert forbidden_upload.status_code == 403

                screen_snapshot = await client.post(
                    f"/api/live-sessions/{live.id}/snapshots",
                    headers=learner_headers,
                    data={
                        "source": "screen",
                        "type": "screen",
                        "capture_role": "student",
                        "t_offset_ms": "10000",
                    },
                    files={"file": ("screen.jpg", screen_jpeg, "image/jpeg")},
                )
                assert screen_snapshot.status_code == 200
                assert screen_snapshot.json()["snapshot"]["capture_role"] == "student"

                forbidden_board = await client.post(
                    f"/api/live-sessions/{live.id}/snapshots",
                    headers=learner_headers,
                    data={"source": "whiteboard", "type": "whiteboard"},
                    files={"file": ("board.jpg", screen_jpeg, "image/jpeg")},
                )
                assert forbidden_board.status_code == 403

                stored = await LiveSession.get(live.id)
                assert len(stored.screen_snapshots) == 1
                assert stored.screen_snapshots[0]["capture_role"] == "student"
                assert stored.screen_share_used is True
        finally:
            await _cleanup([teacher, learner], [completed, live])

    run(_case())
