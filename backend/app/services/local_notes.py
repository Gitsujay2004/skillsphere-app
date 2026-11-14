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
import re
import shutil
import threading
from difflib import SequenceMatcher
from typing import Any, Optional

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
    model = model or getattr(settings, "ollama_notes_model", "") or "llama3.2:1b"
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
