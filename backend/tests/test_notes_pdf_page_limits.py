"""Tests for SkillSphere Notes PDF page limits (min 3, max 8) and 10-second capture sampling."""

import io
import pytest
import pdfplumber
import numpy as np
from PIL import Image

from app.core.config import settings
from app.services.notes_pdf import (
    render_notes_pdf,
    render_notes_pdf_bounded,
    _group_slides,
    _truncate_code,
    _build_study_plan_points,
)
from app.services.local_notes import deduplicate_and_sample_frames


def _make_test_image_bytes(r: int = 100, g: int = 150, b: int = 200, marker: int = 0) -> bytes:
    """Create a test image with high variance so deduplication doesn't treat it as blank."""
    arr = np.zeros((100, 100, 3), dtype=np.uint8)
    arr[:, :50] = [r, g, b]
    arr[:, 50:] = [(255 - r + marker) % 256, (255 - g) % 256, (255 - b) % 256]
    img = Image.fromarray(arr)
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_config_defaults():
    """Verify configured environment defaults for 10s capture and min 3 / max 8 page bounds."""
    assert getattr(settings, "snapshot_interval_seconds", 10) == 10
    assert getattr(settings, "snapshot_skip_unchanged", True) is True
    assert getattr(settings, "max_snapshots_per_session", 600) == 600
    assert getattr(settings, "notes_max_frames", 40) == 40
    assert getattr(settings, "notes_pdf_min_pages", 3) == 3
    assert getattr(settings, "notes_pdf_max_pages", 8) == 8


def test_sparse_and_short_class_produces_minimum_3_pages():
    """A short 3-minute sparse class must produce at least 3 pages with study plan and callout."""
    sparse_notes = {
        "title": "Quick Standup & Overview",
        "teacher": "Alice Smith",
        "student": "Bob Jones",
        "date": "2026-11-17",
        "time": "10:00 AM",
        "duration": "3 minutes",
        "summary": "Brief 3-minute introductory sync on React hooks.",
        "key_concepts": ["State vs Props", "useState syntax"],
        "plan_vs_covered": [
            {"topic": "Hook fundamentals", "status": "covered", "evidence": "Intro slide"},
            {"topic": "useEffect lifecycle", "status": "not_covered", "evidence": "Ran out of time"},
        ],
        "hints": [
            {"question": "How to declare state?", "hint": "Call useState with initial value", "difficulty": "easy"}
        ],
        "revision_questions": [
            {"question": "What does useState return?", "hint": "A 2-element tuple with value and setter"}
        ],
        "next_steps": ["Read React documentation on hooks."],
    }

    pdf_bytes, page_count = render_notes_pdf_bounded(sparse_notes, "React")
    assert page_count >= 3, f"Expected >= 3 pages, got {page_count}"
    assert page_count <= 8, f"Expected <= 8 pages, got {page_count}"

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        assert len(pdf.pages) == page_count
        # Verify callout banner appears
        full_text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        assert "Short class: limited content captured" in full_text
        assert "How to Revise This Class" in full_text
        assert "State vs Props" in full_text
        assert "useEffect lifecycle" in full_text


def test_standard_class_stays_within_bounds():
    """A typical 30-45 minute class stays comfortably between 3 and 8 pages."""
    standard_notes = {
        "title": "Python Data Structures",
        "teacher": "Guido",
        "student": "Learner",
        "date": "2026-11-17",
        "time": "02:00 PM",
        "duration": "45 minutes",
        "summary": "Comprehensive overview of lists, tuples, dictionaries, and sets in Python 3.",
        "key_concepts": [
            "Lists are mutable ordered sequences",
            "Tuples are immutable ordered records",
            "Dictionaries provide O(1) hash map lookups",
            "Sets ensure unique membership testing",
        ],
        "plan_vs_covered": [
            {"topic": "Lists & indexing", "status": "covered", "evidence": "Slide 1"},
            {"topic": "Dict comprehension", "status": "covered", "evidence": "Slide 3"},
            {"topic": "Memory overhead", "status": "partially_covered", "evidence": "Slide 5"},
        ],
        "slide_notes": [
            {
                "title": f"Topic {i}: Structures in Practice",
                "timestamp": f"0{i}:30",
                "notes": [f"Detail {j} about data structure memory and performance" for j in range(3)],
                "code": ["# list comprehension", "squares = [x**2 for x in range(10)]"],
            }
            for i in range(1, 10)
        ],
        "hints": [
            {"question": f"Question {i} on dict lookups?", "hint": f"Consider hash collisions {i}", "difficulty": "medium"}
            for i in range(1, 5)
        ],
        "revision_questions": [
            {"question": f"When would you prefer a set over a list {i}?", "hint": f"Think about lookup time complexity {i}"}
            for i in range(1, 5)
        ],
        "next_steps": ["Implement custom hashable class."],
    }

    pdf_bytes, page_count = render_notes_pdf_bounded(standard_notes, "Python")
    assert 3 <= page_count <= 8, f"Expected between 3 and 8 pages, got {page_count}"


def test_huge_60_minute_class_compaction_ladder_caps_at_8_pages():
    """A huge 60-minute class with 60 slides and 40 questions triggers compaction and caps at <= 8 pages."""
    huge_notes = {
        "title": "Advanced Distributed Systems & Consensus Algorithms",
        "teacher": "Leslie Lamport",
        "student": "Senior Engineer",
        "date": "2026-11-17",
        "time": "09:00 AM",
        "duration": "60 minutes",
        "summary": "In-depth mathematical treatment of Paxos, Raft, Byzantine fault tolerance, vector clocks, and linearizability.",
        "key_concepts": [f"Consensus Invariant #{i}: Safe state replication across node partitions" for i in range(15)],
        "plan_vs_covered": [
            {"topic": f"Protocol Phase #{i}", "status": "covered", "evidence": f"Slide {i}"}
            for i in range(1, 20)
        ],
        "slide_notes": [
            {
                "title": f"Slide {i}: Quorum Mechanics & Split Brains",
                "timestamp": f"{i:02d}:00",
                "notes": [
                    f"Point A: Majority voting guarantees intersection among {i} replicas.",
                    f"Point B: Term numbers prevent stale leaders from committing uncommitted logs.",
                    f"Point C: Heartbeat timers must strictly exceed network round-trip time variance.",
                ],
                "code": [
                    "def handle_vote_request(candidate_id, term, last_log_index):",
                    "    if term > current_term and log_is_up_to_date(last_log_index):",
                    "        voted_for = candidate_id",
                    "        return GrantVote(term)",
                ],
            }
            for i in range(1, 45)
        ],
        "hints": [
            {"question": f"How to resolve split-brain election tie {i}?", "hint": f"Use randomized election timeout {i}", "difficulty": "hard"}
            for i in range(1, 25)
        ],
        "common_mistakes": [
            f"Assuming clock synchronization without hardware PTP in distributed consensus {i}."
            for i in range(1, 15)
        ],
        "revision_questions": [
            {"question": f"Explain why 2F+1 nodes are needed to tolerate F failures in Raft {i}?", "hint": f"Pigeonhole principle on quorum intersection {i}"}
            for i in range(1, 25)
        ],
        "next_steps": ["Read the Raft TLA+ formal specification.", "Run Jepsen tests on the Raft implementation."],
    }

    # Include test snapshots as well
    snapshots = [
        {"bytes": _make_test_image_bytes(r=20 + i * 5, g=50, b=120, marker=i), "label": f"Quorum Slide {i}"}
        for i in range(6)
    ]

    pdf_bytes, page_count = render_notes_pdf_bounded(huge_notes, "Distributed Systems", snapshots)
    assert page_count <= 8, f"Expected compaction ladder to cap at <= 8 pages, got {page_count}"
    assert page_count >= 3, f"Expected at least 3 pages, got {page_count}"

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        assert len(pdf.pages) == page_count
        first_page_text = pdf.pages[0].extract_text()
        assert "SkillSphere" in first_page_text
        assert "Advanced Distributed Systems" in first_page_text


def test_deduplicate_and_sample_frames_always_keeps_first_and_last():
    """Server-side frame sampling must ALWAYS retain the first and last frames."""
    # Generate 60 distinct frames
    frames = [
        {
            "bytes": _make_test_image_bytes(r=(i * 4) % 256, g=(i * 7) % 256, b=(i * 11) % 256, marker=i),
            "type": "screen",
            "frame_index": i,
        }
        for i in range(60)
    ]

    sampled_40 = deduplicate_and_sample_frames(frames, max_frames=40)
    assert len(sampled_40) == 40
    assert sampled_40[0]["frame_index"] == 0, "First frame MUST be retained"
    assert sampled_40[-1]["frame_index"] == 59, "Last frame MUST be retained"

    sampled_10 = deduplicate_and_sample_frames(frames, max_frames=10)
    assert len(sampled_10) == 10
    assert sampled_10[0]["frame_index"] == 0, "First frame MUST be retained in 10-frame cap"
    assert sampled_10[-1]["frame_index"] == 59, "Last frame MUST be retained in 10-frame cap"

    sampled_2 = deduplicate_and_sample_frames(frames, max_frames=2)
    assert len(sampled_2) == 2
    assert sampled_2[0]["frame_index"] == 0
    assert sampled_2[-1]["frame_index"] == 59


def test_group_slides_utility():
    """Consecutive slides with identical titles must be merged cleanly at item boundaries."""
    slides = [
        {"title": "Introduction", "notes": ["Bullet A"], "code": ["x = 1"]},
        {"title": "Introduction", "notes": ["Bullet B"], "code": ["y = 2"]},
        {"title": "Architecture", "notes": ["Bullet C"], "code": []},
        {"title": "Architecture", "notes": ["Bullet D"], "code": ["z = 3"]},
        {"title": "Summary", "notes": ["Bullet E"], "code": []},
    ]
    grouped = _group_slides(slides)
    assert len(grouped) == 3
    assert grouped[0]["title"] == "Introduction"
    assert grouped[0]["notes"] == ["Bullet A", "Bullet B"]
    assert grouped[0]["code"] == ["x = 1", "y = 2"]
    assert grouped[1]["title"] == "Architecture"
    assert grouped[1]["notes"] == ["Bullet C", "Bullet D"]
    assert grouped[2]["title"] == "Summary"


def test_truncate_code_utility():
    """Long code blocks are truncated safely with a recording/slides notice."""
    lines = ["line 1", "line 2", "line 3", "line 4", "line 5"]
    truncated = _truncate_code(lines, max_lines=3)
    assert len(truncated) == 4
    assert truncated[:3] == ["line 1", "line 2", "line 3"]
    assert truncated[3] == "# ... (see recording/slides)"


def test_build_study_plan_points_utility():
    """Study plan extracts un-covered topics, concepts, and revision items without filler text."""
    data = {
        "key_concepts": ["Generators", "Iterators"],
        "plan_vs_covered": [
            {"topic": "Basic generators", "status": "covered"},
            {"topic": "Async generators", "status": "not_covered"},
        ],
        "revision_questions": [{"question": "What does yield do?"}],
    }
    points = _build_study_plan_points(data, "Python")
    assert any("Generators" in p for p in points)
    assert any("Async generators" in p for p in points)
    assert any("revision questions" in p for p in points)
    assert not any("lorem ipsum" in p.lower() for p in points)
