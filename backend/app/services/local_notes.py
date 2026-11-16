"""Local, API-key-free "Generate Notes" pipeline.

Everything here runs on the machine that hosts the backend:

    AUDIO     -> local Whisper (timed segments)
    SCREEN    -> OCR (easyocr, fallback pytesseract) with near-duplicate removal
    WHITEBOARD-> OCR, or the literal note "Whiteboard was used" for hand drawings
    CHAT      -> the live-session chat / transcript
    SUMMARIZE -> Ollama map-reduce (chunk -> bullets -> final structured JSON)

The final JSON matches the notes structure rendered into the PDF:

    {
      "topic_summary": str,            # 3-5 lines
      "key_concepts": [str],           # bullets grounded in the transcript
      "screen_share_content": [str],   # OCR bullets with [mm:ss] timestamps
      "whiteboard_content": str,       # OCR text or "Whiteboard was used"
      "questions_asked": [str],        # learner questions (chat/transcript)
      "practice_task": [str],          # only when explicitly mentioned
      "revision_points": [str],        # up to 5 short revision bullets
      "transcript_available": bool,
      "generated_by": "local",
      "model": str,
    }

Rule for the model: use ONLY the supplied material and never invent content.
Empty sections are returned empty and omitted by the PDF renderer.
"""

import asyncio
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings

logger = logging.getLogger(__name__)

TRANSCRIPT_CHUNK_CHARS = 1500
OCR_SIMILARITY_THRESHOLD = 0.82
MAX_SCREEN_BULLETS = 8
MAX_GALLERY_SCREENS = 6

# ──────────────────────────────────────────────────────────────────────
# OCR engine management
# ──────────────────────────────────────────────────────────────────────

_OCR_LOCK = threading.Lock()
_OCR_READY = False
_OCR_ENGINE_NAME: Optional[str] = None
_OCR_RUNNER = None  # callable(bytes) -> str


def _clean_ocr_text(raw: Any) -> str:
    """Collapse OCR output into clean, de-duplicated lines."""
    if not isinstance(raw, str):
        return ""
    out: list[str] = []
    for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        cleaned = re.sub(r"\s+", " ", line).strip()
        if len(cleaned) < 2:
            continue
        if out and out[-1].lower() == cleaned.lower():
            continue
        out.append(cleaned)
    return "\n".join(out)


def _normalize_for_compare(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _init_easyocr(langs: list[str]):
    import easyocr  # type: ignore
    import numpy as np
    from PIL import Image

    reader = easyocr.Reader(langs, gpu=False, verbose=False)

    def _run(raw_bytes: bytes) -> str:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            array = np.array(img.convert("RGB"))
        results = reader.readtext(array, detail=0, paragraph=True)
        return "\n".join(str(r) for r in results)

    return _run


def _init_pytesseract(langs: list[str]):
    import pytesseract  # type: ignore
    from PIL import Image

    # easyocr needs no binary; pytesseract does. Locate it before committing.
    candidate = shutil.which("tesseract")
    if not candidate:
        for path in (
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ):
            import os

            if os.path.isfile(path):
                candidate = path
                break
    if not candidate:
        raise RuntimeError("Tesseract binary not found on PATH")
    pytesseract.pytesseract.tesseract_cmd = candidate
    lang = "+".join(langs) if langs else "eng"

    def _run(raw_bytes: bytes) -> str:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            return pytesseract.image_to_string(img, lang=lang)

    return _run


def _ensure_ocr_engine() -> Optional[str]:
    """Load the configured OCR engine once; return its name or None."""
    global _OCR_READY, _OCR_ENGINE_NAME, _OCR_RUNNER
    with _OCR_LOCK:
        if _OCR_READY:
            return _OCR_ENGINE_NAME
        _OCR_READY = True

        requested = (getattr(settings, "ocr_engine", "auto") or "auto").strip().lower()
        langs = [
            code.strip()
            for code in (getattr(settings, "ocr_languages", "en") or "en").split(",")
            if code.strip()
        ] or ["en"]

        order = ["easyocr", "pytesseract"] if requested in ("auto", "") else [requested]
        for engine in order:
            try:
                if engine == "easyocr":
                    _OCR_RUNNER = _init_easyocr(langs)
                elif engine == "pytesseract":
                    _OCR_RUNNER = _init_pytesseract(langs)
                else:
                    logger.warning("[notes][ocr] Unknown OCR_ENGINE %r; ignoring", engine)
                    continue
                _OCR_ENGINE_NAME = engine
                logger.info("[notes][ocr] Using OCR engine: %s (langs=%s)", engine, langs)
                return _OCR_ENGINE_NAME
            except ImportError as exc:
                logger.warning("[notes][ocr] %s not installed: %s", engine, exc)
            except Exception as exc:  # engine init/download failure
                logger.warning("[notes][ocr] %s unavailable: %s", engine, exc)

        logger.warning(
            "[notes][ocr] No OCR engine available. Install one to extract screen text:\n"
            "  pip install easyocr        (pure pip, no system binary; downloads models on first use)\n"
            "  or install the Tesseract-OCR Windows binary and 'pip install pytesseract'."
        )
        return None


def extract_text_from_image(image_bytes: bytes) -> str:
    """OCR a single image (blocking). Returns "" when OCR is unavailable."""
    if not image_bytes:
        return ""
    if _ensure_ocr_engine() is None or _OCR_RUNNER is None:
        return ""
    try:
        return _clean_ocr_text(_OCR_RUNNER(image_bytes))
    except Exception as exc:
        logger.warning("[notes][ocr] Failed to OCR an image: %s", exc)
        return ""


def dedupe_ocr_items(items: list[dict], threshold: float = OCR_SIMILARITY_THRESHOLD) -> list[dict]:
    """Drop near-duplicate OCR results so the same slide is not listed twice."""
    kept: list[dict] = []
    kept_norms: list[str] = []
    for item in items or []:
        text = (item.get("text") or "").strip()
        if not text:
            continue
        norm = _normalize_for_compare(text)
        if not norm:
            continue
        duplicate = False
        for other in kept_norms:
            if not other:
                continue
            if norm == other or SequenceMatcher(None, norm, other).ratio() >= threshold:
                duplicate = True
                break
        if duplicate:
            continue
        kept.append(dict(item))
        kept_norms.append(norm)
    return kept


# ──────────────────────────────────────────────────────────────────────
# Snapshot text extraction & gallery selection
# ──────────────────────────────────────────────────────────────────────

async def extract_snapshot_text(snapshot_images: list[dict]) -> dict:
    """OCR every snapshot, split screen vs whiteboard, and de-duplicate.

    Returns ``{"screen_items", "whiteboard_text", "whiteboard_used", "images"}``
    where each ``screen_items`` entry carries its ``[mm:ss]`` offset and the
    matching ``image`` dict for the PDF gallery.
    """
    screen_items: list[dict] = []
    whiteboard_texts: list[str] = []
    whiteboard_used = False
    enriched: list[dict] = []

    for img in snapshot_images or []:
        raw_bytes = img.get("bytes") or b""
        img_type = img.get("type") or "screen"
        text = ""
        if raw_bytes:
            try:
                text = await asyncio.to_thread(extract_text_from_image, raw_bytes)
            except Exception as exc:
                logger.warning("[notes][ocr] Snapshot OCR failed: %s", exc)
                text = ""
        enriched_img = {**img, "ocr_text": text}
        enriched.append(enriched_img)

        if img_type == "whiteboard":
            whiteboard_used = True
            if text:
                whiteboard_texts.append(text)
        elif text:
            screen_items.append({
                "text": text,
                "captured_at": img.get("captured_at") or "",
                "offset_seconds": img.get("offset_seconds"),
                "label": img.get("label") or "",
                "image": enriched_img,
            })

    screen_items = dedupe_ocr_items(screen_items)

    whiteboard_lines: list[str] = []
    seen = set()
    for block in whiteboard_texts:
        for line in block.split("\n"):
            key = line.strip().lower()
            if key and key not in seen:
                seen.add(key)
                whiteboard_lines.append(line.strip())

    return {
        "screen_items": screen_items,
        "whiteboard_text": "\n".join(whiteboard_lines),
        "whiteboard_used": whiteboard_used,
        "images": enriched,
    }


def _evenly_spaced(items: list[dict], count: int) -> list[dict]:
    if count <= 0 or not items:
        return []
    if len(items) <= count:
        return list(items)
    step = len(items) / count
    picked = []
    for i in range(count):
        picked.append(items[min(len(items) - 1, int(i * step))])
    return picked


def select_gallery_images(images: list[dict], screen_items: list[dict], max_screens: int = MAX_GALLERY_SCREENS) -> list[dict]:
    """Pick the most distinct screen snapshots plus one whiteboard image."""
    screen_imgs = [i for i in (images or []) if (i.get("type") or "screen") != "whiteboard"]
    board_imgs = [i for i in (images or []) if (i.get("type") or "screen") == "whiteboard"]

    if screen_items:
        distinct = [it.get("image") for it in screen_items if it.get("image")]
    else:
        distinct = _evenly_spaced(screen_imgs, max_screens)

    selected = distinct[:max_screens]
    if board_imgs:
        selected = selected + board_imgs[:1]
    return selected


# ──────────────────────────────────────────────────────────────────────
# Timestamp / text helpers
# ──────────────────────────────────────────────────────────────────────

def format_offset(seconds: Any) -> str:
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if total < 0:
        return ""
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def build_screen_bullets(screen_items: list[dict], limit: int = MAX_SCREEN_BULLETS) -> list[str]:
    """Build ``[mm:ss] text`` bullets directly from OCR results."""
    bullets: list[str] = []
    for item in screen_items or []:
        text = (item.get("text") or "").strip()
        if not text:
            continue
        stamp = ""
        if item.get("offset_seconds") is not None:
            stamp = format_offset(item.get("offset_seconds"))
        if not stamp and item.get("captured_at"):
            stamp = str(item.get("captured_at"))
        lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
        snippet = "; ".join(lines[:4])[:300]
        bullets.append(f"[{stamp}] {snippet}" if stamp else snippet)
        if len(bullets) >= limit:
            break
    return bullets


def _dedupe_lines(lines: list[str]) -> list[str]:
    seen = set()
    out = []
    for line in lines:
        cleaned = re.sub(r"\s+", " ", (line or "").strip())
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
    return out


def chunk_transcript_segments(segments: list[dict], max_chars: int = TRANSCRIPT_CHUNK_CHARS) -> list[dict]:
    """Group timed segments into ~``max_chars`` chunks (timestamps preserved)."""
    chunks: list[dict] = []
    cur_parts: list[str] = []
    cur_len = 0
    cur_start: Any = None
    cur_end: Any = None

    for seg in segments or []:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        stamp = format_offset(seg.get("start"))
        piece = f"[{stamp}] {text}" if stamp else text
        if cur_parts and cur_len + len(piece) + 1 > max_chars:
            chunks.append({"text": "\n".join(cur_parts), "start": cur_start, "end": cur_end})
            cur_parts, cur_len, cur_start, cur_end = [], 0, None, None
        if cur_start is None:
            cur_start = seg.get("start")
        cur_end = seg.get("end", seg.get("start"))
        cur_parts.append(piece)
        cur_len += len(piece) + 1

    if cur_parts:
        chunks.append({"text": "\n".join(cur_parts), "start": cur_start, "end": cur_end})
    return chunks


# ──────────────────────────────────────────────────────────────────────
# Ollama (map-reduce)
# ──────────────────────────────────────────────────────────────────────

def _ollama_generate(
    prompt: str,
    *,
    model: Optional[str] = None,
    timeout: Optional[int] = None,
    json_mode: bool = False,
) -> str:
    """Blocking single Ollama call. Isolated so tests can monkeypatch it."""
    import httpx

    base = (getattr(settings, "ollama_base_url", "") or "http://localhost:11434").rstrip("/")
    model = model or getattr(settings, "ollama_notes_model", "") or "llama3.2:3b"
    timeout = timeout or getattr(settings, "ollama_timeout_seconds", 240) or 240

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.2, "num_predict": 1200},
    }
    if json_mode:
        payload["format"] = "json"
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(f"{base}/api/generate", json=payload)
        resp.raise_for_status()
        data = resp.json()
    return (data.get("response") or "").strip()


async def _ollama(prompt: str, *, json_mode: bool = False) -> str:
    return await asyncio.to_thread(_ollama_generate, prompt, json_mode=json_mode)


_MAP_PROMPT = (
    "You summarize a live class transcript for study notes.\n"
    "Summarize ONLY the transcript segment below in 2-3 short bullet points.\n"
    "Use only information present in the segment. Never invent facts.\n"
    "Return only the bullet points, each on its own line starting with '- '.\n\n"
    "SEGMENT:\n{chunk}\n"
)

_REDUCE_INSTRUCTIONS = (
    "You are an expert educator writing structured study notes for a class.\n"
    "Use ONLY the material provided below. Never invent content, names, or numbers.\n"
    "If a section has no supporting material, return an empty list (or empty string\n"
    "for whiteboard_content).\n\n"
    "Return ONLY a valid JSON object (no markdown fences, no commentary) with EXACTLY\n"
    "these keys:\n"
    '  "topic_summary": string (3-5 lines describing what was actually taught),\n'
    '  "key_concepts": array of strings (concepts explained in the transcript),\n'
    '  "whiteboard_content": string (what was written on the whiteboard, else ""),\n'
    '  "questions_asked": array of strings (questions asked by the learner),\n'
    '  "practice_task": array of strings (practice/next steps ONLY if mentioned),\n'
    '  "revision_points": array of strings (up to 5 short revision bullets).\n'
)


def _parse_bullets(raw: str) -> list[str]:
    bullets: list[str] = []
    for line in (raw or "").splitlines():
        cleaned = line.strip().lstrip("-*•").strip()
        if cleaned:
            bullets.append(cleaned)
    return bullets


def _strip_json_fences(text: str) -> str:
    s = (text or "").strip()
    if s.startswith("```"):
        newline = s.find("\n")
        s = s[newline + 1:] if newline != -1 else ""
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
    return s.strip()


def _parse_notes_json(raw: str) -> Optional[dict]:
    cleaned = _strip_json_fences(raw)
    if not cleaned:
        return None
    try:
        data = json.loads(cleaned)
    except (ValueError, TypeError):
        start, end = cleaned.find("{"), cleaned.rfind("}")
        candidates = []
        if start != -1 and end > start:
            candidates.append(cleaned[start:end + 1])
        if start != -1:
            # Small models sometimes drop the final closing brace.
            candidates.append(cleaned[start:] + "}")
        data = None
        for candidate in candidates:
            try:
                data = json.loads(candidate)
                break
            except (ValueError, TypeError):
                continue
        if data is None:
            return None
    return data if isinstance(data, dict) else None


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        return _parse_bullets(value)
    return [str(value).strip()]


def _as_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(str(v).strip() for v in value if str(v).strip())
    return str(value).strip()


def _sentence_split(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text or "")
    return [p.strip() for p in parts if len(p.strip()) >= 15]


def _fallback_notes(
    *,
    skill: str,
    plan: str,
    transcript_segments: list[dict],
    screen_items: list[dict],
    whiteboard_text: str,
    whiteboard_used: bool,
    chat: list[dict],
) -> dict:
    """Deterministic notes built only from the supplied material (no LLM)."""
    transcript_text = " ".join((s.get("text") or "").strip() for s in transcript_segments or []).strip()
    sentences = _sentence_split(transcript_text)

    topic_bits: list[str] = []
    if plan:
        topic_bits.append(plan.strip())
    topic_bits.extend(sentences[:4])
    topic_summary = " ".join(topic_bits).strip()
    if not topic_summary:
        topic_summary = f"Session on {skill}." if skill else ""

    key_concepts = _dedupe_lines(sentences)[:8]
    if not key_concepts and plan:
        key_concepts = [plan.strip()]

    questions = [
        (m.get("message") or "").strip()
        for m in chat or []
        if (m.get("message") or "").strip().endswith("?")
    ]

    practice_keywords = ("practice", "homework", "assignment", "next time", "try to", "exercise")
    practice = [
        s for s in sentences
        if any(k in s.lower() for k in practice_keywords)
    ][:3]

    whiteboard_content = whiteboard_text.strip()
    if not whiteboard_content and whiteboard_used:
        whiteboard_content = "Whiteboard was used"

    return {
        "topic_summary": topic_summary,
        "key_concepts": key_concepts,
        "whiteboard_content": whiteboard_content,
        "questions_asked": _dedupe_lines(questions),
        "practice_task": practice,
        "revision_points": key_concepts[:5],
    }


def _build_reduce_prompt(
    *,
    skill: str,
    title: str,
    plan: str,
    summaries: list[str],
    screen_text: str,
    whiteboard_text: str,
    whiteboard_used: bool,
    chat: list[dict],
) -> str:
    chat_lines = []
    for m in chat or []:
        msg = (m.get("message") or "").strip()
        if msg:
            chat_lines.append(f"{(m.get('name') or 'Participant')}: {msg}")

    sections = [_REDUCE_INSTRUCTIONS]
    sections.append(f"SKILL: {skill or 'N/A'}")
    if title:
        sections.append(f"SESSION TITLE: {title}")
    sections.append("=== SESSION PLAN ===\n" + (plan.strip() or "(none)"))
    sections.append(
        "=== TRANSCRIPT SUMMARIES (per segment) ===\n"
        + ("\n".join(f"- {b}" for b in summaries) if summaries else "(no transcript)")
    )
    sections.append("=== SCREEN-SHARE OCR TEXT ===\n" + (screen_text or "(none)"))
    if whiteboard_text:
        sections.append("=== WHITEBOARD OCR TEXT ===\n" + whiteboard_text)
    elif whiteboard_used:
        sections.append("=== WHITEBOARD ===\n(hand-drawn; no legible text)")
    sections.append("=== CHAT / LEARNER MESSAGES ===\n" + ("\n".join(chat_lines) if chat_lines else "(none)"))
    sections.append("Return ONLY the JSON object now.")
    return "\n\n".join(sections)


async def summarize_session(
    *,
    skill: str,
    title: str = "",
    plan: str = "",
    transcript_segments: list[dict],
    screen_items: list[dict],
    whiteboard_text: str = "",
    whiteboard_used: bool = False,
    chat: list[dict],
) -> dict:
    """Map-reduce the session material into the structured notes JSON."""
    screen_text = "\n".join((it.get("text") or "") for it in screen_items or [])
    fallback = _fallback_notes(
        skill=skill,
        plan=plan,
        transcript_segments=transcript_segments,
        screen_items=screen_items,
        whiteboard_text=whiteboard_text,
        whiteboard_used=whiteboard_used,
        chat=chat,
    )

    # ── MAP: summarize each transcript chunk into bullets ──
    summaries: list[str] = []
    chunks = chunk_transcript_segments(transcript_segments)
    for idx, chunk in enumerate(chunks):
        try:
            raw = await _ollama(_MAP_PROMPT.format(chunk=chunk["text"]))
            summaries.extend(_parse_bullets(raw))
        except Exception as exc:
            logger.warning("[notes][summarize] map chunk %d failed: %s", idx, exc)

    # ── REDUCE: combine everything into the final JSON ──
    data: Optional[dict] = None
    prompt = _build_reduce_prompt(
        skill=skill,
        title=title,
        plan=plan,
        summaries=summaries,
        screen_text=screen_text,
        whiteboard_text=whiteboard_text,
        whiteboard_used=whiteboard_used,
        chat=chat,
    )
    for attempt in (1, 2):
        try:
            raw = await _ollama(prompt, json_mode=True)
        except Exception as exc:
            logger.warning("[notes][summarize] reduce attempt %d failed: %s", attempt, exc)
            break
        parsed = _parse_notes_json(raw)
        if parsed is not None:
            data = parsed
            break
        logger.warning("[notes][summarize] reduce attempt %d returned malformed JSON; retrying", attempt)
        prompt = prompt + "\n\nIMPORTANT: Output ONLY the JSON object, nothing else."

    if data is None:
        logger.warning("[notes][summarize] Ollama unavailable/malformed; using deterministic notes")
        notes = fallback
    else:
        notes = {
            "topic_summary": _as_str(data.get("topic_summary")) or fallback["topic_summary"],
            "key_concepts": _dedupe_lines(_as_list(data.get("key_concepts"))) or fallback["key_concepts"],
            "whiteboard_content": _as_str(data.get("whiteboard_content")) or fallback["whiteboard_content"],
            "questions_asked": _dedupe_lines(
                _as_list(data.get("questions_asked")) + fallback["questions_asked"]
            ),
            "practice_task": _as_list(data.get("practice_task")),
            "revision_points": _dedupe_lines(_as_list(data.get("revision_points")))[:5]
            or fallback["revision_points"],
        }

    # Grounded screen bullets (always timestamped from OCR).
    notes["screen_share_content"] = build_screen_bullets(screen_items)
    notes["transcript_available"] = bool(transcript_segments)
    notes["generated_by"] = "local"
    notes["model"] = getattr(settings, "ollama_notes_model", "") or ""
    return notes


# ══════════════════════════════════════════════════════════════════════
# Phase 3 — automatic background notes pipeline
# ══════════════════════════════════════════════════════════════════════

NOTES_STATUSES = ("not_started", "queued", "processing", "done", "failed")


class NotesTopic(BaseModel):
    title: str = ""
    timestamp: str = ""
    notes: list[str] = Field(default_factory=list)
    code: list[str] = Field(default_factory=list)


class NotesHint(BaseModel):
    question: str = ""
    hint: str = ""
    difficulty: str = "medium"


class NotesRevisionQuestion(BaseModel):
    question: str = ""
    hint: str = ""


class SessionNotesSchema(BaseModel):
    summary: str = ""
    key_concepts: list[str] = Field(default_factory=list)
    topics: list[NotesTopic] = Field(default_factory=list)
    formulas_or_code: list[str] = Field(default_factory=list)
    hints: list[NotesHint] = Field(default_factory=list)
    common_mistakes: list[str] = Field(default_factory=list)
    revision_questions: list[NotesRevisionQuestion] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)


_NOTES_JSON_SCHEMA = (
    "{\n"
    '  "summary": "string",\n'
    '  "key_concepts": ["string"],\n'
    '  "topics": [{"title": "string", "timestamp": "mm:ss", "notes": ["string"], "code": ["string"]}],\n'
    '  "formulas_or_code": ["string"],\n'
    '  "hints": [{"question": "string", "hint": "string", "difficulty": "easy|medium|hard"}],\n'
    '  "common_mistakes": ["string"],\n'
    '  "revision_questions": [{"question": "string", "hint": "string"}],\n'
    '  "next_steps": ["string"]\n'
    "}"
)

SYSTEM_PROMPT = (
    "You are SkillSphere's study-notes assistant. You convert one live class "
    "timeline into accurate study material.\n"
    "Rules:\n"
    "- Use ONLY facts present in the supplied class material. Never invent names, "
    "numbers, formulas, links, code, or examples.\n"
    "- Write the summary, notes, hints, and questions in the language used in class "
    "(Tamil, English, or a natural Tamil-English mix). Keep every section heading "
    "in English exactly as defined by the JSON schema.\n"
    "- Hints must guide the learner toward the answer WITHOUT revealing the full "
    "solution or the final answer.\n"
    "- Return ONLY one valid JSON object. No markdown, no code fences, no commentary.\n"
    "- If a section has no supporting material, return an empty list for it.\n"
    f"JSON schema:\n{_NOTES_JSON_SCHEMA}"
)

MAP_PROMPT = (
    "You are condensing one part of a live class transcript for later study notes.\n"
    "Summarize ONLY this segment in 2-4 factual bullet points. Preserve important "
    "terms, formulas, and code exactly. Do not invent anything.\n"
    "Return only bullet lines, each starting with '- '.\n\n"
    "Segment time range: {start} to {end}\n"
    "SEGMENT:\n{chunk}\n"
)

REDUCE_PROMPT = (
    f"{SYSTEM_PROMPT}\n\n"
    "Use ONLY the material below. Produce the final structured notes.\n\n"
    "=== CLASS INFO ===\n"
    "Skill: <<SKILL>>\n"
    "Title: <<TITLE>>\n"
    "Transcript available: <<TRANSCRIPT_AVAILABLE>>\n\n"
    "=== PER-SEGMENT SUMMARIES ===\n<<SUMMARIES>>\n\n"
    "=== TIME-ORDERED CLASS TIMELINE ===\n<<TIMELINE>>\n\n"
    "=== SCREEN / WHITEBOARD OCR ===\n<<OCR>>\n\n"
    "=== CLASSROOM CHAT ===\n<<CHAT>>\n\n"
    "Return ONLY the JSON object now."
)

JSON_REPAIR_PROMPT = (
    "The previous response was not valid JSON for the required schema.\n"
    "Return ONLY a corrected JSON object. Do not add commentary or markdown.\n\n"
    f"Required schema:\n{_NOTES_JSON_SCHEMA}\n\n"
    "Validation error:\n<<ERROR>>\n\n"
    "Previous response:\n<<BAD>>\n"
)

_WHISPER_HALLUCINATIONS = {
    "thank you",
    "thanks for watching",
    "thank you for watching",
    "please subscribe",
    "subscribe to my channel",
    "bye",
    "you",
    "the end",
}


def _validate_session_id(session_id: Any):
    from bson import ObjectId
    from bson.errors import InvalidId

    try:
        return ObjectId(str(session_id))
    except (InvalidId, TypeError, ValueError) as exc:
        raise ValueError("Invalid live session id") from exc


def _coerce_topics(value: Any, fallback_title: str = "") -> list[dict]:
    topics: list[dict] = []
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return topics
    for item in value:
        if isinstance(item, str):
            text = item.strip()
            if not text:
                continue
            topics.append({"title": text[:120], "timestamp": "", "notes": [], "code": []})
            continue
        if not isinstance(item, dict):
            continue
        notes = _dedupe_lines(_as_list(item.get("notes")))
        code = _dedupe_lines(_as_list(item.get("code")))
        title = _as_str(item.get("title")) or (notes[0][:80] if notes else fallback_title)
        if not (title or notes or code):
            continue
        topics.append(
            {
                "title": title[:160],
                "timestamp": _as_str(item.get("timestamp")),
                "notes": notes,
                "code": code,
            }
        )
    return topics


def _coerce_hints(value: Any) -> list[dict]:
    hints: list[dict] = []
    if not isinstance(value, list):
        return hints
    for item in value:
        if isinstance(item, str):
            q = item.strip()
            if q:
                hints.append({"question": q, "hint": "Review the relevant part of the class.", "difficulty": "medium"})
            continue
        if not isinstance(item, dict):
            continue
        question = _as_str(item.get("question"))
        hint = _as_str(item.get("hint"))
        difficulty = _as_str(item.get("difficulty")).lower() or "medium"
        if difficulty not in ("easy", "medium", "hard"):
            difficulty = "medium"
        if question:
            hints.append({"question": question, "hint": hint, "difficulty": difficulty})
    return hints


def _coerce_revision_questions(value: Any) -> list[dict]:
    questions: list[dict] = []
    if not isinstance(value, list):
        return questions
    for item in value:
        if isinstance(item, str):
            q = item.strip()
            if q:
                questions.append({"question": q, "hint": "Try answering from memory, then check your notes."})
            continue
        if not isinstance(item, dict):
            continue
        question = _as_str(item.get("question"))
        if question:
            questions.append({"question": question, "hint": _as_str(item.get("hint"))})
    return questions


def validate_notes_payload(data: Any) -> Optional[dict]:
    """Coerce LLM output into the strict notes schema (or return ``None``)."""
    if not isinstance(data, dict):
        return None

    raw_topics = data.get("topics")
    if raw_topics is None and isinstance(data.get("topic_summary"), str):
        raw_topics = []

    payload = {
        "summary": _as_str(data.get("summary") or data.get("topic_summary") or data.get("description")),
        "key_concepts": _dedupe_lines(_as_list(data.get("key_concepts") or data.get("important_points"))),
        "topics": _coerce_topics(raw_topics),
        "formulas_or_code": _dedupe_lines(_as_list(data.get("formulas_or_code"))),
        "hints": _coerce_hints(data.get("hints")),
        "common_mistakes": _dedupe_lines(_as_list(data.get("common_mistakes"))),
        "revision_questions": _coerce_revision_questions(data.get("revision_questions")),
        "next_steps": _dedupe_lines(
            _as_list(data.get("next_steps") or data.get("practice_task"))
        ),
    }
    try:
        return SessionNotesSchema.model_validate(payload).model_dump()
    except ValidationError:
        logger.warning("[notes] LLM payload failed schema validation", exc_info=True)
        return None


def ensure_notes_schema(notes: Any) -> dict:
    """Return notes in the Phase 3 schema while keeping legacy keys intact.

    Old sessions stored ``topic_summary`` / ``screen_share_content``. Those keys
    are retained so existing PDF/UI rendering still works, and equivalent Phase 3
    fields are derived for newer consumers.
    """
    if not isinstance(notes, dict):
        return {}
    result = dict(notes)
    has_phase3_shape = (
        isinstance(result.get("topics"), list)
        or any(
            isinstance(result.get(key), list)
            for key in ("formulas_or_code", "hints", "revision_questions", "next_steps")
        )
    )
    validated = validate_notes_payload(result) if has_phase3_shape else None

    if validated is None:
        summary = _as_str(result.get("summary") or result.get("topic_summary") or result.get("description"))
        key_concepts = _dedupe_lines(_as_list(result.get("key_concepts") or result.get("important_points")))
        legacy_notes = []
        legacy_notes.extend(_as_list(result.get("screen_share_content")))
        legacy_notes.extend(_as_list(result.get("whiteboard_content")))
        legacy_notes.extend(key_concepts)
        validated = {
            "summary": summary,
            "key_concepts": key_concepts,
            "topics": [
                {
                    "title": _as_str(result.get("title")) or _as_str(result.get("skill")) or "Class topics",
                    "timestamp": "",
                    "notes": _dedupe_lines(legacy_notes),
                    "code": [],
                }
            ]
            if legacy_notes
            else [],
            "formulas_or_code": _dedupe_lines(_as_list(result.get("formulas_or_code"))),
            "hints": _coerce_hints(result.get("hints")),
            "common_mistakes": _dedupe_lines(_as_list(result.get("common_mistakes"))),
            "revision_questions": _coerce_revision_questions(result.get("revision_questions")),
            "next_steps": _dedupe_lines(
                _as_list(result.get("next_steps") or result.get("practice_task"))
            ),
        }

    for key, value in validated.items():
        if not result.get(key):
            result[key] = value
    # Always keep legacy renderer fields populated for old and new sessions.
    if not result.get("topic_summary"):
        result["topic_summary"] = result.get("summary") or result.get("description") or ""
    if not result.get("screen_share_content"):
        result["screen_share_content"] = []
    if not result.get("whiteboard_content"):
        result["whiteboard_content"] = ""
    if not result.get("questions_asked"):
        result["questions_asked"] = []
    if not result.get("practice_task"):
        result["practice_task"] = result.get("next_steps") or []
    if not result.get("revision_points"):
        result["revision_points"] = (result.get("key_concepts") or [])[:5]
    return result


def _format_ms(t_ms: Any) -> str:
    try:
        value = max(0, int(float(t_ms)))
    except (TypeError, ValueError):
        return ""
    return format_offset(value / 1000.0)


def _timeline_to_text(timeline: list[dict], max_chars: Optional[int] = None) -> str:
    max_chars = max_chars or max(1000, int(getattr(settings, "notes_max_transcript_chars", 40000) or 40000))
    lines: list[str] = []
    used = 0
    for item in timeline or []:
        text = _as_str(item.get("text"))
        if not text:
            continue
        stamp = _format_ms(item.get("t_ms"))
        source = _as_str(item.get("source")) or "class"
        line = f"[{stamp}] {source}: {text}" if stamp else f"{source}: {text}"
        if used + len(line) + 1 > max_chars:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines)


def _chunk_timeline(timeline: list[dict]) -> list[dict]:
    max_chars = max(500, int(getattr(settings, "notes_map_chunk_chars", 6000) or 6000))
    chunks: list[dict] = []
    current: list[str] = []
    current_len = 0
    start_ms: Any = None
    end_ms: Any = None
    for item in timeline or []:
        text = _as_str(item.get("text"))
        if not text:
            continue
        stamp = _format_ms(item.get("t_ms"))
        piece = f"[{stamp}] {text}" if stamp else text
        if current and current_len + len(piece) + 1 > max_chars:
            chunks.append(
                {"text": "\n".join(current), "start": start_ms, "end": end_ms}
            )
            current, current_len, start_ms, end_ms = [], 0, None, None
        if start_ms is None:
            start_ms = item.get("t_ms")
        end_ms = item.get("t_ms")
        current.append(piece)
        current_len += len(piece) + 1
    if current:
        chunks.append({"text": "\n".join(current), "start": start_ms, "end": end_ms})
    return chunks


def _code_like(line: str) -> bool:
    lowered = line.lower()
    return any(
        token in line
        for token in ("=>", "def ", "class ", "{", "}", "&&", "||", "==", "!=")
    ) or any(
        kw in lowered
        for kw in ("import ", "print(", "console.log", "return ", "function ", "for (", "while (")
    )


def build_deterministic_notes(
    *,
    skill: str,
    title: str = "",
    timeline: list[dict],
) -> dict:
    """Schema-valid notes built only from the raw timeline (no LLM required)."""
    texts = [_as_str(item.get("text")) for item in timeline or [] if _as_str(item.get("text"))]
    audio_sentences = [
        _as_str(item.get("text"))
        for item in timeline or []
        if item.get("source") == "audio" and _as_str(item.get("text"))
    ]
    sentences: list[str] = []
    for text in audio_sentences:
        sentences.extend(_sentence_split(text))
    if not sentences:
        sentences = [t for t in texts if len(t) >= 10]

    summary_bits = (["Class: " + title] if title else []) + sentences[:4]
    summary = " ".join(summary_bits).strip()
    if not summary:
        summary = f"Session on {skill}." if skill else "Live class session."

    key_concepts = _dedupe_lines(sentences)[:10]
    if not key_concepts:
        key_concepts = _dedupe_lines(texts)[:10]

    topics: list[dict] = []
    groups = [timeline[i:i + max(1, (len(timeline) + 2) // 3)] for i in range(0, len(timeline), max(1, (len(timeline) + 2) // 3))] if timeline else []
    for idx, group in enumerate(groups):
        if not group:
            continue
        group_texts = [_as_str(g.get("text")) for g in group if _as_str(g.get("text"))]
        if not group_texts:
            continue
        first = group_texts[0]
        topic_title = " ".join(first.split()[:8])[:90] or f"Topic {idx + 1}"
        topics.append(
            {
                "title": topic_title,
                "timestamp": _format_ms(group[0].get("t_ms")),
                "notes": _dedupe_lines(group_texts)[:12],
                "code": [t for t in _dedupe_lines(group_texts) if _code_like(t)][:6],
            }
        )

    formulas_or_code = [t for t in _dedupe_lines(texts) if _code_like(t)][:12]

    hints = []
    revision_questions = []
    for concept in key_concepts[:5]:
        short = concept[:100]
        hints.append(
            {
                "question": f"How would you apply this in a new example: {short}",
                "hint": "Revisit the part of the class where this was introduced, then try the first small step yourself.",
                "difficulty": "medium",
            }
        )
        revision_questions.append(
            {
                "question": f"Can you explain in your own words: {short}",
                "hint": "Review the matching timeline entry and summarise it without looking.",
            }
        )

    practice_keywords = ("practice", "homework", "assignment", "next time", "try to", "exercise")
    next_steps = [
        s for s in sentences if any(k in s.lower() for k in practice_keywords)
    ][:5]

    return {
        "summary": summary,
        "key_concepts": key_concepts,
        "topics": topics,
        "formulas_or_code": formulas_or_code,
        "hints": hints,
        "common_mistakes": [],
        "revision_questions": revision_questions,
        "next_steps": next_steps,
    }


def _gemini_available() -> bool:
    key = (getattr(settings, "gemini_api_key", "") or "").strip()
    return bool(key) and key not in {
        "your_gemini_api_key_here",
        "CHANGE_ME",
        "REPLACE_ME",
    }


def _resolve_llm_providers() -> list[str]:
    requested = (getattr(settings, "notes_llm_provider", "auto") or "auto").strip().lower()
    if requested == "gemini":
        return ["gemini"] if _gemini_available() else []
    if requested == "ollama":
        return ["ollama"]
    providers: list[str] = []
    if _gemini_available():
        providers.append("gemini")
    providers.append("ollama")
    return providers


async def _call_gemini(prompt: str, *, temperature: float = 0.2) -> Optional[str]:
    from app.core.gemini import generate_with_fallback

    def _blocking() -> Optional[str]:
        response = generate_with_fallback(
            prompt,
            generation_config={"temperature": temperature, "max_output_tokens": 4096},
        )
        if response is None:
            return None
        text = getattr(response, "text", None)
        return text.strip() if isinstance(text, str) else None

    try:
        return await asyncio.to_thread(_blocking)
    except Exception as exc:
        logger.warning("[notes][llm] Gemini call failed: %s", exc)
        return None


async def _call_ollama(prompt: str, *, json_mode: bool = False) -> Optional[str]:
    try:
        return await asyncio.to_thread(_ollama_generate, prompt, json_mode=json_mode)
    except Exception as exc:
        logger.warning("[notes][llm] Ollama call failed: %s", exc)
        return None


async def _generate_with_provider(
    provider: str,
    prompt: str,
    *,
    json_mode: bool = False,
    temperature: float = 0.2,
) -> Optional[str]:
    if provider == "gemini":
        return await _call_gemini(prompt, temperature=temperature)
    if provider == "ollama":
        return await _call_ollama(prompt, json_mode=json_mode)
    return None


def _model_name_for(provider: str) -> str:
    if provider == "gemini":
        return getattr(settings, "gemini_model", "") or "gemini"
    if provider == "ollama":
        return getattr(settings, "ollama_notes_model", "") or "ollama"
    return "deterministic"


async def summarize_timeline(
    *,
    skill: str,
    title: str = "",
    timeline: list[dict],
    transcript_available: bool = False,
    ocr_items: Optional[list[dict]] = None,
    chat_entries: Optional[list[dict]] = None,
) -> dict:
    """Map-reduce the class timeline into strict structured notes.

    The job never fails because an LLM is missing: the deterministic fallback is
    always schema-valid and built only from the raw timeline.
    """
    fallback = build_deterministic_notes(skill=skill, title=title, timeline=timeline)
    providers = _resolve_llm_providers()
    if not timeline or not providers:
        fallback["generated_by"] = "fallback"
        fallback["model"] = "deterministic"
        return fallback

    chunks = _chunk_timeline(timeline)
    summaries: list[str] = []
    if len(chunks) > 1:
        for idx, chunk in enumerate(chunks):
            prompt = MAP_PROMPT.format(
                start=_format_ms(chunk.get("start")),
                end=_format_ms(chunk.get("end")),
                chunk=chunk.get("text") or "",
            )
            text = None
            for provider in providers:
                text = await _generate_with_provider(provider, prompt, temperature=0.15)
                if text:
                    break
            if text:
                summaries.extend(_parse_bullets(text))
            else:
                logger.warning("[notes][summarize] map chunk %d failed for all providers", idx)

    timeline_text = _timeline_to_text(timeline)
    ocr_text = "\n".join(_as_str(i.get("text")) for i in (ocr_items or [])[:80])
    chat_text = "\n".join(_as_str(i.get("text")) for i in (chat_entries or [])[:80])
    ok = False
    last_error = "LLM unavailable"
    for provider in providers:
        prompt = (
            REDUCE_PROMPT.replace("<<SKILL>>", skill or "N/A")
            .replace("<<TITLE>>", title or "(none)")
            .replace("<<TRANSCRIPT_AVAILABLE>>", str(bool(transcript_available)))
            .replace("<<SUMMARIES>>", "\n".join(f"- {s}" for s in summaries) if summaries else "(none)")
            .replace("<<TIMELINE>>", timeline_text)
            .replace("<<OCR>>", ocr_text or "(none)")
            .replace("<<CHAT>>", chat_text or "(none)")
        )
        raw = await _generate_with_provider(provider, prompt, json_mode=True, temperature=0.15)
        if not raw:
            last_error = f"{provider} returned no response"
            continue

        parsed = _parse_notes_json(raw)
        normalized = validate_notes_payload(parsed) if parsed else None
        if normalized is None:
            logger.info("[notes][summarize] %s returned invalid JSON; attempting one repair", provider)
            repair = (
                JSON_REPAIR_PROMPT.replace("<<ERROR>>", last_error)
                .replace("<<BAD>>", raw[:8000])
            )
            repaired_raw = await _generate_with_provider(
                provider, repair, json_mode=True, temperature=0.1
            )
            repaired = _parse_notes_json(repaired_raw) if repaired_raw else None
            normalized = validate_notes_payload(repaired) if repaired else None
            if normalized is None:
                last_error = f"{provider} returned invalid JSON after repair"
                continue

        merged = dict(normalized)
        for key in (
            "summary",
            "key_concepts",
            "topics",
            "formulas_or_code",
            "hints",
            "common_mistakes",
            "revision_questions",
            "next_steps",
        ):
            if not merged.get(key) and fallback.get(key):
                merged[key] = fallback[key]
        merged["generated_by"] = provider
        merged["model"] = _model_name_for(provider)
        ok = True
        return merged

    logger.warning("[notes][summarize] all LLM providers failed (%s); using deterministic notes", last_error)
    fallback["generated_by"] = "fallback"
    fallback["model"] = "deterministic"
    return fallback


# ── OCR (Phase 3: confidence-aware, timestamped, fuzzy-deduped) ─────

_OCR_DETAIL_LOCK = threading.Lock()
_OCR_DETAIL_READY = False
_OCR_DETAIL_RUNNER = None


def _init_easyocr_detail(langs: list[str]):
    import easyocr  # type: ignore
    import numpy as np
    from PIL import Image

    reader = easyocr.Reader(langs, gpu=False, verbose=False)

    def _run(raw_bytes: bytes) -> list[dict]:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            array = np.array(img.convert("RGB"))
        results = reader.readtext(array, detail=1, paragraph=False)
        lines: list[dict] = []
        for result in results:
            if not isinstance(result, (list, tuple)) or len(result) < 3:
                continue
            text = re.sub(r"\s+", " ", str(result[1] or "")).strip()
            try:
                confidence = float(result[2])
            except (TypeError, ValueError):
                confidence = 0.0
            if len(text) >= 2:
                lines.append({"text": text, "confidence": confidence})
        return lines

    return _run


def _ensure_ocr_detail_engine() -> bool:
    global _OCR_DETAIL_READY, _OCR_DETAIL_RUNNER
    with _OCR_DETAIL_LOCK:
        if _OCR_DETAIL_READY:
            return _OCR_DETAIL_RUNNER is not None
        _OCR_DETAIL_READY = True
        requested = (getattr(settings, "ocr_engine", "auto") or "auto").strip().lower()
        if requested not in ("auto", "easyocr"):
            return False
        langs = [
            code.strip()
            for code in (getattr(settings, "ocr_languages", "en") or "en").split(",")
            if code.strip()
        ] or ["en"]
        try:
            _OCR_DETAIL_RUNNER = _init_easyocr_detail(langs)
            logger.info("[notes][ocr] Detail OCR engine ready (easyocr, langs=%s)", langs)
            return True
        except Exception as exc:
            logger.warning("[notes][ocr] Detail easyocr unavailable: %s", exc)
            _OCR_DETAIL_RUNNER = None
            return False


def extract_ocr_lines(image_bytes: bytes) -> list[dict]:
    """OCR one image, returning ``{"text", "confidence"}`` lines (blocking)."""
    if not image_bytes:
        return []
    if _ensure_ocr_detail_engine() and _OCR_DETAIL_RUNNER is not None:
        try:
            return _OCR_DETAIL_RUNNER(image_bytes)
        except Exception as exc:
            logger.warning("[notes][ocr] Detail OCR failed: %s", exc)
    text = extract_text_from_image(image_bytes)
    return [{"text": line, "confidence": 1.0} for line in text.splitlines() if line.strip()]


async def extract_snapshot_ocr(
    snapshot_images: list[dict],
    min_confidence: Optional[float] = None,
) -> list[dict]:
    """OCR screen + whiteboard snapshots, drop low confidence, fuzzy-dedupe."""
    threshold = (
        float(min_confidence)
        if min_confidence is not None
        else float(getattr(settings, "notes_ocr_min_confidence", 0.35) or 0.35)
    )
    items: list[dict] = []
    for img in snapshot_images or []:
        raw = img.get("bytes") or b""
        if not raw:
            continue
        try:
            lines = await asyncio.to_thread(extract_ocr_lines, raw)
        except Exception as exc:
            logger.warning("[notes][ocr] Snapshot OCR failed: %s", exc)
            continue
        source = "whiteboard" if (img.get("type") or "screen") == "whiteboard" else "screen"
        t_ms = img.get("t_offset_ms")
        if t_ms is None and isinstance(img.get("offset_seconds"), (int, float)):
            t_ms = int(float(img["offset_seconds"]) * 1000)
        for line in lines:
            text = _as_str(line.get("text"))
            try:
                confidence = float(line.get("confidence", 1.0))
            except (TypeError, ValueError):
                confidence = 1.0
            if len(text) < 2 or confidence < threshold:
                continue
            items.append(
                {
                    "t_ms": int(t_ms or 0),
                    "source": source,
                    "text": text,
                    "confidence": confidence,
                }
            )

    items.sort(key=lambda i: i.get("t_ms") or 0)
    kept: list[dict] = []
    kept_norms: list[str] = []
    for item in items:
        norm = _normalize_for_compare(item["text"])
        if not norm:
            continue
        duplicate = False
        for other in kept_norms:
            if norm == other or SequenceMatcher(None, norm, other).ratio() >= OCR_SIMILARITY_THRESHOLD:
                duplicate = True
                break
        if duplicate:
            continue
        kept.append(item)
        kept_norms.append(norm)

    cap = max(1, int(getattr(settings, "notes_max_ocr_items", 120) or 120))
    return kept[:cap]


# ── Audio (Phase 3 Whisper: singleton, filtering, chunking) ─────────

def _probe_audio_duration_seconds(path: str) -> Optional[float]:
    try:
        from app.services import video_processing

        ffprobe = video_processing._find_ffprobe()  # noqa: SLF001 - reuse Phase 2 helper
    except Exception:
        return None

    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    try:
        process = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=max(1, int(getattr(settings, "ffprobe_timeout_seconds", 20) or 20)),
            shell=False,
        )
        if process.returncode != 0:
            return None
        return float((process.stdout or b"").decode("utf-8", errors="ignore").strip())
    except Exception:
        return None


def _extract_audio_chunk(path: str, start: float, duration: float) -> str:
    from app.services import video_processing

    ffmpeg = video_processing._find_ffmpeg()  # noqa: SLF001 - reuse Phase 2 helper
    fd, out_path = tempfile.mkstemp(suffix=".wav", prefix="skillsphere_notes_chunk_")
    os.close(fd)
    cmd = [
        ffmpeg,
        "-y",
        "-ss",
        f"{max(0.0, start):.3f}",
        "-t",
        f"{max(0.1, duration):.3f}",
        "-i",
        path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        out_path,
    ]
    try:
        process = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=max(1, int(getattr(settings, "ffmpeg_timeout_seconds", 120) or 120)),
            shell=False,
        )
        if process.returncode != 0 or not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
            raise RuntimeError("ffmpeg chunk extraction produced no audio")
        return out_path
    except Exception:
        try:
            if os.path.exists(out_path):
                os.unlink(out_path)
        except OSError:
            pass
        raise


def _transcribe_blocking(audio_path: str) -> dict:
    """Blocking Whisper transcription with Phase 3 options."""
    from app.services import video_processing

    model_name = getattr(settings, "whisper_model", "small") or "small"
    model = video_processing.get_whisper_model(model_name)
    result = model.transcribe(
        audio_path,
        language=None,
        task="transcribe",
        condition_on_previous_text=False,
        verbose=False,
        temperature=0.0,
        word_timestamps=False,
    )
    return result if isinstance(result, dict) else {}


def _filter_whisper_segments(raw_segments: list[dict], offset_seconds: float = 0.0) -> list[dict]:
    threshold = float(getattr(settings, "notes_whisper_no_speech_threshold", 0.6) or 0.6)
    filtered: list[dict] = []
    seen_norms: set[str] = set()
    previous_norm: Optional[str] = None
    for seg in raw_segments or []:
        if not isinstance(seg, dict):
            continue
        text = re.sub(r"\s+", " ", str(seg.get("text") or "")).strip()
        if len(text) < 2:
            continue
        try:
            no_speech = float(seg.get("no_speech_prob"))
        except (TypeError, ValueError):
            no_speech = 0.0
        if no_speech > threshold:
            continue
        try:
            avg_logprob = float(seg.get("avg_logprob"))
        except (TypeError, ValueError):
            avg_logprob = 0.0
        if avg_logprob and avg_logprob < -1.2:
            continue
        normalized = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
        if not normalized:
            continue
        if text.strip(" .!?,").lower() in _WHISPER_HALLUCINATIONS:
            continue
        if normalized == previous_norm:
            continue
        if len(normalized) >= 12 and normalized in seen_norms:
            continue
        seen_norms.add(normalized)
        previous_norm = normalized
        try:
            start = float(seg.get("start") or 0.0) + offset_seconds
            end = float(seg.get("end") or seg.get("start") or 0.0) + offset_seconds
        except (TypeError, ValueError):
            start, end = offset_seconds, offset_seconds
        filtered.append({"start": start, "end": end, "text": text})
    return filtered


async def transcribe_audio_file(audio_path: str) -> list[dict]:
    """Transcribe a 16 kHz mono WAV, chunking long audio and filtering noise."""
    duration = await asyncio.to_thread(_probe_audio_duration_seconds, audio_path)
    chunk_seconds = max(60, int(getattr(settings, "notes_whisper_chunk_seconds", 600) or 600))

    if not duration or duration <= chunk_seconds:
        result = await asyncio.to_thread(_transcribe_blocking, audio_path)
        return _filter_whisper_segments(result.get("segments") or [])

    segments: list[dict] = []
    start = 0.0
    while start < duration:
        length = min(float(chunk_seconds), duration - start)
        chunk_path = None
        try:
            chunk_path = await asyncio.to_thread(_extract_audio_chunk, audio_path, start, length)
            result = await asyncio.to_thread(_transcribe_blocking, chunk_path)
            segments.extend(_filter_whisper_segments(result.get("segments") or [], offset_seconds=start))
        except Exception as exc:
            logger.warning("[notes][whisper] chunk at %.1fs failed: %s", start, exc)
        finally:
            if chunk_path:
                try:
                    os.unlink(chunk_path)
                except OSError:
                    pass
        start += length
    if not segments:
        # Last-resort whole-file transcription (some containers fail to seek).
        result = await asyncio.to_thread(_transcribe_blocking, audio_path)
        segments = _filter_whisper_segments(result.get("segments") or [])
    return segments


async def transcribe_session_recording(ls: Any) -> tuple[list[dict], Optional[str]]:
    """Return ``(segments, warning)``; a warning explains why audio was skipped."""
    if not getattr(ls, "recording_file_id", None):
        return [], "No recording was captured for this session, so audio notes were skipped."
    if getattr(ls, "recording_has_audio", None) is False:
        return [], "The recording has no audio track, so the transcript was skipped."

    from app.services import video_processing

    video_path = audio_path = None
    try:
        video_path = await video_processing.download_recording_to_temp(str(ls.id))
        audio_path = await video_processing.extract_audio_from_video(video_path)
        segments = await transcribe_audio_file(audio_path)
        if not segments:
            return [], "The transcript was empty after removing silence and hallucinated segments."
        return segments, None
    except Exception as exc:
        logger.warning("[notes][whisper] transcription unavailable for %s: %s", getattr(ls, "id", "?"), exc)
        return [], f"Audio transcription was unavailable: {exc}"
    finally:
        for path in (audio_path, video_path):
            if path:
                try:
                    await video_processing.cleanup_temp_file(path)
                except Exception:
                    pass


# ── Timeline assembly ───────────────────────────────────────────────

def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def _class_start(ls: Any) -> Optional[datetime]:
    started = getattr(ls, "class_started_at", None)
    if isinstance(started, datetime):
        return _naive_utc(started)
    joins = [
        _naive_utc(a.get("join_time"))
        for a in (getattr(ls, "attendance", None) or [])
        if isinstance(a.get("join_time"), datetime)
    ]
    if joins:
        return min(joins)
    scheduled = getattr(ls, "scheduled_time", None)
    if isinstance(scheduled, datetime):
        return _naive_utc(scheduled)
    return None


def _timestamp_to_ms(ls: Any, value: Any) -> int:
    start = _class_start(ls)
    moment: Optional[datetime] = None
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str):
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            moment = None
    elif isinstance(value, (int, float)):
        return max(0, int(float(value)))
    if moment is None or start is None:
        return 0
    moment = _naive_utc(moment)
    return max(0, int((moment - start).total_seconds() * 1000))


def _chat_timeline_entries(ls: Any) -> list[dict]:
    cap = max(1, int(getattr(settings, "notes_max_chat_items", 300) or 300))
    entries: list[dict] = []
    for item in getattr(ls, "transcript", None) or []:
        if not isinstance(item, dict):
            continue
        message = _as_str(item.get("message"))
        if not message:
            continue
        name = _as_str(item.get("name")) or "Participant"
        entries.append(
            {
                "t_ms": _timestamp_to_ms(ls, item.get("timestamp")),
                "source": "chat",
                "text": f"{name}: {message}",
            }
        )
    return entries[:cap]


def merge_timeline(
    *,
    audio_segments: list[dict],
    ocr_items: list[dict],
    chat_entries: list[dict],
) -> list[dict]:
    timeline: list[dict] = []
    for seg in audio_segments or []:
        text = _as_str(seg.get("text"))
        if not text:
            continue
        timeline.append(
            {
                "t_ms": max(0, int(float(seg.get("start") or 0) * 1000)),
                "source": "audio",
                "text": text,
            }
        )
    for item in ocr_items or []:
        text = _as_str(item.get("text"))
        if not text:
            continue
        timeline.append(
            {
                "t_ms": max(0, int(item.get("t_ms") or 0)),
                "source": "whiteboard" if item.get("source") == "whiteboard" else "screen",
                "text": text,
            }
        )
    for item in chat_entries or []:
        text = _as_str(item.get("text"))
        if not text:
            continue
        timeline.append(
            {
                "t_ms": max(0, int(item.get("t_ms") or 0)),
                "source": "chat",
                "text": text,
            }
        )
    timeline.sort(key=lambda item: (item.get("t_ms") or 0, item.get("source") or ""))
    cap = max(1, int(getattr(settings, "notes_max_timeline_items", 800) or 800))
    return timeline[:cap]


async def _read_gridfs_bytes_by_id(file_id: Any) -> bytes:
    from bson import ObjectId
    from bson.errors import InvalidId
    from app.core.database import get_gridfs_bucket

    try:
        oid = ObjectId(str(file_id))
    except (InvalidId, TypeError, ValueError):
        return b""
    bucket = get_gridfs_bucket()
    if bucket is None:
        return b""
    try:
        stream = await bucket.open_download_stream(oid)
    except Exception:
        return b""
    chunks: list[bytes] = []
    try:
        while True:
            chunk = await stream.read(256 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
    except Exception:
        return b""
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    return b"".join(chunks)


async def load_snapshot_images_for_notes(ls: Any) -> list[dict]:
    images: list[dict] = []
    snapshots = sorted(
        getattr(ls, "screen_snapshots", None) or [],
        key=lambda s: (
            s.get("t_offset_ms")
            if isinstance(s.get("t_offset_ms"), (int, float))
            else s.get("offset_seconds")
            if isinstance(s.get("offset_seconds"), (int, float))
            else 10**9
        ),
    )
    for snap in snapshots:
        if not isinstance(snap, dict):
            continue
        file_id = snap.get("file_id")
        if not file_id:
            continue
        raw = await _read_gridfs_bytes_by_id(file_id)
        if not raw:
            continue
        t_ms = snap.get("t_offset_ms")
        if t_ms is None and isinstance(snap.get("offset_seconds"), (int, float)):
            t_ms = int(float(snap["offset_seconds"]) * 1000)
        images.append(
            {
                "bytes": raw,
                "type": snap.get("type") or "screen",
                "t_offset_ms": t_ms,
                "offset_seconds": snap.get("offset_seconds"),
                "label": snap.get("label") or "",
            }
        )
    return images


async def _set_notes_stage(session_id: Any, stage: str) -> None:
    try:
        from app.models.live_session import LiveSession

        oid = _validate_session_id(session_id)
        await LiveSession.get_motor_collection().update_one(
            {"_id": oid, "notes_status": "processing"},
            {"$set": {"notes_stage": stage, "updated_at": datetime.utcnow()}},
        )
    except Exception:
        logger.debug("[notes] could not update stage %s", stage, exc_info=True)


async def build_notes_for_session(ls: Any) -> tuple[dict, dict, list[str]]:
    """Extract every source and merge into final notes. Never raises for one source."""
    warnings: list[str] = []
    sources = {"audio": False, "screen": False, "whiteboard": False, "chat": False}

    await _set_notes_stage(getattr(ls, "id", None), "transcribing")
    transcript_segments, audio_warning = await transcribe_session_recording(ls)
    if audio_warning:
        warnings.append(audio_warning)
    sources["audio"] = bool(transcript_segments)

    await _set_notes_stage(getattr(ls, "id", None), "ocr")
    ocr_items: list[dict] = []
    snapshot_images = await load_snapshot_images_for_notes(ls)
    if snapshot_images:
        try:
            ocr_items = await extract_snapshot_ocr(snapshot_images)
        except Exception as exc:
            logger.warning("[notes][ocr] extraction failed: %s", exc)
            warnings.append("Screen/whiteboard text extraction failed.")
    sources["screen"] = any(i.get("source") == "screen" for i in ocr_items)
    sources["whiteboard"] = any(i.get("source") == "whiteboard" for i in ocr_items)
    if snapshot_images and not ocr_items:
        warnings.append("No readable text was found in the captured screen/whiteboard frames.")

    chat_entries = _chat_timeline_entries(ls)
    sources["chat"] = bool(chat_entries)

    timeline = merge_timeline(
        audio_segments=transcript_segments,
        ocr_items=ocr_items,
        chat_entries=chat_entries,
    )

    await _set_notes_stage(getattr(ls, "id", None), "summarizing")
    notes = await summarize_timeline(
        skill=getattr(ls, "skill", "") or "",
        title=getattr(ls, "title", "") or "",
        timeline=timeline,
        transcript_available=bool(transcript_segments),
        ocr_items=ocr_items,
        chat_entries=chat_entries,
    )

    await _set_notes_stage(getattr(ls, "id", None), "rendering")
    notes["timeline"] = timeline
    notes["sources"] = sources
    notes["warnings"] = warnings
    notes["transcript_available"] = bool(transcript_segments)
    notes["screen_share_content"] = build_screen_bullets(
        [
            {
                "text": item.get("text"),
                "offset_seconds": (item.get("t_ms") or 0) / 1000.0,
            }
            for item in ocr_items
            if item.get("source") == "screen"
        ]
    )
    whiteboard_lines = _dedupe_lines(
        [i.get("text") for i in ocr_items if i.get("source") == "whiteboard"]
    )
    notes["whiteboard_content"] = "\n".join(whiteboard_lines)
    notes["questions_asked"] = _dedupe_lines(
        [
            message
            for message in (
                _as_str(t.get("message"))
                for t in (getattr(ls, "transcript", None) or [])
                if isinstance(t, dict)
            )
            if message.endswith("?")
        ]
    )
    notes = ensure_notes_schema(notes)
    return notes, sources, warnings


# ── Job lifecycle ───────────────────────────────────────────────────

_JOB_TASKS: dict[str, asyncio.Task] = {}


def _notes_timeout_seconds() -> int:
    return max(10, int(getattr(settings, "notes_job_timeout_seconds", 900) or 900))


async def enqueue_notes_job(session_id: Any, *, schedule: bool = True) -> tuple[bool, str]:
    """Atomically queue a notes job.

    Returns ``(queued_now, current_status)``. A double trigger while already
    queued/processing/done returns the current status and does nothing.
    """
    from app.models.live_session import LiveSession
    from pymongo import ReturnDocument

    oid = _validate_session_id(session_id)
    collection = LiveSession.get_motor_collection()
    now = datetime.utcnow()
    updated = await collection.find_one_and_update(
        {
            "_id": oid,
            "$or": [
                {"notes_status": {"$in": ["not_started", "failed"]}},
                {"notes_status": {"$exists": False}},
            ],
        },
        {
            "$set": {
                "notes_status": "queued",
                "notes_stage": None,
                "notes_error": None,
                "notes_warnings": [],
                "notes_started_at": None,
                "notes_finished_at": None,
                "updated_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if updated:
        if schedule:
            schedule_notes_job(session_id)
        return True, "queued"

    current = await collection.find_one({"_id": oid}, {"notes_status": 1})
    status = (current or {}).get("notes_status") or "not_started"
    return False, status


def schedule_notes_job(session_id: Any) -> Optional[asyncio.Task]:
    key = str(session_id)
    existing = _JOB_TASKS.get(key)
    if existing and not existing.done():
        return existing
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("[notes] no running loop; cannot schedule notes job for %s", key)
        return None
    task = loop.create_task(_run_notes_job(key))

    def _drop(done: asyncio.Task) -> None:
        if _JOB_TASKS.get(key) is done:
            _JOB_TASKS.pop(key, None)

    _JOB_TASKS[key] = task
    task.add_done_callback(_drop)
    return task


async def _mark_notes_failed(session_id: Any, message: str) -> None:
    from app.models.live_session import LiveSession

    oid = _validate_session_id(session_id)
    now = datetime.utcnow()
    await LiveSession.get_motor_collection().update_one(
        {"_id": oid, "notes_status": {"$in": ["queued", "processing"]}},
        {
            "$set": {
                "notes_status": "failed",
                "notes_stage": None,
                "notes_error": message,
                "notes_finished_at": now,
                "updated_at": now,
            }
        },
    )


async def _run_notes_job(session_id: Any) -> None:
    try:
        await asyncio.wait_for(
            _process_notes_job(session_id),
            timeout=_notes_timeout_seconds(),
        )
    except asyncio.TimeoutError:
        message = f"Notes job timed out after {_notes_timeout_seconds()} seconds."
        logger.error("[notes] %s for session %s", message, session_id)
        await _mark_notes_failed(session_id, message)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.exception("[notes] job failed for session %s", session_id)
        await _mark_notes_failed(session_id, f"Notes generation failed: {exc}")


async def _process_notes_job(session_id: Any) -> None:
    from app.models.live_session import LiveSession
    from pymongo import ReturnDocument

    oid = _validate_session_id(session_id)
    collection = LiveSession.get_motor_collection()
    now = datetime.utcnow()
    claimed = await collection.find_one_and_update(
        {"_id": oid, "notes_status": "queued"},
        {
            "$set": {
                "notes_status": "processing",
                "notes_stage": "transcribing",
                "notes_started_at": now,
                "notes_error": None,
                "updated_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if not claimed:
        return

    ls = await LiveSession.get(str(session_id))
    if ls is None:
        await _mark_notes_failed(session_id, "Live session not found.")
        return

    notes, sources, warnings = await build_notes_for_session(ls)
    notes["sources"] = sources
    notes["warnings"] = warnings
    await _set_notes_stage(session_id, "building_pdf")
    pdf_id, pdf_warning = await _render_basic_notes_pdf(ls, notes)
    if pdf_warning:
        warnings.append(pdf_warning)
    notes["warnings"] = warnings
    if pdf_id:
        notes["notes_pdf_gridfs_id"] = pdf_id

    finished = datetime.utcnow()
    result = await collection.update_one(
        {"_id": oid, "notes_status": "processing"},
        {
            "$set": {
                "notes_status": "done",
                "notes_stage": None,
                "notes_error": None,
                "notes_warnings": warnings,
                "notes_sources": sources,
                "notes_json": notes,
                "notes_pdf_gridfs_id": pdf_id,
                "notes_finished_at": finished,
                "notes_started_at": claimed.get("notes_started_at") or now,
                "updated_at": finished,
                "ai_notes": json.dumps(notes, ensure_ascii=False, default=str),
            }
        },
    )
    if result.modified_count:
        await _notify_notes_ready(oid, notes, sources)


async def _render_basic_notes_pdf(ls: Any, notes: dict) -> tuple[Optional[str], Optional[str]]:
    try:
        from app.services.notes_pdf import notes_pdf_filename, render_notes_pdf
        from app.services.session_notes import basic_session_notes, enrich_session_notes

        projection = ensure_notes_schema(notes)
        base = await basic_session_notes(ls, 0)
        merged = {**base, **{k: v for k, v in projection.items() if k not in ("date", "time")}}
        enriched = await enrich_session_notes(ls, merged, 0, viewer_is_teacher=True)
        enriched["sources"] = projection.get("sources") or notes.get("sources") or {}
        enriched["warnings"] = projection.get("warnings") or notes.get("warnings") or []
        snapshot_images = select_gallery_images(await load_snapshot_images_for_notes(ls), [])
        pdf_bytes = await asyncio.to_thread(
            render_notes_pdf,
            enriched,
            getattr(ls, "skill", "") or "",
            snapshot_images,
        )
        if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
            return None, "The session notes PDF could not be rendered."
        from app.core.database import get_gridfs_bucket

        bucket = get_gridfs_bucket()
        if bucket is None:
            return None, "The session notes PDF was rendered but GridFS is unavailable."
        filename = notes_pdf_filename(
            getattr(ls, "skill", "") or "",
            getattr(ls, "ended_at", None) or getattr(ls, "scheduled_time", None),
        )
        file_id = await bucket.upload_from_stream(
            filename,
            pdf_bytes,
            metadata={"contentType": "application/pdf", "session_id": str(ls.id), "kind": "session_notes_pdf"},
        )
        return str(file_id), None
    except Exception as exc:
        logger.warning("[notes] PDF rendering failed for %s: %s", getattr(ls, "id", "?"), exc)
        return None, "The session notes PDF could not be rendered."


async def _notify_notes_ready(oid: Any, notes: dict, sources: dict) -> None:
    try:
        from app.models.live_session import LiveSession

        collection = LiveSession.get_motor_collection()
        doc = await collection.find_one_and_update(
            {"_id": oid, "notes_notified": {"$ne": True}},
            {"$set": {"notes_notified": True, "updated_at": datetime.utcnow()}},
        )
        if not doc:
            return
        from bson import ObjectId
        from app.models.notification import Notification

        raw_student = doc.get("student_id")
        try:
            student_id = raw_student if isinstance(raw_student, ObjectId) else ObjectId(str(raw_student))
        except Exception:
            return
        skill = doc.get("skill") or "class"
        notif = Notification(
            user_id=student_id,
            type="system",
            title="Session notes ready",
            message=f"Study notes for your {skill} session are ready, built from the class audio, screen/whiteboard, and chat.",
            data={"live_session_id": str(oid), "notes_status": "done"},
        )
        await notif.insert()
    except Exception:
        logger.exception("[notes] could not send notes-ready notification")


async def recover_stuck_notes_jobs(stuck_minutes: Optional[int] = None) -> int:
    """Reset queued/processing jobs older than the threshold to ``failed``."""
    from app.models.live_session import LiveSession

    minutes = int(
        stuck_minutes
        if stuck_minutes is not None
        else (getattr(settings, "notes_stuck_minutes", 30) or 30)
    )
    threshold = datetime.utcnow() - timedelta(minutes=max(1, minutes))
    now = datetime.utcnow()
    result = await LiveSession.get_motor_collection().update_many(
        {
            "notes_status": {"$in": ["queued", "processing"]},
            "$or": [
                {"updated_at": {"$lt": threshold}},
                {"notes_started_at": {"$lt": threshold}},
            ],
        },
        {
            "$set": {
                "notes_status": "failed",
                "notes_stage": None,
                "notes_error": (
                    f"Notes generation stalled for more than {minutes} minutes and was "
                    "reset. Retry generation."
                ),
                "notes_finished_at": now,
                "updated_at": now,
            }
        },
    )
    if result.modified_count:
        logger.warning("[notes] reset %d stuck notes job(s)", result.modified_count)
    return int(result.modified_count or 0)


async def reconcile_stale_live_sessions(stale_minutes: Optional[int] = None, limit: int = 50) -> int:
    """End 'live' sessions with no connected teacher (best-effort at startup)."""
    from app.models.live_session import LiveSession

    minutes = int(
        stale_minutes
        if stale_minutes is not None
        else (getattr(settings, "notes_stale_live_minutes", 180) or 180)
    )
    threshold = datetime.utcnow() - timedelta(minutes=max(1, minutes))
    collection = LiveSession.get_motor_collection()
    cursor = collection.find(
        {
            "status": "live",
            "$or": [
                {"class_started_at": {"$lt": threshold}},
                {"class_started_at": {"$exists": False}, "scheduled_time": {"$lt": threshold}},
            ],
        }
    ).limit(max(1, limit))
    docs = [doc async for doc in cursor]
    if not docs:
        return 0

    try:
        from app.routes.live_sessions import classroom_manager, end_session
    except Exception:
        logger.exception("[notes] could not import end_session for stale reconciliation")
        return 0

    reconciled = 0
    for doc in docs:
        room_id = doc.get("room_id") or str(doc.get("_id"))
        teacher_id = str(doc.get("teacher_id"))
        if teacher_id in (classroom_manager.rooms.get(room_id) or {}):
            continue
        try:
            await end_session(str(doc.get("_id")), "stale_live_reconcile")
            reconciled += 1
        except Exception:
            logger.exception("[notes] could not reconcile stale live session %s", doc.get("_id"))
    if reconciled:
        logger.warning("[notes] reconciled %d stale live session(s)", reconciled)
    return reconciled


async def startup_recovery() -> dict:
    """Run startup recovery for stuck notes jobs and stale live sessions."""
    result = {"stuck_jobs": 0, "stale_sessions": 0}
    try:
        result["stuck_jobs"] = await recover_stuck_notes_jobs()
    except Exception:
        logger.exception("[notes] stuck-job recovery failed")
    try:
        result["stale_sessions"] = await reconcile_stale_live_sessions()
    except Exception:
        logger.exception("[notes] stale live session reconciliation failed")
    return result
