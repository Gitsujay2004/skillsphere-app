"""Comprehensive tests for SkillSphere PDF generation (`generate_notes_pdf`)
and download endpoint (`GET /api/live-sessions/{id}/notes/pdf`), opening and
verifying the actual generated PDF binary with `pdfplumber`.
"""

from datetime import datetime
import io
import uuid

import httpx
import pdfplumber
from bson import ObjectId
from PIL import Image

from app.main import app
from app.core.security import create_access_token, hash_password
from app.models.live_session import LiveSession
from app.models.user import TeachingSkill, User
import app.routes.live_sessions as live_sessions_route
from app.services.session_notes import generate_notes_pdf
from tests.conftest import run


class _FakeGridOut:
    def __init__(self, data: bytes, metadata: dict | None = None):
        self._data = data
        self._pos = 0
        self.length = len(data)
        self.metadata = metadata or {}

    async def read(self, n: int = -1) -> bytes:
        if self._pos >= self.length:
            return b""
        if n is None or n < 0:
            chunk = self._data[self._pos:]
            self._pos = self.length
            return chunk
        chunk = self._data[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk

    def close(self):
        return None


class _FakeGridFSBucket:
    def __init__(self):
        self.files: dict[ObjectId, tuple[bytes, dict]] = {}

    def put_bytes(self, raw: bytes, content_type: str = "image/jpeg") -> str:
        oid = ObjectId()
        self.files[oid] = (raw, {"contentType": content_type})
        return str(oid)

    async def open_download_stream(self, file_id: ObjectId) -> _FakeGridOut:
        if file_id not in self.files:
            raise FileNotFoundError(file_id)
        raw, meta = self.files[file_id]
        return _FakeGridOut(raw, meta)

    async def upload_from_stream(self, filename: str, data: bytes, metadata: dict | None = None):
        oid = ObjectId()
        self.files[oid] = (data, metadata or {"filename": filename})
        return oid


def _make_image_bytes(size: tuple[int, int] = (1280, 720), color=(40, 110, 200), fmt="PNG") -> bytes:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _open_pdf(pdf_bytes: bytes):
    assert pdf_bytes.startswith(b"%PDF-"), "Output is not a valid PDF document"
    return pdfplumber.open(io.BytesIO(pdf_bytes))


def _all_text(pdf) -> str:
    return "\n".join((page.extract_text() or "") for page in pdf.pages)


def test_pdf_normal_python_skill():
    notes = {
        "title": "Python — Session Notes",
        "date": "November 11, 2026",
        "time": "2:00 PM",
        "duration": "60 minutes",
        "teacher": "Ada Lovelace",
        "student": "Alan Turing",
        "description": "Covered functions, decorators, and generators cleanly.",
        "important_points": ["Use functools.wraps on custom decorators", "Prefer generators for streams"],
    }
    pdf_bytes = generate_notes_pdf(notes, "python")
    with _open_pdf(pdf_bytes) as pdf:
        text = _all_text(pdf)
        assert "SkillSphere" in text
        assert "Session Notes" in text
        assert "python" in text.lower()
        assert "Ada Lovelace" in text
        assert "Alan Turing" in text
        assert "decorators" in text
        assert "functools.wraps" in text


def test_pdf_long_and_unbroken_skill_name():
    long_skill = (
        "Advanced Distributed Python Asyncio EventLoop Microservices Architecture "
        + "WithUnbrokenIdentifier_" + ("X" * 120)
    )
    notes = {
        "title": long_skill,
        "date": "November 11, 2026",
        "time": "4:00 PM",
        "duration": "45 minutes",
        "teacher": "Grace Hopper",
        "student": "Linus Torvalds",
    }
    pdf_bytes = generate_notes_pdf(notes, long_skill)
    with _open_pdf(pdf_bytes) as pdf:
        text = _all_text(pdf)
        assert "Grace Hopper" in text
        assert "Advanced Distributed Python" in text


def test_pdf_empty_notes_minimal_fallback():
    pdf_bytes = generate_notes_pdf({}, "")
    with _open_pdf(pdf_bytes) as pdf:
        assert len(pdf.pages) <= 2
        text = _all_text(pdf)
        assert "Session Notes" in text
        assert "No recording was saved for this session." in text
        assert "intentionally left blank" not in text.lower()


def test_pdf_special_characters_unicode_and_multiparagraph_multipage():
    paragraphs = "\n\n".join(
        f"Paragraph {i}: Unicode dash — en-dash – quotes “hello” ‘world’ bullets • arrow → currency ₹500 €250 & accented José Müller."
        for i in range(1, 55)
    )
    notes = {
        "title": "Architecture Review — José Müller & Team",
        "date": "November 11, 2026",
        "time": "6:30 PM",
        "duration": "90 minutes",
        "teacher": "José Müller",
        "student": "Srinivasa Ramanujan",
        "session_agenda": "Deep dive into async pipelines -> concurrency <= 100 workers & benchmarks.",
        "description": paragraphs,
        "discussion_content": [f"[{i:02d}] Student: Question about edge case #{i} with <tags> & symbols" for i in range(1, 25)],
        "important_points": [f"Key takeaway #{i}: verify latency <= {i * 10}ms" for i in range(1, 16)],
    }
    pdf_bytes = generate_notes_pdf(notes, "Python & System Design")
    with _open_pdf(pdf_bytes) as pdf:
        assert len(pdf.pages) >= 2
        text = _all_text(pdf)
        assert "Paragraph 1:" in text
        assert "Paragraph 54:" in text
        assert "System Design" in text
        assert f"Page 1 of {len(pdf.pages)}" in text
        assert f"Page {len(pdf.pages)} of {len(pdf.pages)}" in text


def test_pdf_multiple_large_snapshots_fit_margins_and_pages():
    snapshots = [
        {
            "bytes": _make_image_bytes((3840, 2160), (20, 100, 190)),
            "label": "4K Architecture Diagram",
            "captured_at": "Nov 11, 2026 2:10 PM",
            "source": "manual",
        },
        {
            "bytes": _make_image_bytes((900, 2400), (190, 60, 70)),
            "label": "Tall Code Walkthrough Screenshot",
            "captured_at": "Nov 11, 2026 2:20 PM",
            "source": "auto",
        },
        {
            "bytes": _make_image_bytes((1600, 1200), (50, 150, 80)),
            "label": "Unit Test Results Terminal",
            "captured_at": "Nov 11, 2026 2:30 PM",
            "source": "manual",
        },
        {
            # Corrupted entry mixed in must be skipped gracefully without failing PDF
            "bytes": b"corrupted-not-an-image",
            "label": "Corrupted Frame",
        },
    ]
    notes = {
        "title": "Screen Sharing PDF Layout Test",
        "teacher": "Ada",
        "student": "Alan",
        "date": "November 11, 2026",
        "time": "2:00 PM",
        "duration": "60 minutes",
        "screen_sharing": {"summary": "Teacher shared slides, code, and test output."},
        "extracted_content": [
            {
                "title": "4K Architecture Diagram",
                "timestamp": "00:10",
                "paragraphs": ["OCR: service boundary and message queue topology."],
                "bullets": ["OCR: API Gateway -> Queue -> Worker"],
            },
            {
                "title": "Tall Code Walkthrough Screenshot",
                "timestamp": "00:20",
                "paragraphs": ["OCR: async def consume(queue):"],
                "bullets": ["OCR: await queue.get()"],
            },
            {
                "title": "Unit Test Results Terminal",
                "timestamp": "00:30",
                "paragraphs": ["OCR: 12 passed, 0 failed"],
                "bullets": [],
            },
        ],
    }
    pdf_bytes = generate_notes_pdf(notes, "python", snapshot_images=snapshots)
    with _open_pdf(pdf_bytes) as pdf:
        total_images = sum(len(page.images) for page in pdf.pages)
        assert total_images == 0
        text = _all_text(pdf)
        assert "Screen Sharing PDF Layout Test" in text
        assert "Extracted Slide Text" not in text
        assert "OCR:" not in text


def test_pdf_builds_with_tamil_and_english_mixed_text():
    from app.services.notes_pdf import render_notes_pdf

    notes = {
        "title": "Python & தமிழ் - Session Notes",
        "teacher": "செந்தில் குமார் (Senthil Kumar)",
        "student": "ஆனந்த் (Anand)",
        "date": "2026-11-16",
        "summary": "This session covered Python அடிப்படைகள் (fundamentals) and தமிழ் text processing.",
        "key_concepts": [
            "Variables and Types: மாறிகள் மற்றும் தரவு வகைகள்",
            "Functions: செயற்கூறுகள்",
        ],
        "topics": [
            {
                "title": "தமிழ் சரங்கள் (Tamil Strings)",
                "timestamp": "02:15",
                "notes": ["UTF-8 encoding handles தமிழ் எழுத்துக்கள் cleanly"],
                "code": ["greeting = 'வணக்கம் உலகம்'\nprint(greeting)"],
            }
        ],
        "formulas_or_code": ["len('தமிழ்') == 5"],
        "hints": [
            {
                "question": "How to iterate over Tamil characters? எழுத்துக்களை எவ்வாறு அணுகுவது?",
                "hint": "Use unicodedata or character lists",
                "difficulty": "medium",
            }
        ],
        "common_mistakes": ["Assuming 1 Tamil glyph == 1 byte"],
        "revision_questions": [
            {
                "question": "What is Unicode normalization? இயல்பாக்கம் என்றால் என்ன?",
                "hint": "Refer to unicodedata.normalize",
            }
        ],
        "next_steps": ["Practice string methods: சர முறைகளை பயிற்சி செய்க"],
        "notes_sources": {"audio": True, "screen": True, "chat": True},
        "warnings": ["Whiteboard was not used during this session"],
    }
    pdf_bytes = render_notes_pdf(notes, "python")
    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 0
    assert pdf_bytes.startswith(b"%PDF-")
    with _open_pdf(pdf_bytes) as pdf:
        assert len(pdf.pages) > 0
        text = _all_text(pdf)
        assert "தமிழ்" in text
        assert "அடிப்படை" in text
        assert "வணக்கம் உலகம்" in text


def test_pdf_empty_sections_skipped():
    from app.services.notes_pdf import render_notes_pdf

    notes = {
        "title": "Minimal Session Notes",
        "teacher": "Ada Lovelace",
        "student": "Alan Turing",
        "date": "2026-11-16",
        "summary": "Only summary is present in this session.",
        "key_concepts": [],
        "topics": [],
        "formulas_or_code": [],
        "hints": [],
        "common_mistakes": [],
        "revision_questions": [],
        "next_steps": [],
    }
    pdf_bytes = render_notes_pdf(notes, "python")
    with _open_pdf(pdf_bytes) as pdf:
        text = _all_text(pdf)
        assert "Summary" in text
        assert "Only summary is present in this session." in text
        assert "Key Concepts" not in text
        assert "Topic-wise Notes" not in text
        assert "Code & Formulas" not in text
        assert "Hints" not in text
        assert "Common Mistakes" not in text
        assert "Revision Questions" not in text
        assert "Next Steps" not in text


def test_pdf_very_long_string_and_code_wraps():
    from app.services.notes_pdf import render_notes_pdf

    unbroken_word = "A" * 350
    long_code = "result = process_data(" + ", ".join(f"param_{i}='{unbroken_word[:20]}'" for i in range(15)) + ")"
    notes = {
        "title": "Wrap Stress Test",
        "teacher": "Teacher",
        "student": "Student",
        "summary": f"Very long unbroken string: {unbroken_word}",
        "formulas_or_code": [long_code],
    }
    pdf_bytes = render_notes_pdf(notes, "python")
    with _open_pdf(pdf_bytes) as pdf:
        assert len(pdf.pages) > 0
        text = _all_text(pdf)
        assert "Wrap Stress Test" in text


def test_download_notes_pdf_endpoint_ist_offset_and_error_handling():
    async def _case():
        fake_gridfs = _FakeGridFSBucket()
        orig_bucket_fn = live_sessions_route.get_gridfs_bucket
        live_sessions_route.get_gridfs_bucket = lambda: fake_gridfs

        snap_file_id = fake_gridfs.put_bytes(_make_image_bytes((1280, 720), (30, 144, 255)), "image/jpeg")

        teacher = User(
            first_name="Priya",
            last_name="Nair",
            email=f"pdf_t_{uuid.uuid4().hex[:8]}@skillsphere.test",
            password_hash=hash_password("Test@1234"),
            email_verified=True,
            profile_complete=True,
            skills_teaching=[TeachingSkill(skill_name="python")],
        )
        learner = User(
            first_name="Karthik",
            last_name="Rao",
            email=f"pdf_s_{uuid.uuid4().hex[:8]}@skillsphere.test",
            password_hash=hash_password("Test@1234"),
            email_verified=True,
            profile_complete=True,
        )
        await teacher.insert()
        await learner.insert()

        # Scheduled at 09:00 UTC -> at tz_offset_minutes=-330 (IST +5:30), local time MUST be 2:30 PM
        ls = LiveSession(
            teacher_id=teacher.id,
            student_id=learner.id,
            skill="python",
            title="Python Generators & Context Managers",
            description="Yield mechanics — clean resource handling with with-blocks.",
            scheduled_time=datetime(2026, 11, 11, 9, 0, 0),
            duration_minutes=60,
            status="completed",
            ai_notes='{"description": "Explored yield from, StopIteration, and @contextmanager.\\n\\nReviewed benchmark memory savings."}',
            screen_share_used=True,
            screen_snapshots=[
                {
                    "id": "snap01",
                    "file_id": snap_file_id,
                    "label": "Generator State Diagram",
                    "source": "manual",
                    "captured_at": "2026-11-11T09:15:00Z",
                }
            ],
        )
        await ls.insert()

        learner_token = create_access_token(str(learner.id))

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                resp = await client.get(
                    f"/api/live-sessions/{ls.id}/notes/pdf?tz_offset_minutes=-330",
                    headers={"Authorization": f"Bearer {learner_token}"},
                )
                assert resp.status_code == 200
                assert resp.headers["content-type"] == "application/pdf"
                assert "SkillSphere-Notes-python-2026-11-11.pdf" in resp.headers.get("content-disposition", "")

                with _open_pdf(resp.content) as pdf:
                    text = _all_text(pdf)
                    assert "Python Generators & Context Managers" in text
                    assert "python" in text.lower()
                    assert "Priya Nair" in text
                    assert "Karthik Rao" in text
                    assert "2:30 PM" in text
                    assert "Generator State Diagram" in text
                    assert sum(len(p.images) for p in pdf.pages) == 0

                # Verify streaming of already-stored PDF
                stored_resp = await client.get(
                    f"/api/live-sessions/{ls.id}/notes/pdf",
                    headers={"Authorization": f"Bearer {learner_token}"},
                )
                assert stored_resp.status_code == 200
                assert stored_resp.headers["content-type"] == "application/pdf"
                assert "SkillSphere-Notes-python-2026-11-11.pdf" in stored_resp.headers.get("content-disposition", "")

                # Verify outsider user receives 403 Forbidden
                outsider = User(
                    first_name="Outsider",
                    last_name="User",
                    email=f"outsider_{uuid.uuid4().hex[:8]}@skillsphere.test",
                    password_hash=hash_password("Test@1234"),
                    email_verified=True,
                    profile_complete=True,
                )
                await outsider.insert()
                outsider_token = create_access_token(str(outsider.id))
                try:
                    out_resp = await client.get(
                        f"/api/live-sessions/{ls.id}/notes/pdf",
                        headers={"Authorization": f"Bearer {outsider_token}"},
                    )
                    assert out_resp.status_code == 403
                finally:
                    await User.get_motor_collection().delete_many({"_id": outsider.id})

                # Verify 409 while processing
                ls_proc = LiveSession(
                    teacher_id=teacher.id,
                    student_id=learner.id,
                    skill="python",
                    title="Processing Session",
                    scheduled_time=datetime(2026, 11, 11, 10, 0, 0),
                    duration_minutes=30,
                    status="completed",
                    notes_status="processing",
                    notes_stage="summarizing",
                )
                await ls_proc.insert()
                try:
                    proc_resp = await client.get(
                        f"/api/live-sessions/{ls_proc.id}/notes/pdf",
                        headers={"Authorization": f"Bearer {learner_token}"},
                    )
                    assert proc_resp.status_code == 409
                    assert "summarizing" in proc_resp.json()["detail"]
                finally:
                    await LiveSession.get_motor_collection().delete_many({"_id": ls_proc.id})

                # Verify an unavailable stored PDF reference returns a clean 500
                    ls.notes_pdf_gridfs_id = str(ObjectId())
                    await ls.save()
                    bad_resp = await client.get(
                        f"/api/live-sessions/{ls.id}/notes/pdf",
                        headers={"Authorization": f"Bearer {learner_token}"},
                    )
                    assert bad_resp.status_code == 500
                    assert bad_resp.json()["detail"] == "Stored notes PDF is unavailable"
        finally:
            live_sessions_route.get_gridfs_bucket = orig_bucket_fn
            await LiveSession.get_motor_collection().delete_many({"_id": ls.id})
            await User.get_motor_collection().delete_many({"_id": {"$in": [teacher.id, learner.id]}})

    run(_case())
