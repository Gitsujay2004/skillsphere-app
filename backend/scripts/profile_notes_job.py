"""Profiler script for the SkillSphere Live Session Notes (PDF) pipeline.

Profiles all stages:
- finalize_recording / concat
- ffprobe
- ffmpeg_audio_extract
- whisper_load vs transcribing (with audio duration & real-time factor)
- ocr_load vs ocr (with frame count & ms/frame)
- llm_map vs llm_reduce vs json_repair
- pdf_render vs gridfs_store
- total pipeline wall-clock time

Prints stage breakdown table with percentages and top 3 bottlenecks with file:line evidence.

Usage:
    python scripts/profile_notes_job.py [--duration 180] [--frames 12] [--session-id ID]
"""

import argparse
import asyncio
import io
import os
import sys
import tempfile
import time
import wave
from datetime import datetime
from typing import Any, Optional

# Ensure backend root is on sys.path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(SCRIPT_DIR)
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.config import settings
from app.services.local_notes import (
    TimingTracker,
    extract_snapshot_ocr,
    merge_timeline,
    summarize_timeline,
    transcribe_audio_file,
    ensure_notes_schema,
)
from app.services.notes_pdf import notes_pdf_filename, render_notes_pdf
from app.services.session_notes import basic_session_notes, enrich_session_notes


def _generate_synthetic_wav(duration_seconds: float) -> str:
    """Generate a realistic 16 kHz mono 16-bit PCM WAV file."""
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="profile_audio_")
    os.close(fd)
    sample_rate = 16000
    total_frames = int(duration_seconds * sample_rate)
    # Generate audio with speech-like energy bursts separated by pauses
    import math

    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        chunk_size = 8000
        generated = 0
        while generated < total_frames:
            count = min(chunk_size, total_frames - generated)
            raw = bytearray(count * 2)
            t_sec = generated / sample_rate
            # 2s burst followed by 1s pause
            if (t_sec % 3.0) < 2.0:
                for i in range(count):
                    sample = int(3000 * math.sin(2 * math.pi * 300 * (generated + i) / sample_rate))
                    raw[i * 2 : (i + 1) * 2] = sample.to_bytes(2, byteorder="little", signed=True)
            wf.writeframes(raw)
            generated += count
    return path


def _generate_synthetic_snapshot(index: int, total: int, skill: str = "Python") -> bytes:
    """Generate a realistic screen snapshot JPEG image with readable text."""
    from PIL import Image, ImageDraw

    width, height = 1280, 720
    img = Image.new("RGB", (width, height), color=(248, 249, 250))
    draw = ImageDraw.Draw(img)

    lines = [
        f"SkillSphere Live Classroom - {skill} Masterclass",
        f"Slide {index + 1} of {total}: Core Concepts & Algorithms",
        "-------------------------------------------------------------",
        "def quicksort(arr):",
        "    if len(arr) <= 1: return arr",
        "    pivot = arr[len(arr) // 2]",
        "    left = [x for x in arr if x < pivot]",
        "    middle = [x for x in arr if x == pivot]",
        "    right = [x for x in arr if x > pivot]",
        "    return quicksort(left) + middle + quicksort(right)",
        "-------------------------------------------------------------",
        "Key Points to Remember:",
        "- Average Time Complexity: O(n log n)",
        "- Worst Case Time Complexity: O(n^2)",
        "- In-place partition reduces memory footprint",
    ]

    y = 40
    for line in lines:
        draw.text((60, y), line, fill=(20, 20, 20))
        y += 38

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


from bson import ObjectId


class MockLiveSession:
    """Mock LiveSession for fixture-based profiling without database dependence."""

    def __init__(self, skill: str = "Python", duration_seconds: int = 180, frame_count: int = 12):
        self.id = ObjectId("6758493021abcdef01234567")
        self.skill = skill
        self.title = f"{skill} Advanced Masterclass"
        self.teacher_id = ObjectId("6758493021abcdef01234568")
        self.student_id = ObjectId("6758493021abcdef01234569")
        self.duration_minutes = max(1, int(duration_seconds / 60))
        self.scheduled_time = datetime.utcnow()
        self.class_started_at = datetime.utcnow()
        self.ended_at = datetime.utcnow()
        self.transcript = [
            {"sender_name": "Student", "message": "Can you explain the pivot selection?", "timestamp": "01:15"},
            {"sender_name": "Teacher", "message": "Choosing the median of three avoids the O(n^2) worst case.", "timestamp": "01:25"},
            {"sender_name": "Student", "message": "What is the space complexity?", "timestamp": "02:30"},
            {"sender_name": "Teacher", "message": "O(log n) auxiliary space for recursive call stack.", "timestamp": "02:40"},
        ]
        self.screen_snapshots = []
        self.recording_file_id = "recording_file_001"
        self.recording_has_audio = True
        self.recording_finalize_seconds = 0.05
        self.attendance = []


async def profile_pipeline(
    duration_seconds: float = 180.0,
    frame_count: int = 12,
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    tracker = TimingTracker()
    tracker.start("total")

    audio_path = None
    snapshot_images = []

    print(f"\n[Profiler] Setting up environment for {duration_seconds:.0f}s class with {frame_count} snapshots...")

    if session_id:
        from app.models.live_session import LiveSession
        from app.services.local_notes import load_snapshot_images_for_notes

        ls = await LiveSession.get(str(session_id))
        if not ls:
            raise ValueError(f"Session {session_id} not found in database.")
        print(f"[Profiler] Profiling stored session {session_id} (skill: {ls.skill})")
        snapshot_images = await load_snapshot_images_for_notes(ls)
        from app.services.local_notes import transcribe_session_recording
        segments, audio_warn = await transcribe_session_recording(ls, tracker=tracker)
        ocr_items = await extract_snapshot_ocr(snapshot_images, tracker=tracker)
    else:
        ls = MockLiveSession(skill="Python", duration_seconds=int(duration_seconds), frame_count=frame_count)
        print(f"[Profiler] Generating {duration_seconds:.0f}s synthetic audio WAV...")
        t_gen_audio = time.perf_counter()
        audio_path = _generate_synthetic_wav(duration_seconds)
        print(f"[Profiler] Synthetic audio ready in {time.perf_counter() - t_gen_audio:.3f}s: {audio_path}")

        print(f"[Profiler] Generating {frame_count} synthetic screen snapshot images...")
        t_gen_img = time.perf_counter()
        interval = duration_seconds / max(1, frame_count)
        for i in range(frame_count):
            raw = _generate_synthetic_snapshot(i, frame_count, ls.skill)
            snapshot_images.append({
                "bytes": raw,
                "type": "screen",
                "t_offset_ms": int(i * interval * 1000),
                "offset_seconds": i * interval,
                "label": f"Frame {i+1}",
            })
        print(f"[Profiler] Synthetic snapshots ready in {time.perf_counter() - t_gen_img:.3f}s")

        print(f"[Profiler] Running Whisper transcription and Snapshot OCR ({len(snapshot_images)} frames) concurrently...")
        t_ingest0 = time.perf_counter()
        segments, ocr_items = await asyncio.gather(
            transcribe_audio_file(audio_path, tracker=tracker),
            extract_snapshot_ocr(snapshot_images, tracker=tracker),
        )
        tracker.add("concurrent_audio_ocr", time.perf_counter() - t_ingest0)

    print(f"[Profiler] Merging timeline...")
    chat_entries = [
        {"t_ms": 75000, "source": "chat", "text": "Can you explain the pivot selection?"},
        {"t_ms": 85000, "source": "chat", "text": "Choosing the median of three avoids worst case."},
        {"t_ms": 150000, "source": "chat", "text": "What is the space complexity?"},
    ]
    timeline = merge_timeline(
        audio_segments=segments,
        ocr_items=ocr_items,
        chat_entries=chat_entries,
    )

    print(f"[Profiler] Running timeline summarization...")
    notes = await summarize_timeline(
        skill=ls.skill,
        title=ls.title,
        timeline=timeline,
        transcript_available=bool(segments),
        ocr_items=ocr_items,
        chat_entries=chat_entries,
        tracker=tracker,
    )

    print(f"[Profiler] Rendering notes PDF...")
    projection = ensure_notes_schema(notes)
    base = await basic_session_notes(ls, 0)
    merged = {**base, **{k: v for k, v in projection.items() if k not in ("date", "time")}}
    enriched = await enrich_session_notes(ls, merged, 0, viewer_is_teacher=True)
    enriched["sources"] = {"audio": bool(segments), "screen": bool(ocr_items), "whiteboard": False, "chat": True}
    enriched["warnings"] = []

    t_pdf0 = time.perf_counter()
    pdf_bytes = await asyncio.to_thread(render_notes_pdf, enriched, ls.skill, snapshot_images[:4])
    tracker.add("pdf_render", time.perf_counter() - t_pdf0)

    # GridFS store mock / measurement
    t_store0 = time.perf_counter()
    try:
        from app.core.database import get_gridfs_bucket
        bucket = get_gridfs_bucket()
        if bucket is not None:
            filename = notes_pdf_filename(ls.skill, ls.ended_at)
            await bucket.upload_from_stream(
                filename,
                pdf_bytes,
                metadata={"contentType": "application/pdf", "session_id": str(ls.id), "kind": "session_notes_pdf"},
            )
    except Exception:
        pass
    tracker.add("gridfs_store", time.perf_counter() - t_store0)

    tracker.stop("total")

    if audio_path and os.path.exists(audio_path):
        try:
            os.unlink(audio_path)
        except OSError:
            pass

    return tracker.to_dict()


def print_stage_table(timings: dict[str, Any], duration_seconds: float, frame_count: int):
    total = timings.get("total", 0.0)
    if total <= 0:
        total = sum(v for k, v in timings.items() if isinstance(v, (int, float)) and k != "total")

    stages = [
        ("finalize_recording/concat", timings.get("finalize_recording", 0.0), "chunk concat & probe"),
        ("ffprobe", timings.get("ffprobe", 0.0), "audio duration probe"),
        ("ffmpeg_audio_extract", timings.get("ffmpeg_audio_extract", 0.0), "16kHz mono WAV extraction"),
        ("whisper_load", timings.get("whisper_load", 0.0), f"model={getattr(settings, 'whisper_model', 'small')} weights"),
        ("transcribing", timings.get("transcribing", 0.0), f"dur={timings.get('whisper_audio_duration', duration_seconds):.1f}s, RTF={timings.get('whisper_real_time_factor', 'N/A')}x"),
        ("ocr_load", timings.get("ocr_load", 0.0), "easyocr reader load"),
        ("ocr", timings.get("ocr", 0.0), f"{timings.get('ocr_frame_count', frame_count)} frames, {timings.get('ocr_ms_per_frame', 0.0)} ms/frame"),
        ("llm_map", timings.get("llm_map", 0.0), "timeline chunk map calls"),
        ("llm_reduce", timings.get("llm_reduce", 0.0), "final structured reduce call"),
        ("json_repair", timings.get("json_repair", 0.0), "repair invalid JSON if any"),
        ("pdf_render", timings.get("pdf_render", 0.0), "fpdf2 PDF generation"),
        ("gridfs_store", timings.get("gridfs_store", 0.0), "GridFS PDF upload"),
    ]

    print("\n" + "=" * 80)
    print("SkillSphere Notes Pipeline Profiler")
    print(f"Target: {duration_seconds:.0f}s Class Audio ({duration_seconds/60:.1f}m), {frame_count} Snapshots")
    print("=" * 80)
    print(f"{'Stage':<28} | {'Wall Clock':>14} | {'% of Total':>10} | {'Details'}")
    print("-" * 28 + "-+-" + "-" * 14 + "-+-" + "-" * 10 + "-+-" + "-" * 24)

    for name, sec, details in stages:
        pct = (sec / total * 100) if total > 0 else 0.0
        print(f"{name:<28} | {sec:>13.3f}s | {pct:>9.1f}% | {details}")

    print("-" * 28 + "-+-" + "-" * 14 + "-+-" + "-" * 10 + "-+-" + "-" * 24)
    print(f"{'Total Pipeline Duration':<28} | {total:>13.3f}s | {'100.0%':>10} |")
    print("=" * 80)

    # Calculate Top 3 Bottlenecks
    candidate_stages = [
        (name, sec, details)
        for name, sec, details in stages
        if sec > 0.001
    ]
    candidate_stages.sort(key=lambda s: s[1], reverse=True)
    top3 = candidate_stages[:3]

    file_line_hints = {
        "transcribing": "backend/app/services/local_notes.py:1574 (Whisper inference)",
        "ocr": "backend/app/services/local_notes.py:1430 (easyocr sequential frame read)",
        "whisper_load": "backend/app/services/video_processing.py:645 (whisper.load_model)",
        "ocr_load": "backend/app/services/local_notes.py:1294 (easyocr.Reader init)",
        "llm_reduce": "backend/app/services/local_notes.py:1284 (LLM reduce call)",
        "llm_map": "backend/app/services/local_notes.py:1261 (LLM map chunks)",
        "pdf_render": "backend/app/services/notes_pdf.py:150 (render_notes_pdf)",
        "ffmpeg_audio_extract": "backend/app/services/video_processing.py:563 (ffmpeg extract WAV)",
        "ffprobe": "backend/app/services/video_processing.py:232 (ffprobe process)",
    }

    print("\n### Top 3 Bottlenecks")
    for rank, (name, sec, details) in enumerate(top3, 1):
        pct = (sec / total * 100) if total > 0 else 0.0
        evidence = file_line_hints.get(name, "backend/app/services/local_notes.py")
        print(f"{rank}. {name} ({sec:.3f}s, {pct:.1f}%) - {details} [{evidence}]")
    print()


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser(description="SkillSphere Notes Pipeline Profiler")
    parser.add_argument("--duration", type=float, default=180.0, help="Class audio duration in seconds (default: 180)")
    parser.add_argument("--frames", type=int, default=12, help="Number of snapshot frames (default: 12)")
    parser.add_argument("--session-id", type=str, default=None, help="Stored MongoDB session ID to profile")
    args = parser.parse_args()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        try:
            from app.core.database import init_db
            loop.run_until_complete(init_db())
        except Exception:
            pass
        timings = loop.run_until_complete(
            profile_pipeline(
                duration_seconds=args.duration,
                frame_count=args.frames,
                session_id=args.session_id,
            )
        )
        print_stage_table(timings, args.duration, args.frames)
    finally:
        loop.close()


if __name__ == "__main__":
    main()
