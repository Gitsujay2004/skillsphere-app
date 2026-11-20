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
import contextlib
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings

logger = logging.getLogger(__name__)
logging.getLogger("fontTools.subset").setLevel(logging.WARNING)
logging.getLogger("fontTools.ttLib").setLevel(logging.WARNING)
logging.getLogger("fontTools").setLevel(logging.WARNING)

TRANSCRIPT_CHUNK_CHARS = 1500
OCR_SIMILARITY_THRESHOLD = 0.82
MAX_SCREEN_BULLETS = 8
MAX_GALLERY_SCREENS = 6


class TimingTracker:
    """Thread-safe collector for per-stage pipeline timings."""

    def __init__(self, initial: Optional[dict] = None, session_id: Optional[str] = None):
        self._lock = threading.Lock()
        self._data: dict[str, Any] = dict(initial or {})
        self._active: dict[str, float] = {}
        self.session_id: str = str(session_id or "")

    def log_stage(self, stage: str, seconds: float, details: str = "") -> None:
        sid = self.session_id or "unknown"
        if details:
            logger.info("[notes][timing] session=%s stage=%s seconds=%.3f %s", sid, stage, seconds, details)
        else:
            logger.info("[notes][timing] session=%s stage=%s seconds=%.3f", sid, stage, seconds)

    def start(self, key: str) -> None:
        with self._lock:
            self._active[key] = time.perf_counter()

    def stop(self, key: str) -> float:
        with self._lock:
            st = self._active.pop(key, None)
            if st is not None:
                dur = round(time.perf_counter() - st, 3)
                self._data[key] = round(self._data.get(key, 0.0) + dur, 3)
                return dur
            return 0.0

    def add(self, key: str, duration: float) -> None:
        with self._lock:
            self._data[key] = round(self._data.get(key, 0.0) + float(duration), 3)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    @contextlib.contextmanager
    def measure(self, key: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.add(key, time.perf_counter() - t0)

    def to_dict(self) -> dict:
        with self._lock:
            data = dict(self._data)
            if "total" in data and "total_seconds" not in data:
                data["total_seconds"] = data["total"]
            if "deadline_hit" not in data:
                data["deadline_hit"] = False
            if "partial" not in data:
                data["partial"] = False
            return data


class Deadline:
    """Monotonic deadline helper with cooperative stage budgets.

    Guarantees that notes generation completes within NOTES_JOB_DEADLINE_SECONDS (default 90s).
    Every stage receives min(configured_stage_budget, remaining - reserve_for_render).
    """

    def __init__(
        self,
        total_seconds: Optional[float] = None,
        reserve_for_render: Optional[float] = None,
    ):
        if total_seconds is None:
            total_seconds = float(getattr(settings, "notes_job_deadline_seconds", 90) or 90)
        self.total_seconds = float(total_seconds)
        self.start_monotonic = time.monotonic()
        self.deadline_monotonic = self.start_monotonic + self.total_seconds
        self.reserve_for_render = float(
            reserve_for_render
            if reserve_for_render is not None
            else getattr(settings, "notes_budget_render", 5) or 5
        )
        self.deadline_hit = False

    def elapsed(self) -> float:
        return time.monotonic() - self.start_monotonic

    def remaining(self) -> float:
        rem = self.deadline_monotonic - time.monotonic()
        if rem <= 0:
            self.deadline_hit = True
            return 0.0
        return rem

    def expired(self) -> bool:
        if time.monotonic() >= self.deadline_monotonic:
            self.deadline_hit = True
            return True
        return False

    def stage_budget(self, configured_stage_budget: float, reserve: Optional[float] = None) -> float:
        res = self.reserve_for_render if reserve is None else float(reserve)
        avail = max(0.0, self.remaining() - res)
        budget = min(float(configured_stage_budget), avail)
        if budget <= 0.0:
            self.deadline_hit = True
        return max(0.0, budget)


# ── Incremental Transcription Cache & Warmup ──────────────────────────
# Cached transcripts for 10s audio chunks: (session_id, chunk_index) -> list[dict]
_CHUNK_TRANSCRIPT_CACHE: dict[tuple[str, int], list[dict]] = {}
_CHUNK_CACHE_LOCK = threading.Lock()
_CHUNK_TASKS: dict[tuple[str, int], asyncio.Task] = {}


def get_cached_session_transcripts(session_id: str) -> list[dict]:
    """Retrieve all cached chunk transcripts for a session, ordered by start time."""
    sid = str(session_id)
    with _CHUNK_CACHE_LOCK:
        matching_keys = sorted([k for k in _CHUNK_TRANSCRIPT_CACHE.keys() if k[0] == sid], key=lambda k: k[1])
        all_segments = []
        for key in matching_keys:
            all_segments.extend(_CHUNK_TRANSCRIPT_CACHE[key])
        return all_segments


def clear_cached_transcripts(session_id: str) -> None:
    """Prune cached transcripts for a session when notes job completes or fails."""
    sid = str(session_id)
    with _CHUNK_CACHE_LOCK:
        to_del = [k for k in _CHUNK_TRANSCRIPT_CACHE.keys() if k[0] == sid]
        for k in to_del:
            _CHUNK_TRANSCRIPT_CACHE.pop(k, None)


def schedule_chunk_transcription(session_id: str, upload_id: str, chunk_index: int, audio_bytes: bytes) -> Optional[asyncio.Task]:
    """Schedule background transcription of a 10s audio chunk during a live class."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None

    sid = str(session_id)
    key = (sid, chunk_index)
    if key in _CHUNK_TASKS and not _CHUNK_TASKS[key].done():
        return _CHUNK_TASKS[key]

    async def _worker():
        try:
            segments = await asyncio.to_thread(_transcribe_chunk_bytes, audio_bytes, chunk_index)
            with _CHUNK_CACHE_LOCK:
                _CHUNK_TRANSCRIPT_CACHE[key] = segments
        except Exception as exc:
            logger.debug("[notes][whisper] incremental chunk %s/%d transcription skipped: %s", sid, chunk_index, exc)
        finally:
            _CHUNK_TASKS.pop(key, None)

    task = loop.create_task(_worker())
    _CHUNK_TASKS[key] = task
    return task


def _transcribe_chunk_bytes(raw_bytes: bytes, chunk_index: int) -> list[dict]:
    """Convert chunk bytes to WAV, check energy, and transcribe with faster-whisper."""
    if not raw_bytes or len(raw_bytes) < 1000:
        return []

    fd_in, in_path = tempfile.mkstemp(suffix=".webm", prefix="chunk_in_")
    os.close(fd_in)
    out_path = in_path.replace(".webm", ".wav")
    try:
        with open(in_path, "wb") as f:
            f.write(raw_bytes)

        from app.services import video_processing
        cmd = [
            video_processing._ffmpeg_path(),
            "-y",
            "-i", in_path,
            "-vn",
            "-acodec", "pcm_s16le",
            "-ar", "16000",
            "-ac", "1",
            out_path,
        ]
        import subprocess
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        if res.returncode != 0 or not os.path.exists(out_path):
            return []

        if _is_audio_silent(out_path):
            return []

        backend = (getattr(settings, "whisper_backend", "faster") or "faster").strip().lower()
        model_name = getattr(settings, "whisper_model", "small") or "small"
        compute_type = getattr(settings, "whisper_compute_type", "int8") or "int8"
        offset = float(chunk_index) * 10.0

        if backend != "openai":
            try:
                fw = video_processing.get_faster_whisper_model(model_name, compute_type=compute_type)
                segments_iter, _ = fw.transcribe(
                    out_path,
                    beam_size=1,
                    vad_filter=True,
                    condition_on_previous_text=False,
                )
                raw_segments = [
                    {"start": s.start, "end": s.end, "text": s.text, "no_speech_prob": getattr(s, "no_speech_prob", 0.0)}
                    for s in segments_iter
                ]
                return _filter_whisper_segments(raw_segments, offset_seconds=offset)
            except Exception:
                pass

        model = video_processing.get_whisper_model(model_name)
        res = model.transcribe(out_path, language=None, beam_size=1, condition_on_previous_text=False)
        return _filter_whisper_segments(res.get("segments") or [], offset_seconds=offset)
    except Exception:
        return []
    finally:
        for p in (in_path, out_path):
            try:
                if os.path.exists(p):
                    os.unlink(p)
            except OSError:
                pass


def warmup_models() -> None:
    """Pre-warm Whisper and OCR singletons off the event loop during startup (only if enabled)."""
    if not getattr(settings, "notes_use_audio", False) and not getattr(settings, "notes_use_local_llm", False):
        return
    try:
        t0 = time.perf_counter()
        from app.services import video_processing
        model_name = getattr(settings, "whisper_model", "small") or "small"
        compute_type = getattr(settings, "whisper_compute_type", "int8") or "int8"
        video_processing.get_faster_whisper_model(model_name, compute_type=compute_type)
        logger.info("[notes][warmup] faster-whisper (%s, %s) warmed in %.2fs", model_name, compute_type, time.perf_counter() - t0)
    except Exception as exc:
        logger.debug("[notes][warmup] faster-whisper warmup skipped: %s", exc)

    try:
        t1 = time.perf_counter()
        _ensure_ocr_detail_engine()
        logger.info("[notes][warmup] OCR detail engine warmed in %.2fs", time.perf_counter() - t1)
    except Exception as exc:
        logger.debug("[notes][warmup] OCR warmup skipped: %s", exc)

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


_NON_EDUCATIONAL_PATTERNS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = tuple(
    (re.compile(pattern, re.I), aliases)
    for pattern, aliases in (
        (r"(?:^|[\s>➜])(?:vite|vite v\d+)\b", ("vite", "front end", "frontend", "build tool")),
        (r"\bready in \d+\s*(?:ms|s)\b", ("vite", "front end", "frontend", "build tool")),
        (r"\bpress h\s*\+\s*r to restart\b", ("vite", "front end", "frontend", "build tool")),
        (r"\b(?:local|network):\s*https?://", ("vite", "front end", "frontend", "build tool")),
        (r"\bnpm\s+(?:install|i|run|start|build|audit|ci)\b", ("npm", "node package", "package manager", "node.js")),
        (r"\badded \d+ packages?\b", ("npm", "node package", "package manager")),
        (r"\baudited \d+ packages?\b", ("npm", "node package", "package manager")),
        (r"\bfound \d+ vulnerabilities?\b", ("npm", "node package", "package manager")),
        (r"\bnpm (?:warn|notice|err)\b", ("npm", "node package", "package manager")),
        (r"\bmongodb(?:\+srv)?://", ("mongo", "mongodb", "database", "mongoose")),
        (r"\b(?:connected|connecting) to mongo\b", ("mongo", "mongodb", "database", "mongoose")),
        (r"\bmongoose\b.*\bconnect", ("mongo", "mongodb", "database", "mongoose")),
        (r"^\s*(?:info|debug|warn|error|trace|verbose)\b.*(?:\bapi\b|\bserver\b|\brequest\b|\bresponse\b|\bport\b|\bconnected\b|/)", ("api", "backend", "server", "debug", "logging")),
        (r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/", ("api", "backend", "server", "rest", "endpoint")),
        (r"\bHTTP/\d(?:\.\d)?\b", ("api", "backend", "server", "rest", "http")),
        (r"\bapi[_-]?key\b|\bAPI_KEY\b|\bsecret(?:_key)?\b|\b(?:access|refresh|auth)[_-]?token\b|\bpassword\s*[:=]|\bprocess\.env\b|\.env\b|\bbearen\s+[A-Za-z0-9._-]{10,}", ("api key", "environment variable", "process.env", "token", "secret", "security")),
        (r"\bdevtools?\b|\bsource map\b|\bhot module replacement\b|\bhmr update\b|\bwebpack\b.*\bcompiled\b|\buncaught\b", ("devtools", "browser development", "debugging", "source map")),
        (r"\b(?:windows|browser|chrome|firefox|edge)\s+notification\b", ("notification", "browser", "chrome", "firefox", "edge")),
        (r"\bnode_modules[/\\]|\bdist[/\\]|\bbuild[/\\]|\b\.git[/\\]", ("npm", "build", "deployment", "git")),
        (r"\bstack trace\b|\btraceback\b|\bexception at\b", ("debugging", "error handling", "traceback")),
    )
)


def _noise_reason(line: str, context: str = "") -> str:
    text = (line or "").strip()
    if not text:
        return "empty"
    if is_placeholder_text(text):
        return "placeholder"
    lowered_context = (context or "").lower()
    for pattern, aliases in _NON_EDUCATIONAL_PATTERNS:
        if not pattern.search(text):
            continue
        if aliases and any(alias in lowered_context for alias in aliases):
            return ""
        return "non-educational log"
    return ""


def _dedupe_similar_lines(lines: list[str], threshold: float = 0.94) -> list[str]:
    kept: list[str] = []
    kept_norms: list[str] = []
    for line in lines:
        normalized = _normalize_for_compare(line)
        if not normalized:
            continue
        duplicate = False
        for other in kept_norms:
            if normalized == other or (
                len(normalized) >= 12 and SequenceMatcher(None, normalized, other).ratio() >= threshold
            ):
                duplicate = True
                break
        if duplicate:
            continue
        kept.append(line)
        kept_norms.append(normalized)
    return kept


def filter_educational_lines(value: Any, context: str = "", limit: Optional[int] = None) -> list[str]:
    if value is None:
        return []
    raw_lines: list[str] = []
    if isinstance(value, str):
        raw_lines = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    elif isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, str):
                raw_lines.extend(item.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
    else:
        return []

    kept: list[str] = []
    for raw in raw_lines:
        candidate = raw.rstrip()
        probe = re.sub(r"\s+", " ", candidate).strip()
        if not probe or _noise_reason(probe, context):
            continue
        kept.append(candidate.strip())
    return _dedupe_similar_lines(kept)[:limit] if limit else _dedupe_similar_lines(kept)


def filter_educational_text(value: Any, context: str = "") -> str:
    return "\n".join(filter_educational_lines(value, context=context))


def filter_educational_item(item: Any, context: str = "") -> dict:
    source = item if isinstance(item, dict) else {}
    cleaned = dict(source)
    for key in _FRAME_TEXT_FIELDS:
        if key not in cleaned:
            continue
        value = cleaned.get(key)
        if isinstance(value, str):
            cleaned[key] = filter_educational_text(value, context=context)
        elif isinstance(value, (list, tuple)):
            cleaned[key] = filter_educational_lines(value, context=context)
    for key in (
        "text", "message", "simple_definition", "why_it_is_used", "how_it_works", "syntax",
        "simple_example", "expected_output", "real_world_application", "source_basis",
        "explanation", "output_explanation", "question", "hint",
    ):
        if key in cleaned:
            cleaned[key] = filter_educational_text(cleaned.get(key), context=context)
    for key in ("notes", "bullets", "paragraphs", "code", "code_output", "examples", "formulas", "technical_terms", "step_by_step"):
        if key in cleaned and isinstance(cleaned.get(key), (list, tuple)):
            cleaned[key] = filter_educational_lines(cleaned.get(key), context=context)
    return cleaned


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
    """Build ``[mm:ss] text`` bullets directly from OCR or vision results."""
    bullets: list[str] = []
    for item in screen_items or []:
        text = (item.get("text") or "").strip()
        if not text and item.get("title"):
            sub = item.get("bullets") or []
            text = f"{item['title']}: {'; '.join(sub[:3])}" if sub else str(item["title"])
        if not text:
            continue
        stamp = ""
        if item.get("offset_seconds") is not None:
            stamp = format_offset(item.get("offset_seconds"))
        elif item.get("t_ms") is not None:
            stamp = format_offset(float(item["t_ms"]) / 1000.0)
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

_LLM_CACHE: dict[str, str] = {}
_LLM_CACHE_LOCK = threading.Lock()


def _ollama_generate(
    prompt: str,
    *,
    model: Optional[str] = None,
    timeout: Optional[int] = None,
    json_mode: bool = False,
) -> str:
    """Blocking single Ollama call with physical CPU threading and keep_alive."""
    import httpx
    import hashlib

    cache_key = hashlib.sha256(f"{model}:{json_mode}:{prompt}".encode("utf-8")).hexdigest()
    with _LLM_CACHE_LOCK:
        if cache_key in _LLM_CACHE:
            return _LLM_CACHE[cache_key]

    base = (getattr(settings, "ollama_base_url", "") or "http://localhost:11434").rstrip("/")
    model = model or getattr(settings, "ollama_notes_model", "") or "llama3.2:3b"
    timeout_val = float(timeout or getattr(settings, "ollama_timeout_seconds", 60) or 60)
    connect_timeout = float(getattr(settings, "ollama_connect_timeout_seconds", 5.0) or 5.0)
    client_timeout = httpx.Timeout(timeout_val, connect=connect_timeout, write=30.0, pool=5.0)

    num_threads = int(getattr(settings, "ollama_num_thread", 0) or 0)
    if num_threads <= 0:
        num_threads = max(1, os.cpu_count() or 4)

    options = {
        "temperature": 0.2,
        "num_ctx": int(getattr(settings, "ollama_num_ctx", 4096) or 4096),
        "num_predict": int(getattr(settings, "ollama_num_predict", 1200) or 1200),
        "num_thread": num_threads,
    }
    keep_alive = getattr(settings, "ollama_keep_alive", "30m") or "30m"

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": options,
        "keep_alive": keep_alive,
    }
    if json_mode:
        payload["format"] = "json"
    with httpx.Client(timeout=client_timeout) as client:
        resp = client.post(f"{base}/api/generate", json=payload)
        resp.raise_for_status()
        data = resp.json()
    result = (data.get("response") or "").strip()
    with _LLM_CACHE_LOCK:
        _LLM_CACHE[cache_key] = result
    return result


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


def _local_json_repair(raw: str) -> Optional[Union[dict, list]]:
    """Fast local repair without calling an LLM."""
    if not raw or not isinstance(raw, str):
        return None
    cleaned = _strip_json_fences(raw).strip()
    if not cleaned:
        return None
    try:
        data = json.loads(cleaned)
        if isinstance(data, (dict, list)):
            return data
    except Exception:
        pass

    start_brace = cleaned.find("{")
    start_bracket = cleaned.find("[")
    if start_brace != -1 and (start_bracket == -1 or start_brace < start_bracket):
        start = start_brace
        end = cleaned.rfind("}")
    elif start_bracket != -1:
        start = start_bracket
        end = cleaned.rfind("]")
    else:
        start = -1
        end = -1

    candidate = cleaned[start:end+1] if (start != -1 and end > start) else cleaned[start:] if start != -1 else cleaned

    try:
        data = json.loads(candidate)
        if isinstance(data, (dict, list)):
            return data
    except Exception:
        pass

    # Strip trailing commas before } or ]
    repaired = re.sub(r",\s*([\}\]])", r"\1", candidate)
    try:
        data = json.loads(repaired)
        if isinstance(data, (dict, list)):
            return data
    except Exception:
        pass

    # Repair unclosed quotes / truncated JSON using bracket stack
    in_quote = False
    escape = False
    stack = []
    for ch in candidate:
        if escape:
            escape = False
            continue
        if ch == '\\':
            escape = True
            continue
        if ch == '"':
            in_quote = not in_quote
            continue
        if in_quote:
            continue
        if ch == '{':
            stack.append('}')
        elif ch == '[':
            stack.append(']')
        elif ch == '}' and stack and stack[-1] == '}':
            stack.pop()
        elif ch == ']' and stack and stack[-1] == ']':
            stack.pop()

    if stack or in_quote:
        patch = candidate.rstrip()
        if in_quote:
            patch += '"'
        patch = re.sub(r",\s*$", "", patch)
        patch += "".join(reversed(stack))
        patch = re.sub(r",\s*([\}\]])", r"\1", patch)
        try:
            data = json.loads(patch)
            if isinstance(data, (dict, list)):
                return data
        except Exception:
            pass

    return None


def _parse_notes_json(raw: str) -> Optional[dict]:
    return _local_json_repair(raw)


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


class SlideNoteItem(BaseModel):
    t_ms: Optional[int] = 0
    title: str = ""
    bullets: list[str] = Field(default_factory=list)


class PlanVsCoveredItem(BaseModel):
    topic: str = ""
    status: Literal["covered", "partially_covered", "not_covered"] = "covered"
    evidence: str = ""


class NotesTopicExplanation(BaseModel):
    title: str = ""
    timestamp: str = ""
    simple_definition: str = ""
    why_it_is_used: str = ""
    how_it_works: str = ""
    syntax: str = ""
    simple_example: str = ""
    step_by_step: list[str] = Field(default_factory=list)
    expected_output: str = ""
    real_world_application: str = ""
    source_basis: str = ""


class NotesCodeExample(BaseModel):
    title: str = ""
    code: str = ""
    explanation: str = ""
    expected_output: str = ""
    output_explanation: str = ""


class NotesPracticeQuestion(BaseModel):
    category: Literal["basic", "understanding", "practical"] = "basic"
    question: str = ""
    hint: str = ""


class SessionNotesSchema(BaseModel):
    summary: str = ""
    learning_objectives: list[str] = Field(default_factory=list)
    introduction: str = ""
    basic_concepts: list[str] = Field(default_factory=list)
    topic_explanations: list[NotesTopicExplanation] = Field(default_factory=list)
    code_examples: list[NotesCodeExample] = Field(default_factory=list)
    important_points: list[str] = Field(default_factory=list)
    quick_revision: list[str] = Field(default_factory=list)
    practice_questions: list[NotesPracticeQuestion] = Field(default_factory=list)
    source_basis: list[str] = Field(default_factory=list)
    key_concepts: list[str] = Field(default_factory=list)
    definitions: list[str] = Field(default_factory=list)
    detailed_explanations: list[str] = Field(default_factory=list)
    step_by_step: list[str] = Field(default_factory=list)
    practical_examples: list[str] = Field(default_factory=list)
    exam_points: list[str] = Field(default_factory=list)
    supplementary_notes: list[str] = Field(default_factory=list)
    unclear_text: list[str] = Field(default_factory=list)
    conclusion: str = ""
    plan_vs_covered: list[PlanVsCoveredItem] = Field(default_factory=list)
    topics: list[NotesTopic] = Field(default_factory=list)
    formulas_or_code: list[str] = Field(default_factory=list)
    hints: list[NotesHint] = Field(default_factory=list)
    common_mistakes: list[str] = Field(default_factory=list)
    revision_questions: list[NotesRevisionQuestion] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    slide_notes: list[SlideNoteItem] = Field(default_factory=list)


_NOTES_JSON_SCHEMA = (
    "{\n"
    '  "summary": "string",\n'
    '  "learning_objectives": ["string"],\n'
    '  "introduction": "string",\n'
    '  "basic_concepts": ["string"],\n'
    '  "topic_explanations": [{"title": "string", "timestamp": "mm:ss", "simple_definition": "string", "why_it_is_used": "string", "how_it_works": "string", "syntax": "string", "simple_example": "string", "step_by_step": ["string"], "expected_output": "string", "real_world_application": "string", "source_basis": "string"}],\n'
    '  "code_examples": [{"title": "string", "code": "string", "explanation": "string", "expected_output": "string", "output_explanation": "string"}],\n'
    '  "important_points": ["string"],\n'
    '  "quick_revision": ["string"],\n'
    '  "practice_questions": [{"category": "basic|understanding|practical", "question": "string", "hint": "string"}],\n'
    '  "source_basis": ["string"],\n'
    '  "key_concepts": ["string"],\n'
    '  "definitions": ["string"],\n'
    '  "detailed_explanations": ["string"],\n'
    '  "step_by_step": ["string"],\n'
    '  "practical_examples": ["string"],\n'
    '  "exam_points": ["string"],\n'
    '  "supplementary_notes": ["string"],\n'
    '  "unclear_text": ["string"],\n'
    '  "conclusion": "string",\n'
    '  "plan_vs_covered": [{"topic": "string", "status": "covered|partially_covered|not_covered", "evidence": "string"}],\n'
    '  "topics": [{"title": "string", "timestamp": "mm:ss", "notes": ["string"], "code": ["string"]}],\n'
    '  "formulas_or_code": ["string"],\n'
    '  "hints": [{"question": "string", "hint": "string", "difficulty": "easy|medium|hard"}],\n'
    '  "common_mistakes": ["string"],\n'
    '  "revision_questions": [{"question": "string", "hint": "string"}],\n'
    '  "next_steps": ["string"],\n'
    '  "slide_notes": [{"t_ms": 0, "title": "string", "bullets": ["string"]}]\n'
    "}"
)

SYSTEM_PROMPT = (
    "You are SkillSphere's expert study-notes assistant. You convert one live class "
    "timeline into accurate beginner-friendly educational notes.\n"
    "Rules:\n"
    "- Use ONLY facts present in the supplied class material. Never invent names, "
    "numbers, formulas, links, code, or examples.\n"
    "- Ignore terminal logs, Vite/npm/Mongo messages, backend debug output, API keys, "
    "environment variables, browser development messages, notifications, and repeated OCR.\n"
    "- Explain every taught topic in this order: simple introduction, basic definition, "
    "why it is used, how it works, syntax where applicable, simple example, step-by-step "
    "explanation, expected output, and relevant application.\n"
    "- Mark explanations not directly visible in the source as supplementary. Do not "
    "present them as teacher-taught facts.\n"
    "- Generate practice questions only from actual class topics: 5 basic, 5 understanding, "
    "and 3 practical questions when programming or a procedure was taught.\n"
    "- Write the notes in the language used in class (Tamil, English, or a natural "
    "Tamil-English mix). Keep every section heading in English exactly as defined by "
    "the JSON schema.\n"
    "- Hints must guide the learner toward the answer WITHOUT revealing the full "
    "solution or the final answer.\n"
    "- Return ONLY one valid JSON object. No markdown, no code fences, no commentary.\n"
    "- If a section has no supporting material, return an empty list or empty string for it.\n"
    f"JSON schema:\n{_NOTES_JSON_SCHEMA}"
)

MAP_PROMPT = (
    "You are condensing one part of a live class transcript for later beginner-friendly "
    "study notes.\n"
    "Summarize ONLY this segment in 2-4 factual bullet points. Preserve important "
    "terms, definitions, formulas, and code exactly. Do not invent anything.\n"
    "Ignore terminal commands, Vite/npm/Mongo logs, backend debug output, API keys, "
    "environment variables, browser development messages, notifications, and repeated "
    "OCR unless the segment is explicitly teaching that tool.\n"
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
    "Return ONLY a corrected JSON object. Do not add commentary or markdown.\n"
    "Keep the same beginner-friendly educational content, preserve teacher topic "
    "order, and remove terminal logs, Vite/npm/Mongo output, backend debug messages, "
    "API keys, environment variables, browser messages, notifications, repeated OCR, "
    "and invented topics. Label non-source explanations as supplementary.\n\n"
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


def _format_code_item(code_str: Any) -> str:
    s = _as_str(code_str).strip()
    if not s:
        return ""
    if not s.startswith("# from slides, may contain errors"):
        return f"# from slides, may contain errors\n{s}"
    return s


def _coerce_slide_notes(value: Any) -> list[dict]:
    items: list[dict] = []
    if not isinstance(value, list):
        return items
    for item in value:
        if not isinstance(item, dict):
            continue
        t_ms = item.get("t_ms", 0)
        try:
            t_ms = int(t_ms or 0)
        except (ValueError, TypeError):
            t_ms = 0
        title = _as_str(item.get("title") or "Slide")
        bullets = _dedupe_lines(_as_list(item.get("bullets") or item.get("notes")))
        if title or bullets:
            items.append({"t_ms": t_ms, "title": title, "bullets": bullets})
    return items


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
        code = [_format_code_item(c) for c in _dedupe_lines(_as_list(item.get("code"))) if _as_str(c).strip()]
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


def _coerce_topic_explanations(value: Any) -> list[dict]:
    items: list[dict] = []
    if not isinstance(value, list):
        return items
    for item in value:
        if not isinstance(item, dict):
            continue
        title = _as_str(item.get("title") or item.get("topic"))
        fields = {
            "timestamp": _as_str(item.get("timestamp")),
            "simple_definition": _as_str(item.get("simple_definition") or item.get("definition")),
            "why_it_is_used": _as_str(item.get("why_it_is_used") or item.get("why_used")),
            "how_it_works": _as_str(item.get("how_it_works") or item.get("explanation")),
            "syntax": _as_str(item.get("syntax")),
            "simple_example": _as_str(item.get("simple_example") or item.get("example")),
            "step_by_step": _dedupe_lines(_as_list(item.get("step_by_step") or item.get("steps"))),
            "expected_output": _as_str(item.get("expected_output")),
            "real_world_application": _as_str(item.get("real_world_application") or item.get("application")),
            "source_basis": _as_str(item.get("source_basis") or item.get("evidence")),
        }
        if not (title or any(_as_str(v) for v in fields.values() if not isinstance(v, list)) or fields["step_by_step"]):
            continue
        items.append({"title": title[:160], **fields})
    return items


def _coerce_code_examples(value: Any) -> list[dict]:
    items: list[dict] = []
    if not isinstance(value, list):
        return items
    for item in value:
        if isinstance(item, str):
            code = _as_str(item)
            if code:
                items.append({"title": "", "code": _format_code_item(code), "explanation": "", "expected_output": "", "output_explanation": ""})
            continue
        if not isinstance(item, dict):
            continue
        code = _as_str(item.get("code") or item.get("snippet"))
        if not code:
            continue
        items.append({
            "title": _as_str(item.get("title"))[:160],
            "code": _format_code_item(code),
            "explanation": _as_str(item.get("explanation")),
            "expected_output": _as_str(item.get("expected_output")),
            "output_explanation": _as_str(item.get("output_explanation")),
        })
    return items


def _coerce_practice_questions(value: Any) -> list[dict]:
    items: list[dict] = []
    if not isinstance(value, list):
        return items
    for item in value:
        if isinstance(item, str):
            question = item.strip()
            if question:
                items.append({"category": "basic", "question": question, "hint": ""})
            continue
        if not isinstance(item, dict):
            continue
        question = _as_str(item.get("question"))
        if not question:
            continue
        category = _as_str(item.get("category") or item.get("level")).lower()
        if category not in ("basic", "understanding", "practical"):
            category = "basic"
        items.append({"category": category, "question": question, "hint": _as_str(item.get("hint"))})
    return items


def _build_practice_questions(concepts: list[str], code_count: int = 0) -> list[dict]:
    concepts = [c for c in concepts if _as_str(c).strip()]
    questions: list[dict] = []
    for concept in concepts[:5]:
        questions.append({
            "category": "basic",
            "question": f"What is {concept}?",
            "hint": "Answer from the definition or explanation captured in class.",
        })
    for concept in concepts[:5]:
        questions.append({
            "category": "understanding",
            "question": f"Why is {concept} used in this topic?",
            "hint": "Connect the idea to the example shown in the session.",
        })
    if code_count:
        for concept in (concepts[:3] or ["the class example"]):
            questions.append({
                "category": "practical",
                "question": f"How would you apply {concept} in a new example?",
                "hint": "Start from the code or procedure demonstrated in class, then change one value.",
            })
    return questions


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


def _coerce_plan_vs_covered(value: Any) -> list[dict]:
    items: list[dict] = []
    if not isinstance(value, list):
        return items
    for item in value:
        if isinstance(item, str):
            t = item.strip()
            if t:
                items.append({"topic": t, "status": "covered", "evidence": ""})
            continue
        if not isinstance(item, dict):
            continue
        topic = _as_str(item.get("topic") or item.get("title"))
        status = _as_str(item.get("status")).lower()
        if status not in ("covered", "partially_covered", "not_covered"):
            if "partial" in status:
                status = "partially_covered"
            elif "not" in status or "uncovered" in status or "no" in status:
                status = "not_covered"
            else:
                status = "covered"
        evidence = _as_str(item.get("evidence") or item.get("proof") or "")
        if topic:
            items.append({"topic": topic, "status": status, "evidence": evidence})
    return items


def validate_notes_payload(data: Any, context: str = "") -> Optional[dict]:
    """Coerce LLM output into the strict notes schema (or return ``None``)."""
    if not isinstance(data, dict):
        return None

    raw_topics = data.get("topics")
    if raw_topics is None and isinstance(data.get("topic_summary"), str):
        raw_topics = []

    payload = {
        "summary": filter_educational_text(data.get("summary") or data.get("topic_summary") or data.get("description"), context=context),
        "learning_objectives": filter_educational_lines(data.get("learning_objectives"), context=context),
        "introduction": filter_educational_text(data.get("introduction"), context=context),
        "basic_concepts": filter_educational_lines(data.get("basic_concepts") or data.get("definitions"), context=context),
        "topic_explanations": [
            filter_educational_item(item, context=context)
            for item in _coerce_topic_explanations(data.get("topic_explanations"))
        ],
        "code_examples": [
            filter_educational_item(item, context=context)
            for item in _coerce_code_examples(data.get("code_examples"))
        ],
        "important_points": filter_educational_lines(data.get("important_points") or data.get("key_concepts"), context=context),
        "quick_revision": filter_educational_lines(data.get("quick_revision") or data.get("revision_points"), context=context),
        "practice_questions": [
            filter_educational_item(item, context=context)
            for item in _coerce_practice_questions(data.get("practice_questions"))
        ],
        "source_basis": filter_educational_lines(data.get("source_basis"), context=context),
        "key_concepts": filter_educational_lines(data.get("key_concepts") or data.get("important_points"), context=context),
        "definitions": filter_educational_lines(data.get("definitions") or data.get("key_definitions"), context=context),
        "detailed_explanations": filter_educational_lines(data.get("detailed_explanations"), context=context),
        "step_by_step": filter_educational_lines(data.get("step_by_step") or data.get("steps"), context=context),
        "practical_examples": filter_educational_lines(data.get("practical_examples") or data.get("examples"), context=context),
        "exam_points": filter_educational_lines(data.get("exam_points") or data.get("important_points"), context=context),
        "supplementary_notes": filter_educational_lines(data.get("supplementary_notes"), context=context),
        "unclear_text": _dedupe_lines(_as_list(data.get("unclear_text"))),
        "conclusion": filter_educational_text(data.get("conclusion"), context=context),
        "plan_vs_covered": _coerce_plan_vs_covered(data.get("plan_vs_covered")),
        "topics": _coerce_topics(raw_topics),
        "formulas_or_code": [
            _format_code_item(c)
            for c in filter_educational_lines(data.get("formulas_or_code"), context=context)
            if _as_str(c).strip()
        ],
        "hints": _coerce_hints(data.get("hints")),
        "common_mistakes": filter_educational_lines(data.get("common_mistakes"), context=context),
        "revision_questions": _coerce_revision_questions(data.get("revision_questions")),
        "next_steps": filter_educational_lines(
            data.get("next_steps") or data.get("practice_task"), context=context
        ),
        "slide_notes": _coerce_slide_notes(data.get("slide_notes")),
    }
    try:
        return SessionNotesSchema.model_validate(payload).model_dump()
    except ValidationError:
        logger.warning("[notes] LLM payload failed schema validation", exc_info=True)
        return None


def ensure_notes_schema(notes: Any, context: str = "") -> dict:
    """Return notes in the Phase 3 schema while keeping legacy keys intact.

    Old sessions stored ``topic_summary`` / ``screen_share_content``. Those keys
    are retained so existing PDF/UI rendering still works, and equivalent Phase 3
    fields are derived for newer consumers.
    """
    if not isinstance(notes, dict):
        return {}
    result = dict(notes)
    structured_keys = (
        "topics", "formulas_or_code", "hints", "revision_questions", "next_steps",
        "detailed_explanations", "step_by_step", "practical_examples", "exam_points",
        "learning_objectives", "topic_explanations", "code_examples",
        "quick_revision", "practice_questions",
    )
    has_phase3_shape = any(
        isinstance(result.get(key), list) and bool(result.get(key))
        for key in structured_keys
    )
    validated = validate_notes_payload(result, context=context) if has_phase3_shape else None

    if validated is None:
        summary = _as_str(result.get("summary") or result.get("topic_summary") or result.get("description"))
        key_concepts = _dedupe_lines(_as_list(result.get("key_concepts") or result.get("important_points")))
        legacy_notes = []
        legacy_notes.extend(_as_list(result.get("screen_share_content")))
        legacy_notes.extend(_as_list(result.get("whiteboard_content")))
        legacy_notes.extend(key_concepts)
        definitions = _dedupe_lines(_as_list(result.get("definitions") or result.get("key_definitions")))
        formulas = [
            _format_code_item(c)
            for c in _dedupe_lines(_as_list(result.get("formulas_or_code")))
            if _as_str(c).strip()
        ]
        learning_objectives = filter_educational_lines(result.get("learning_objectives"), context=context) or key_concepts[:5]
        basic_concepts = filter_educational_lines(result.get("basic_concepts"), context=context) or key_concepts[:8]
        important_points = filter_educational_lines(result.get("important_points"), context=context) or key_concepts[:8]
        quick_revision = filter_educational_lines(result.get("quick_revision"), context=context) or (key_concepts + definitions)[:8]
        slide_titles = [
            _as_str(item.get("title"))
            for item in (result.get("slide_notes") or [])
            if isinstance(item, dict) and _as_str(item.get("title"))
        ]
        validated = {
            "summary": summary,
            "learning_objectives": learning_objectives,
            "introduction": filter_educational_text(result.get("introduction"), context=context) or summary,
            "basic_concepts": basic_concepts,
            "topic_explanations": _coerce_topic_explanations(result.get("topic_explanations")),
            "code_examples": _coerce_code_examples(result.get("code_examples")),
            "important_points": important_points,
            "quick_revision": quick_revision,
            "practice_questions": _coerce_practice_questions(result.get("practice_questions")) or _build_practice_questions(important_points, len(formulas)),
            "source_basis": filter_educational_lines(result.get("source_basis"), context=context) or slide_titles[:10],
            "key_concepts": key_concepts,
            "definitions": _dedupe_lines(_as_list(result.get("definitions") or result.get("key_definitions"))),
            "detailed_explanations": _dedupe_lines(_as_list(result.get("detailed_explanations"))),
            "step_by_step": _dedupe_lines(_as_list(result.get("step_by_step") or result.get("steps"))),
            "practical_examples": _dedupe_lines(_as_list(result.get("practical_examples") or result.get("examples"))),
            "exam_points": _dedupe_lines(_as_list(result.get("exam_points") or result.get("important_points"))),
            "supplementary_notes": _dedupe_lines(_as_list(result.get("supplementary_notes"))),
            "unclear_text": _dedupe_lines(_as_list(result.get("unclear_text"))),
            "conclusion": _as_str(result.get("conclusion")),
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
            "formulas_or_code": [
                _format_code_item(c)
                for c in _dedupe_lines(_as_list(result.get("formulas_or_code")))
                if _as_str(c).strip()
            ],
            "plan_vs_covered": _coerce_plan_vs_covered(result.get("plan_vs_covered")),
            "hints": _coerce_hints(result.get("hints")),
            "common_mistakes": _dedupe_lines(_as_list(result.get("common_mistakes"))),
            "revision_questions": _coerce_revision_questions(result.get("revision_questions")),
            "next_steps": _dedupe_lines(
                _as_list(result.get("next_steps") or result.get("practice_task"))
            ),
            "slide_notes": _coerce_slide_notes(result.get("slide_notes")),
        }

    for key, value in validated.items():
        if not result.get(key):
            result[key] = value
    if "slide_notes" in notes and not result.get("slide_notes"):
        result["slide_notes"] = _coerce_slide_notes(notes["slide_notes"])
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
    description: str = "",
    context: str = "",
) -> dict:
    """Schema-valid notes built only from the raw timeline (no LLM required)."""
    context = context or f"{skill} {title} {description}"
    timeline = [filter_educational_item(item, context=context) for item in timeline or []]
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
                "code": [_format_code_item(t) for t in _dedupe_lines(group_texts) if _code_like(t)][:6],
            }
        )

    formulas_or_code = [_format_code_item(t) for t in _dedupe_lines(texts) if _code_like(t)][:12]

    planned_topics: list[str] = []
    if description and description.strip():
        lines = [line.strip().lstrip("*-1234567890.) ") for line in description.splitlines() if line.strip()]
        for l in lines:
            parts = re.split(r"[,;]+", l)
            for p in parts:
                p_clean = p.strip()
                if len(p_clean) >= 3 and p_clean not in planned_topics:
                    planned_topics.append(p_clean[:120])
    if not planned_topics:
        if title and title.strip():
            parts = re.split(r"[,:\-&]| and ", title)
            for p in parts:
                p_clean = p.strip()
                if len(p_clean) >= 3 and p_clean not in planned_topics:
                    planned_topics.append(p_clean[:120])
        for t in topics:
            t_title = t.get("title")
            if t_title and t_title not in planned_topics:
                planned_topics.append(t_title[:120])
    if not planned_topics and skill:
        planned_topics.append(f"{skill} fundamentals")

    plan_vs_covered = []
    for p_topic in planned_topics[:15]:
        p_norm = p_topic.lower()
        p_tokens = [tok for tok in re.findall(r"\w+", p_norm) if len(tok) >= 3]
        matched_item = None
        match_type = "none"

        for item in timeline or []:
            text_norm = _as_str(item.get("text")).lower()
            if not text_norm:
                continue
            matches = sum(1 for tok in p_tokens if tok in text_norm)
            if matches == len(p_tokens) and len(p_tokens) > 0:
                matched_item = item
                match_type = "full"
                break
            elif matches >= max(1, len(p_tokens) // 2):
                matched_item = item
                match_type = "partial"

        if matched_item and match_type == "full":
            t_str = _format_ms(matched_item.get("t_ms"))
            src = matched_item.get("source", "slide")
            evidence = f"Covered on {src} at {t_str}" if t_str else f"Covered on {src}"
            plan_vs_covered.append({"topic": p_topic, "status": "covered", "evidence": evidence})
        elif matched_item and match_type == "partial":
            t_str = _format_ms(matched_item.get("t_ms"))
            evidence = f"Partially discussed at {t_str}" if t_str else "Partially discussed"
            plan_vs_covered.append({"topic": p_topic, "status": "partially_covered", "evidence": evidence})
        else:
            plan_vs_covered.append({
                "topic": p_topic,
                "status": "not_covered",
                "evidence": "Not covered in captured slides or whiteboard."
            })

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

    lower_texts = [_as_str(t).lower() for t in texts]
    definitions = [t for t, low in zip(texts, lower_texts) if any(k in low for k in (" is a ", " is an ", " means ", " defined as "))][:10]
    step_by_step = [t for t in texts if re.match(r"^(step\s*\d+|\d+[\.\)])\s", _as_str(t), re.I)][:12]
    practical_examples = [t for t, low in zip(texts, lower_texts) if any(k in low for k in ("example", "e.g.", "for instance"))][:10]
    unclear_text = [t for t in texts if "[unclear]" in t.lower()][:10]
    code_outputs = _dedupe_lines([
        value
        for item in timeline or []
        for value in _as_list(item.get("code_output"))
    ])
    detailed_explanations: list[str] = []
    for topic in topics[:8]:
        topic_title = _as_str(topic.get("title")) or "Topic"
        topic_notes = _as_list(topic.get("notes"))
        if topic_notes:
            explanation = f"{topic_title}: {topic_notes[0]}"
            if len(topic_notes) > 1:
                explanation += f" The class also showed: {topic_notes[1]}"
            detailed_explanations.append(explanation)
    topic_explanations: list[dict] = []
    for topic in topics[:12]:
        topic_title = _as_str(topic.get("title")) or "Topic"
        topic_notes = _as_list(topic.get("notes"))
        topic_code = _as_list(topic.get("code"))
        simple_definition = next((d for d in definitions if _normalize_for_compare(topic_title) in _normalize_for_compare(d)), "")
        topic_explanations.append({
            "title": topic_title,
            "timestamp": _as_str(topic.get("timestamp")),
            "simple_definition": simple_definition or (topic_notes[0] if topic_notes else ""),
            "why_it_is_used": topic_notes[1] if len(topic_notes) > 1 else "",
            "how_it_works": " ".join(topic_notes[:4]),
            "syntax": topic_code[0] if topic_code else "",
            "simple_example": (topic_code or practical_examples)[0] if (topic_code or practical_examples) else "",
            "step_by_step": (step_by_step or topic_notes)[:5],
            "expected_output": code_outputs[0] if code_outputs else "",
            "real_world_application": "",
            "source_basis": _as_str(topic.get("timestamp")) or topic_title,
        })
    code_examples = [
        {
            "title": f"Example {idx + 1}",
            "code": code,
            "explanation": detailed_explanations[0] if detailed_explanations else "",
            "expected_output": code_outputs[0] if code_outputs else "",
            "output_explanation": "",
        }
        for idx, code in enumerate(formulas_or_code[:8])
    ]
    important_points = _dedupe_lines(key_concepts + definitions)[:8]
    quick_revision = _dedupe_lines(key_concepts + definitions)[:8]
    source_basis = _dedupe_lines([
        _as_str(item.get("title"))
        for item in timeline or []
        if _as_str(item.get("title"))
    ])[:10]

    return {
        "summary": summary,
        "learning_objectives": (planned_topics or key_concepts)[:5],
        "introduction": summary,
        "basic_concepts": definitions or key_concepts[:8],
        "topic_explanations": topic_explanations,
        "code_examples": code_examples,
        "important_points": important_points,
        "quick_revision": quick_revision,
        "practice_questions": _build_practice_questions(important_points, len(formulas_or_code)),
        "source_basis": source_basis,
        "key_concepts": key_concepts,
        "definitions": definitions,
        "detailed_explanations": detailed_explanations,
        "step_by_step": step_by_step,
        "practical_examples": practical_examples,
        "exam_points": key_concepts[:8],
        "supplementary_notes": [],
        "unclear_text": unclear_text,
        "conclusion": sentences[0] if sentences else "",
        "plan_vs_covered": plan_vs_covered,
        "topics": topics,
        "formulas_or_code": formulas_or_code,
        "hints": hints,
        "common_mistakes": [],
        "revision_questions": revision_questions,
        "next_steps": next_steps,
    }


_GEMINI_DISABLED = False


def _gemini_available() -> bool:
    global _GEMINI_DISABLED
    if _GEMINI_DISABLED:
        return False
    key = (getattr(settings, "gemini_api_key", "") or "").strip()
    return bool(key) and key not in {
        "your_gemini_api_key_here",
        "CHANGE_ME",
        "REPLACE_ME",
    }


def _resolve_llm_providers(remaining_seconds: Optional[float] = None) -> list[str]:
    requested = (getattr(settings, "notes_llm_provider", "auto") or "auto").strip().lower()
    if requested == "gemini":
        return ["gemini"] if _gemini_available() else []
    if requested == "ollama":
        min_sec = float(getattr(settings, "notes_ollama_min_seconds", 60) or 60)
        if remaining_seconds is not None and remaining_seconds < min_sec:
            logger.info("[notes][llm] Skipping Ollama: remaining time %.1fs < min %ds", remaining_seconds, int(min_sec))
            return []
        return ["ollama"]
    providers: list[str] = []
    if _gemini_available():
        providers.append("gemini")
    min_sec = float(getattr(settings, "notes_ollama_min_seconds", 60) or 60)
    if remaining_seconds is None or remaining_seconds >= min_sec:
        providers.append("ollama")
    else:
        logger.info("[notes][llm] Skipping Ollama fallback: remaining time %.1fs < min %ds", remaining_seconds, int(min_sec))
    return providers


def _safe_resolve_llm_providers(rem: Optional[float] = None) -> list[str]:
    try:
        return _resolve_llm_providers(rem)
    except TypeError:
        return _resolve_llm_providers()


async def _call_gemini(prompt: str, *, temperature: float = 0.2) -> Optional[str]:
    global _GEMINI_DISABLED
    if _GEMINI_DISABLED:
        return None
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
        err_msg = str(exc)
        if any(tok in err_msg for tok in ("API_KEY_INVALID", "400", "PERMISSION_DENIED", "403", "Invalid API key", "API key not valid", "API_KEY")):
            logger.warning("[notes][llm] Gemini API key is invalid (%s); disabling Gemini provider for session", exc)
            _GEMINI_DISABLED = True
        else:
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
    tracker: Optional[Any] = None,
    deadline: Optional[Any] = None,
    description: str = "",
) -> dict:
    """Map-reduce the class timeline into strict structured notes.

    The job never fails because an LLM is missing: the deterministic fallback is
    always schema-valid and built only from the raw timeline.
    """
    fallback = build_deterministic_notes(skill=skill, title=title, timeline=timeline, description=description)
    if deadline and deadline.remaining() <= (deadline.reserve_for_render + 2.0):
        logger.info("[notes][summarize] Time budget critical; using instant deterministic notes.")
        deadline.deadline_hit = True
        fallback["generated_by"] = "deterministic"
        fallback["model"] = "deterministic"
        return fallback

    providers = _safe_resolve_llm_providers(deadline.remaining() if deadline else None)
    if not timeline or not providers:
        fallback["generated_by"] = "fallback"
        fallback["model"] = "deterministic"
        return fallback

    chunks = _chunk_timeline(timeline)
    summaries: list[str] = []
    provider_is_ollama = bool(providers == ["ollama"])
    short_timeline = bool(len(timeline) <= 30)
    tight_time = bool(deadline and deadline.remaining() < 25.0)

    if len(chunks) > 1 and not provider_is_ollama and not short_timeline and not tight_time:
        sem = asyncio.Semaphore(max(1, int(getattr(settings, "gemini_concurrency", 3) or 3)))

        async def _map_one(idx: int, chunk: dict) -> list[str]:
            async with sem:
                prompt = MAP_PROMPT.format(
                    start=_format_ms(chunk.get("start")),
                    end=_format_ms(chunk.get("end")),
                    chunk=chunk.get("text") or "",
                )
                text = None
                t_map0 = time.perf_counter()
                used_provider = None
                for provider in providers:
                    text = await _generate_with_provider(provider, prompt, temperature=0.15)
                    if text:
                        used_provider = provider
                        break
                map_dur = time.perf_counter() - t_map0
                if tracker is not None:
                    tracker.add("llm_map", map_dur)
                    tracker.log_stage("llm_map", map_dur, f"chunk={idx + 1}/{len(chunks)} provider={used_provider or 'none'}")
                if text:
                    return _parse_bullets(text)
                logger.warning("[notes][summarize] map chunk %d failed for all providers", idx)
                return []

        map_results = await asyncio.gather(*[_map_one(idx, c) for idx, c in enumerate(chunks)])
        for bullets in map_results:
            summaries.extend(bullets)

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
        t_red0 = time.perf_counter()
        raw = await _generate_with_provider(provider, prompt, json_mode=True, temperature=0.15)
        red_dur = time.perf_counter() - t_red0
        if tracker is not None:
            tracker.add("llm_reduce", red_dur)
            tracker.log_stage("llm_reduce", red_dur, f"provider={provider}")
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
            t_rep0 = time.perf_counter()
            repaired_raw = await _generate_with_provider(
                provider, repair, json_mode=True, temperature=0.1
            )
            rep_dur = time.perf_counter() - t_rep0
            if tracker is not None:
                tracker.add("json_repair", rep_dur)
                tracker.log_stage("json_repair", rep_dur, f"provider={provider}")
            repaired = _parse_notes_json(repaired_raw) if repaired_raw else None
            normalized = validate_notes_payload(repaired) if repaired else None
            if normalized is None:
                last_error = f"{provider} returned invalid JSON after repair"
                continue

        merged = dict(normalized)
        for key in (
            "summary",
            "key_concepts",
            "plan_vs_covered",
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


def _check_frame_duplicate_or_blank(raw_bytes: bytes, prev_thumb: Optional[Any]) -> tuple[bool, Optional[Any]]:
    """Return (skip, current_thumb). Checks 32x32 thumbnail variance and delta."""
    try:
        from PIL import Image
        import numpy as np

        with Image.open(io.BytesIO(raw_bytes)) as img:
            small = img.convert("L").resize((32, 32), Image.Resampling.BILINEAR)
            arr = np.array(small, dtype=np.float32)

        # Blank frame check (low variance across pixels)
        if np.var(arr) < 12.0:
            return True, arr

        # Duplicate frame check
        if prev_thumb is not None:
            diff = np.mean(np.abs(arr - prev_thumb))
            if diff < 4.5:
                return True, arr

        return False, arr
    except Exception:
        return False, None


def _init_easyocr_detail(langs: list[str]):
    import easyocr  # type: ignore
    import numpy as np
    from PIL import Image

    reader = easyocr.Reader(langs, gpu=False, verbose=False)

    def _run(raw_bytes: bytes) -> list[dict]:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            max_px = int(getattr(settings, "notes_ocr_max_px", 1280) or 1280)
            w, h = img.size
            if w > max_px or h > max_px:
                scale = min(max_px / w, max_px / h)
                img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.BILINEAR)
            array = np.array(img.convert("RGB"))
        results = reader.readtext(array, detail=1, paragraph=True)
        lines: list[dict] = []
        for result in results:
            if not isinstance(result, (list, tuple)) or len(result) < 2:
                continue
            text = re.sub(r"\s+", " ", str(result[1] or "")).strip()
            confidence = 1.0
            if len(result) >= 3:
                try:
                    confidence = float(result[2])
                except (TypeError, ValueError):
                    confidence = 1.0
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
    tracker: Optional[Any] = None,
    deadline: Optional[Any] = None,
    budget: Optional[float] = None,
) -> list[dict]:
    """OCR screen + whiteboard snapshots, drop low confidence, fuzzy-dedupe."""
    threshold = (
        float(min_confidence)
        if min_confidence is not None
        else float(getattr(settings, "notes_ocr_min_confidence", 0.35) or 0.35)
    )
    t_load0 = time.perf_counter()
    _ensure_ocr_detail_engine()
    if tracker is not None:
        tracker.add("ocr_load", time.perf_counter() - t_load0)

    # Uniformly cap frames across session if snapshot count exceeds notes_max_ocr_frames
    all_snapshots = [s for s in (snapshot_images or []) if isinstance(s, dict) and s.get("bytes")]
    max_frames = max(1, int(getattr(settings, "notes_max_ocr_frames", 12) or 12))
    if len(all_snapshots) > max_frames:
        step = len(all_snapshots) / float(max_frames)
        sampled = [all_snapshots[int(i * step)] for i in range(max_frames)]
    else:
        sampled = list(all_snapshots)

    # Process newest / most recent frames first so final board/slide state is prioritized
    sampled.reverse()

    t_ocr0 = time.perf_counter()
    items: list[dict] = []
    prev_thumb = None
    processed_count = 0

    for img in sampled:
        if deadline and deadline.remaining() <= deadline.reserve_for_render:
            logger.warning("[notes][ocr] deadline reached; early stop with %d items", len(items))
            deadline.deadline_hit = True
            break
        if budget is not None and (time.perf_counter() - t_ocr0) >= budget:
            logger.warning("[notes][ocr] OCR budget (%.1fs) exceeded; early stop with %d items", budget, len(items))
            deadline.deadline_hit = True
            break

        raw = img.get("bytes") or b""
        if not raw:
            continue
        skip, thumb = _check_frame_duplicate_or_blank(raw, prev_thumb)
        if skip:
            logger.debug("[notes][ocr] skipping duplicate or blank frame")
            continue
        prev_thumb = thumb
        processed_count += 1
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

    ocr_dur = time.perf_counter() - t_ocr0
    avg_ms = round((ocr_dur * 1000) / max(1, processed_count), 1)
    if tracker is not None:
        tracker.add("ocr", ocr_dur)
        tracker.set("ocr_frame_count", processed_count)
        tracker.set("ocr_ms_per_frame", avg_ms)
        tracker.log_stage("ocr", ocr_dur, f"frames={processed_count} avg_ms_per_frame={avg_ms}")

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

def _probe_audio_duration_seconds(path: str, tracker: Optional[Any] = None) -> Optional[float]:
    t0 = time.perf_counter()
    duration: Optional[float] = None
    try:
        import wave
        with wave.open(path, "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if rate > 0:
                duration = frames / float(rate)
    except Exception:
        pass

    if duration is None:
        try:
            from app.services import video_processing

            ffprobe = video_processing._find_ffprobe()  # noqa: SLF001 - reuse Phase 2 helper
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
            process = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=max(1, int(getattr(settings, "ffprobe_timeout_seconds", 20) or 20)),
                shell=False,
            )
            if process.returncode == 0:
                duration = float((process.stdout or b"").decode("utf-8", errors="ignore").strip())
        except Exception:
            pass

    probe_dur = time.perf_counter() - t0
    if tracker is not None:
        tracker.add("ffprobe", probe_dur)
        if duration is not None:
            tracker.set("whisper_audio_duration", round(duration, 2))
    return duration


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


def _is_audio_silent(audio_path: str, silence_threshold_rms: float = 60.0) -> bool:
    """Fast check: return True if 16-bit PCM WAV has RMS amplitude below threshold."""
    try:
        import wave
        with wave.open(audio_path, "rb") as wf:
            if wf.getsampwidth() != 2:
                return False
            frames = wf.readframes(min(160000, wf.getnframes()))
            if not frames:
                return True
            import numpy as np
            samples = np.frombuffer(frames, dtype=np.int16)
            rms = np.sqrt(np.mean(samples.astype(np.float32) ** 2))
            return bool(rms < silence_threshold_rms)
    except Exception:
        return False


def _transcribe_blocking(audio_path: str, tracker: Optional[Any] = None) -> dict:
    """Blocking Whisper transcription with faster-whisper support and openai-whisper fallback."""
    from app.services import video_processing

    # Quick silence check
    if _is_audio_silent(audio_path):
        logger.debug("[notes][whisper] audio %s is silent; skipping transcription.", audio_path)
        return {"segments": []}

    backend = (getattr(settings, "whisper_backend", "faster") or "faster").strip().lower()
    model_name = getattr(settings, "whisper_model", "small") or "small"
    compute_type = getattr(settings, "whisper_compute_type", "int8") or "int8"

    if backend != "openai":
        try:
            t_load0 = time.perf_counter()
            fw_model = video_processing.get_faster_whisper_model(model_name, compute_type=compute_type)
            load_dur = time.perf_counter() - t_load0
            if tracker is not None:
                tracker.add("whisper_load", load_dur)
                tracker.log_stage("whisper_load", load_dur, f"backend=faster model={model_name}")

            t_inf0 = time.perf_counter()
            beam_size = int(getattr(settings, "whisper_beam_size", 1) or 1)
            vad_filter = bool(getattr(settings, "whisper_vad_filter", True))
            condition_on_previous_text = bool(getattr(settings, "whisper_condition_on_previous_text", False))
            lang = getattr(settings, "whisper_language", None) or None

            segments_iter, info = fw_model.transcribe(
                audio_path,
                beam_size=beam_size,
                vad_filter=vad_filter,
                condition_on_previous_text=condition_on_previous_text,
                language=lang,
            )
            raw_segments = []
            for seg in segments_iter:
                raw_segments.append({
                    "start": seg.start,
                    "end": seg.end,
                    "text": seg.text,
                    "avg_logprob": getattr(seg, "avg_logprob", 0.0),
                    "no_speech_prob": getattr(seg, "no_speech_prob", 0.0),
                })
            inf_dur = time.perf_counter() - t_inf0
            if tracker is not None:
                tracker.add("transcribing", inf_dur)
            return {"segments": raw_segments, "language": getattr(info, "language", None)}
        except Exception as exc:
            logger.warning("[notes][whisper] faster-whisper failed (%s); falling back to openai-whisper: %s", model_name, exc)

    # Fallback to openai-whisper
    t_load0 = time.perf_counter()
    model = video_processing.get_whisper_model(model_name)
    load_dur = time.perf_counter() - t_load0
    if tracker is not None:
        tracker.add("whisper_load", load_dur)
        tracker.log_stage("whisper_load", load_dur, f"backend=openai model={model_name}")

    t_inf0 = time.perf_counter()
    result = model.transcribe(
        audio_path,
        language=None,
        task="transcribe",
        condition_on_previous_text=False,
        verbose=False,
        temperature=0.0,
        word_timestamps=False,
    )
    inf_dur = time.perf_counter() - t_inf0
    if tracker is not None:
        tracker.add("transcribing", inf_dur)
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


async def transcribe_audio_file(
    audio_path: str,
    tracker: Optional[Any] = None,
    deadline: Optional[Any] = None,
) -> list[dict]:
    """Transcribe a 16 kHz mono WAV, chunking long audio and filtering noise."""
    duration = await asyncio.to_thread(_probe_audio_duration_seconds, audio_path, tracker)
    chunk_seconds = max(60, int(getattr(settings, "notes_whisper_chunk_seconds", 600) or 600))

    if not duration or duration <= chunk_seconds:
        result = await asyncio.to_thread(_transcribe_blocking, audio_path, tracker)
        if tracker is not None and duration:
            inf_sec = tracker.get("transcribing", 0.0)
            if inf_sec > 0:
                rtf = round(inf_sec / max(0.1, duration), 3)
                tracker.set("whisper_real_time_factor", rtf)
                tracker.log_stage("whisper_inference", inf_sec, f"rtf={rtf} audio_duration={round(duration, 2)}s")
        return _filter_whisper_segments(result.get("segments") or [])

    segments: list[dict] = []
    start = 0.0
    while start < duration:
        if deadline and deadline.remaining() <= deadline.reserve_for_render:
            logger.warning("[notes][whisper] deadline reached during transcription; keeping %d segments", len(segments))
            deadline.deadline_hit = True
            break
        length = min(float(chunk_seconds), duration - start)
        chunk_path = None
        try:
            chunk_path = await asyncio.to_thread(_extract_audio_chunk, audio_path, start, length)
            result = await asyncio.to_thread(_transcribe_blocking, chunk_path, tracker)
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
    if not segments and (not deadline or deadline.remaining() > deadline.reserve_for_render):
        # Last-resort whole-file transcription (some containers fail to seek).
        result = await asyncio.to_thread(_transcribe_blocking, audio_path, tracker)
        segments = _filter_whisper_segments(result.get("segments") or [])
    if tracker is not None and duration:
        inf_sec = tracker.get("transcribing", 0.0)
        if inf_sec > 0:
            rtf = round(inf_sec / max(0.1, duration), 3)
            tracker.set("whisper_real_time_factor", rtf)
            tracker.log_stage("whisper_inference", inf_sec, f"rtf={rtf} audio_duration={round(duration, 2)}s")
    return segments


async def transcribe_session_recording(
    ls: Any,
    tracker: Optional[Any] = None,
    deadline: Optional[Any] = None,
) -> tuple[list[dict], Optional[str]]:
    """Return ``(segments, warning)``; a warning explains why audio was skipped."""
    # Check incremental transcription cache first
    cached = get_cached_session_transcripts(str(getattr(ls, "id", "")))
    if cached:
        logger.info("[notes][whisper] Using %d incrementally cached segments for session %s", len(cached), getattr(ls, "id", "?"))
        if tracker is not None:
            tracker.set("whisper_incremental_cached_segments", len(cached))
            tracker.log_stage("whisper_incremental", 0.0, f"segments={len(cached)}")
        return cached, None

    if not getattr(ls, "recording_file_id", None):
        return [], "No recording was captured for this session, so audio notes were skipped."
    if getattr(ls, "recording_has_audio", None) is False:
        return [], "The recording has no audio track, so the transcript was skipped."

    from app.services import video_processing

    video_path = audio_path = None
    try:
        t_dl = time.perf_counter()
        video_path = await video_processing.download_recording_to_temp(str(ls.id))
        if tracker is not None:
            tracker.add("download_recording", time.perf_counter() - t_dl)

        t_ext = time.perf_counter()
        extract_timeout = float(getattr(settings, "notes_extract_timeout_seconds", 120) or 120)
        try:
            audio_path = await asyncio.wait_for(
                video_processing.extract_audio_from_video(video_path),
                timeout=extract_timeout,
            )
        except asyncio.TimeoutError:
            raise RuntimeError(f"FFmpeg audio extraction timed out after {extract_timeout}s")
        ext_dur = time.perf_counter() - t_ext
        if tracker is not None:
            tracker.add("ffmpeg_audio_extract", ext_dur)
            tracker.log_stage("ffmpeg_extract", ext_dur)

        segments = await transcribe_audio_file(audio_path, tracker=tracker, deadline=deadline)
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


def _parse_datetime(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        raw = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _snapshot_file_id(snap: Any) -> str:
    if not isinstance(snap, dict):
        return ""
    for key in ("file_id", "gridfs_file_id", "_id"):
        value = snap.get(key)
        if value:
            return str(value)
    return ""


def _snapshot_sort_key(snap: dict, ls: Any = None) -> tuple[int, int, int, str]:
    t_ms = snap.get("t_offset_ms")
    if isinstance(t_ms, (int, float)):
        return (0, int(t_ms), 0, _snapshot_file_id(snap))

    offset_seconds = snap.get("offset_seconds")
    if isinstance(offset_seconds, (int, float)):
        return (0, int(float(offset_seconds) * 1000), 1, _snapshot_file_id(snap))

    captured = _parse_datetime(snap.get("captured_at") or snap.get("uploadDate"))
    if captured is not None:
        class_started = _parse_datetime(getattr(ls, "class_started_at", None))
        if class_started is not None:
            return (0, max(0, int((captured - class_started).total_seconds() * 1000)), 2, _snapshot_file_id(snap))
        return (1, int(captured.timestamp() * 1000), 2, _snapshot_file_id(snap))

    try:
        sequence = int(snap.get("sequence") or snap.get("sequence_number") or 0)
    except (TypeError, ValueError):
        sequence = 0
    return (2, sequence, 3, _snapshot_file_id(snap))


def _gridfs_snapshot_entry(doc: dict, session_id: str) -> Optional[dict]:
    if not isinstance(doc, dict):
        return None
    metadata = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
    kind = metadata.get("kind")
    filename = str(doc.get("filename") or "")
    file_id = doc.get("_id") or doc.get("file_id")
    if not file_id:
        return None
    if kind is not None and str(kind).lower() != "snapshot":
        return None
    metadata_session = metadata.get("session_id")
    if metadata_session is not None and str(metadata_session) != session_id:
        return None
    filename_match = bool(
        re.search(rf"snapshot_(?:screen|whiteboard)_{re.escape(session_id)}_", filename)
    )
    if not filename_match and metadata_session is None and kind is None:
        return None
    if not filename.startswith("snapshot_") and kind is None:
        return None

    snap_type = metadata.get("type") or metadata.get("source")
    if not snap_type:
        match = re.match(r"^snapshot_(screen|whiteboard)_", filename)
        snap_type = match.group(1) if match else "screen"
    t_ms = metadata.get("t_offset_ms")
    try:
        t_ms = int(t_ms) if t_ms is not None else None
    except (TypeError, ValueError):
        t_ms = None
    offset_seconds = metadata.get("offset_seconds")
    try:
        offset_seconds = float(offset_seconds) if offset_seconds is not None else None
    except (TypeError, ValueError):
        offset_seconds = None
    if t_ms is None and offset_seconds is not None:
        t_ms = int(offset_seconds * 1000)
    return {
        "file_id": str(file_id),
        "id": str(file_id),
        "session_id": session_id,
        "type": str(snap_type),
        "source": str(metadata.get("source") or snap_type),
        "capture_source": metadata.get("capture_source") or "auto",
        "capture_role": metadata.get("capture_role") or "teacher",
        "label": metadata.get("label") or "",
        "sequence": metadata.get("sequence"),
        "offset_seconds": offset_seconds,
        "t_offset_ms": t_ms,
        "captured_at": metadata.get("captured_at"),
        "uploadDate": doc.get("uploadDate"),
        "storage_source": "gridfs_metadata",
    }


async def _find_gridfs_snapshot_entries(session_id: Any) -> list[dict]:
    sid = str(session_id or "")
    if not sid:
        return []
    from bson import ObjectId
    from app.core.database import get_gridfs_bucket

    bucket = get_gridfs_bucket()
    if bucket is None or not hasattr(bucket, "find"):
        return []

    query: dict[str, Any] = {"$or": [{"metadata.session_id": sid}]}
    try:
        query["$or"].append({"metadata.session_id": ObjectId(sid)})
    except Exception:
        pass
    query["$or"].append({"filename": {"$regex": rf"^snapshot_(?:screen|whiteboard)_{re.escape(sid)}_"}})

    limit = max(100, int(getattr(settings, "max_snapshots_per_session", 600) or 600) + 50)
    try:
        cursor = bucket.find(query)
        if hasattr(cursor, "sort"):
            try:
                cursor = cursor.sort("uploadDate", 1)
            except Exception:
                pass
        if hasattr(cursor, "to_list"):
            docs = await cursor.to_list(length=limit)
        elif hasattr(cursor, "__aiter__"):
            docs = []
            async for doc in cursor:
                docs.append(doc)
                if len(docs) >= limit:
                    break
        else:
            docs = list(cursor)[:limit]
    except Exception as exc:
        logger.warning("[notes] GridFS snapshot lookup failed for session %s: %s", sid, exc)
        return []

    entries: list[dict] = []
    for doc in docs or []:
        entry = _gridfs_snapshot_entry(doc, sid)
        if entry is not None:
            entries.append(entry)
    return entries


async def load_snapshot_images_for_notes(ls: Any) -> list[dict]:
    session_id = getattr(ls, "id", None)
    logger.info("[NOTES] Session ID: %s", session_id)

    embedded_snapshots: list[dict] = []
    for snap in getattr(ls, "screen_snapshots", None) or []:
        if not isinstance(snap, dict):
            continue
        snap_session = snap.get("session_id")
        if snap_session is not None and str(snap_session) != str(session_id):
            continue
        if not _snapshot_file_id(snap):
            continue
        entry = dict(snap)
        entry["storage_source"] = "session_document"
        embedded_snapshots.append(entry)

    gridfs_snapshots = await _find_gridfs_snapshot_entries(session_id)

    merged: dict[str, dict] = {}
    for entry in gridfs_snapshots + embedded_snapshots:
        file_id = _snapshot_file_id(entry)
        if not file_id:
            continue
        existing = merged.get(file_id)
        if existing is None:
            merged[file_id] = entry
        else:
            combined = dict(existing)
            combined.update({k: v for k, v in entry.items() if v not in (None, "") or k not in combined})
            combined["storage_source"] = "session_document+gridfs_metadata"
            merged[file_id] = combined

    snapshots = sorted(merged.values(), key=lambda s: _snapshot_sort_key(s, ls))
    logger.info(
        "[NOTES] Snapshots found: %d (session_document=%d gridfs_metadata=%d)",
        len(snapshots), len(embedded_snapshots), len(gridfs_snapshots),
    )

    images: list[dict] = []
    for snap in snapshots:
        file_id = _snapshot_file_id(snap)
        raw = await _read_gridfs_bytes_by_id(file_id)
        if not raw:
            logger.warning("[notes] snapshot %s for session %s could not be read from GridFS", file_id, session_id)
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
                "file_id": file_id,
                "captured_at": snap.get("captured_at"),
                "source": snap.get("source") or snap.get("type") or "screen",
                "storage_source": snap.get("storage_source"),
            }
        )
    images.sort(key=lambda s: _snapshot_sort_key({**s, "t_offset_ms": s.get("t_offset_ms")}, ls))
    logger.info("[NOTES] Snapshot images retrieved: %d", len(images))
    return images


async def load_presentation_extraction(ls: Any) -> Optional[dict]:
    """Read and extract the teacher's original PPTX/PDF, when one was uploaded."""
    file_id = getattr(ls, "presentation_file_id", None)
    filename = getattr(ls, "presentation_filename", "") or ""
    if not file_id:
        return None
    try:
        raw = await _read_gridfs_bytes_by_id(file_id)
        if not raw:
            logger.warning("[notes] presentation %s could not be read from storage", file_id)
            return None
        from app.services.presentation_content import extract_presentation_content

        extraction = extract_presentation_content(filename, raw)
        extraction["file_id"] = str(file_id)
        return extraction
    except Exception as exc:
        logger.warning("[notes] could not extract uploaded presentation: %s", exc)
        return None


_PLACEHOLDER_PATTERNS = (
    "no specific slide",
    "no slide or whiteboard content",
    "no specific content was provided",
    "content was not provided",
    "no content was provided",
    "(none)",
)


def is_placeholder_text(value: Any) -> bool:
    text = _as_str(value).strip().lower()
    if not text:
        return True
    return any(pattern in text for pattern in _PLACEHOLDER_PATTERNS)


def validate_extracted_content(
    *,
    raw_snapshots: list[dict],
    presentation: Optional[dict],
    timeline_items: list[dict],
    analyzed_image_count: int,
    context: str = "",
) -> dict:
    """Quantify what was really captured before allowing a PDF to be generated."""
    screen_snapshots = [s for s in raw_snapshots if (s.get("type") or "screen") != "whiteboard"]
    wb_snapshots = [s for s in raw_snapshots if (s.get("type") or "screen") == "whiteboard"]
    uploaded = [s for s in raw_snapshots if s.get("file_id") or s.get("bytes")]
    source_slides = int((presentation or {}).get("slide_count") or 0)
    source_paragraphs = sum(
        len(slide.get("bullets") or []) + len(slide.get("tables") or [])
        for slide in (presentation or {}).get("slides") or []
        if isinstance(slide, dict)
    )

    visual_text_items = [
        item for item in timeline_items
        if item.get("source") in ("screen", "whiteboard")
        and any(filter_educational_text(item.get(key), context=context).strip() for key in ("text", "title"))
    ]
    noise_filtered_items = sum(
        1 for item in timeline_items
        if item.get("source") in ("screen", "whiteboard")
        and any(_as_str(item.get(key)).strip() for key in ("text", "title"))
        and not item.get("off_topic")
        and not any(filter_educational_text(item.get(key), context=context).strip() for key in ("text", "title"))
    )
    meaningful_text = bool(
        source_slides > 0 and source_paragraphs > 0
    ) or bool(visual_text_items)

    stats = {
        "snapshots_captured": len(raw_snapshots),
        "snapshots_uploaded": len(uploaded),
        "screen_snapshots": len(screen_snapshots),
        "whiteboard_snapshots": len(wb_snapshots),
        "images_analyzed": int(analyzed_image_count),
        "source_slides": source_slides,
        "source_paragraphs": source_paragraphs,
        "source_filename": _as_str((presentation or {}).get("filename")),
        "has_source_presentation": bool(presentation),
        "meaningful_content_items": len(visual_text_items) + source_slides,
        "noise_filtered_items": noise_filtered_items,
        "has_meaningful_text": meaningful_text,
    }
    stats["is_valid"] = bool(meaningful_text)
    return stats


def validate_notes_quality(notes: dict, context: str = "") -> dict:
    source = notes if isinstance(notes, dict) else {}
    strings: list[str] = []
    for key in (
        "summary", "introduction", "conclusion", "learning_objectives", "basic_concepts",
        "important_points", "quick_revision", "source_basis", "key_concepts", "definitions",
        "detailed_explanations", "step_by_step", "practical_examples", "exam_points",
        "supplementary_notes", "common_mistakes", "next_steps", "screen_share_content",
    ):
        strings.extend(filter_educational_lines(source.get(key), context=context))
    for key in ("topics", "topic_explanations", "code_examples", "slide_notes"):
        for item in source.get(key) or []:
            if not isinstance(item, dict):
                continue
            for value in item.values():
                if isinstance(value, str):
                    strings.extend(filter_educational_lines(value, context=context))
                elif isinstance(value, list):
                    strings.extend(filter_educational_lines(value, context=context))
    for item in source.get("practice_questions") or []:
        if isinstance(item, dict):
            strings.extend(filter_educational_lines([item.get("question"), item.get("hint")], context=context))

    meaningful = [line for line in strings if len(line.strip()) >= 4]
    noise_hits = [line for line in meaningful if _noise_reason(line, context)]
    placeholder_hits = [line for line in meaningful if is_placeholder_text(line)]
    repeated_lines = len(meaningful) - len(_dedupe_similar_lines(meaningful))
    has_core = any(source.get(key) for key in (
        "learning_objectives", "topic_explanations", "detailed_explanations", "topics", "slide_notes"
    ))
    has_revision = any(source.get(key) for key in (
        "quick_revision", "revision_questions", "practice_questions", "important_points"
    ))
    has_conclusion = bool(_as_str(source.get("conclusion")).strip())

    issues: list[str] = []
    if not has_core:
        issues.append("No structured topic explanations were generated.")
    if not has_revision:
        issues.append("No revision or practice material was generated.")
    if not has_conclusion:
        issues.append("No conclusion was generated.")
    if noise_hits:
        issues.append(f"{len(noise_hits)} non-educational log-like line(s) remained in the notes.")
    if placeholder_hits:
        issues.append(f"{len(placeholder_hits)} placeholder line(s) remained in the notes.")
    if repeated_lines > max(2, len(meaningful) // 5):
        issues.append(f"{repeated_lines} repeated line(s) remained in the notes.")

    return {
        "is_acceptable": not issues,
        "issues": issues,
        "warnings": issues[:3],
        "meaningful_lines": len(meaningful),
        "noise_hits": len(noise_hits),
        "placeholder_hits": len(placeholder_hits),
        "repeated_lines": repeated_lines,
    }


async def _set_notes_stage(session_id: Any, stage: str, tracker: Optional[Any] = None) -> None:
    try:
        from app.models.live_session import LiveSession

        oid = _validate_session_id(session_id)
        update_fields: dict[str, Any] = {
            "notes_stage": stage,
            "notes_heartbeat_at": datetime.utcnow(),
            "updated_at": datetime.utcnow(),
        }
        if tracker is not None:
            update_fields["notes_timings"] = tracker.to_dict()
        await LiveSession.get_motor_collection().update_one(
            {"_id": oid, "notes_status": "processing"},
            {"$set": update_fields},
        )
    except Exception:
        logger.debug("[notes] could not update stage %s", stage, exc_info=True)


def _populate_notes_fields(
    notes: dict,
    *,
    ls: Any,
    timeline: list[dict],
    sources: dict,
    warnings: list[str],
    transcript_segments: list[dict],
    ocr_items: list[dict],
) -> dict:
    enriched = dict(notes)
    enriched["timeline"] = timeline
    enriched["sources"] = sources
    enriched["warnings"] = warnings
    enriched["transcript_available"] = bool(transcript_segments)
    enriched["screen_share_content"] = build_screen_bullets(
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
    enriched["whiteboard_content"] = "\n".join(whiteboard_lines)
    enriched["questions_asked"] = _dedupe_lines(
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
    schema_context = " ".join(filter(None, [
        _as_str(getattr(ls, "skill", "")),
        _as_str(getattr(ls, "title", "")),
        _as_str(getattr(ls, "description", "") or getattr(ls, "agenda", "")),
    ]))
    return ensure_notes_schema(enriched, context=schema_context)


def _sample_frames_preserving_ends(frames: list[dict], max_frames: int) -> list[dict]:
    if len(frames) <= max_frames:
        return list(frames)
    if max_frames <= 1:
        return [frames[0]]
    if max_frames == 2:
        return [frames[0], frames[-1]]

    n = len(frames)
    indices = [0]
    for i in range(1, max_frames - 1):
        idx = int(round(i * (n - 1) / float(max_frames - 1)))
        if idx not in indices:
            indices.append(idx)
    if (n - 1) not in indices:
        indices.append(n - 1)
    while len(indices) < max_frames:
        for k in range(n):
            if k not in indices:
                indices.append(k)
                break
        indices.sort()
    indices = indices[:max_frames]
    indices[0] = 0
    indices[-1] = n - 1
    return [frames[i] for i in indices]


def deduplicate_and_sample_frames(
    snapshot_images: list[dict],
    max_frames: Optional[int] = None,
    diff_threshold: float = 4.5,
) -> list[dict]:
    """Dedupe frames (keep only changed/slide transitions), cap at NOTES_MAX_FRAMES (default 30),
    preferring last frame of each stable slide run."""
    if not snapshot_images:
        return []

    max_frames = int(max_frames if max_frames is not None else (getattr(settings, "notes_max_frames", 40) or 40))
    from PIL import Image
    import numpy as np

    runs: list[list[dict]] = []
    current_run: list[dict] = []
    prev_thumb = None
    prev_type = None

    for snap in snapshot_images:
        raw = snap.get("bytes") or b""
        if not raw:
            continue
        try:
            with Image.open(io.BytesIO(raw)) as img:
                small = img.convert("L").resize((32, 32), Image.Resampling.BILINEAR)
                arr = np.array(small, dtype=np.float32)
            if np.var(arr) < 12.0:
                continue
        except Exception:
            continue

        snap_type = snap.get("type") or "screen"
        if prev_thumb is not None and prev_type == snap_type:
            diff = float(np.mean(np.abs(arr - prev_thumb)))
            if diff < diff_threshold:
                current_run.append(snap)
                prev_thumb = arr
                continue

        if current_run:
            runs.append(current_run)
        current_run = [snap]
        prev_thumb = arr
        prev_type = snap_type

    if current_run:
        runs.append(current_run)

    # Prefer the last frame of each stable run
    selected = [run[-1] for run in runs if run]

    if not selected and snapshot_images:
        first_valid = next((s for s in snapshot_images if isinstance(s, dict) and s.get("bytes")), None)
        last_valid = next((s for s in reversed(snapshot_images) if isinstance(s, dict) and s.get("bytes")), None)
        if first_valid is not None:
            logger.warning(
                "[notes] all snapshot frames were filtered as blank/duplicate; keeping %d fallback frame(s) for OCR",
                1 if last_valid is first_valid else 2,
            )
            selected = [first_valid] if last_valid is first_valid else [first_valid, last_valid]

    return _sample_frames_preserving_ends(selected, max_frames)


def is_off_topic_frame(
    text: str,
    skill: str = "",
    title: str = "",
    description: str = "",
    threshold: Optional[float] = None,
) -> bool:
    """Return True if frame text is clearly off-topic desktop, ads, notifications, or social tabs."""
    if not text or not text.strip():
        return False
    lowered = text.lower()
    off_topic_indicators = [
        "recycle bin",
        "desktop wallpaper",
        "taskbar",
        "windows notification",
        "youtube ad",
        "advertisement",
        "inbox (",
        "gmail - inbox",
        "facebook",
        "instagram",
        "twitter.com",
        "x.com",
        "reddit.com",
        "netflix",
        "spotify",
    ]
    for ind in off_topic_indicators:
        if ind in lowered:
            return True

    th = float(threshold if threshold is not None else (getattr(settings, "notes_relevance_threshold", 0.25) or 0.25))
    context = f"{skill} {title} {description}".lower()
    context_tokens = set(re.findall(r"\w{3,}", context))
    text_tokens = set(re.findall(r"\w{3,}", lowered))
    if not text_tokens:
        return False

    overlap = len(text_tokens & context_tokens)
    ratio = overlap / float(len(text_tokens))
    if ratio < th and any(
        browser_word in lowered
        for browser_word in ("new tab", "google chrome", "bookmarks bar", "downloads", "untitled")
    ):
        return True

    return False


_FRAME_EXTRACTION_CACHE: dict[str, dict] = {}
_FRAME_CACHE_LOCK = threading.Lock()


def get_cached_frame_extraction(sha256_hash: str) -> Optional[dict]:
    with _FRAME_CACHE_LOCK:
        cached = _FRAME_EXTRACTION_CACHE.get(sha256_hash)
        if cached is not None:
            return dict(cached)
    return None


def set_cached_frame_extraction(sha256_hash: str, data: dict) -> None:
    with _FRAME_CACHE_LOCK:
        _FRAME_EXTRACTION_CACHE[sha256_hash] = dict(data)


_FRAME_TEXT_FIELDS = (
    "slide_title", "paragraphs", "bullets", "definitions", "code", "code_output",
    "examples", "tables", "formulas", "technical_terms", "diagram_description",
    "handwriting_text",
)


def normalize_frame_extraction(data: dict, context: str = "") -> dict:
    source = data if isinstance(data, dict) else {}
    normalized = dict(source)
    raw_title = _as_str(source.get("slide_title") or source.get("title") or source.get("heading"))
    normalized["slide_title"] = filter_educational_text(raw_title, context=context)
    raw_line_count = 0
    kept_line_count = 0
    for key in ("paragraphs", "bullets", "definitions", "code", "code_output", "examples", "formulas", "technical_terms"):
        raw_values = _as_list(source.get(key))
        cleaned = filter_educational_lines(raw_values, context=context)
        raw_line_count += len(raw_values)
        kept_line_count += len(cleaned)
        normalized[key] = cleaned
    filtered_tables: list[list[list[str]]] = []
    for table in source.get("tables") or []:
        if not isinstance(table, list):
            continue
        rows: list[list[str]] = []
        for row in table:
            if not isinstance(row, (list, tuple)):
                continue
            cells = [filter_educational_text(cell, context=context) for cell in row]
            if any(cells):
                raw_line_count += 1
                kept_line_count += 1
                rows.append(cells)
        if rows:
            filtered_tables.append(rows)
    normalized["tables"] = filtered_tables
    normalized["diagram_description"] = filter_educational_text(source.get("diagram_description"), context=context)
    normalized["handwriting_text"] = filter_educational_text(source.get("handwriting_text"), context=context)
    normalized["off_topic"] = bool(
        source.get("off_topic", False) or source.get("is_off_topic", False)
    )
    normalized["relevance"] = float(source.get("relevance", 1.0))
    normalized["noise_filtered_lines"] = max(0, raw_line_count - kept_line_count)
    if raw_line_count and kept_line_count == 0 and not normalized["slide_title"]:
        normalized["off_topic"] = True
        normalized["relevance"] = 0.0
    normalized["text_extraction_empty"] = frame_extraction_is_empty(normalized)
    return normalized


def frame_extraction_is_empty(data: dict) -> bool:
    for key in _FRAME_TEXT_FIELDS:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return False
        if isinstance(value, (list, tuple)) and any(_as_str(item).strip() or item for item in value):
            return False
    return True


def clear_frame_extraction_cache() -> None:
    with _FRAME_CACHE_LOCK:
        _FRAME_EXTRACTION_CACHE.clear()


async def load_persisted_frame_extractions(session_id: Any) -> dict[str, dict]:
    if not session_id:
        return {}
    try:
        from app.models.live_session import LiveSession

        oid = _validate_session_id(session_id)
        doc = await LiveSession.get_motor_collection().find_one(
            {"_id": oid}, {"notes_ocr_cache": 1}
        ) or {}
        cache = doc.get("notes_ocr_cache") or {}
        loaded: dict[str, dict] = {}
        if isinstance(cache, dict):
            for key, value in cache.items():
                if isinstance(key, str) and isinstance(value, dict):
                    loaded[key] = dict(value)
                    set_cached_frame_extraction(key, value)
        logger.info("[NOTES] Persisted OCR cache entries loaded: %d", len(loaded))
        return loaded
    except Exception as exc:
        logger.debug("[notes] could not load persisted OCR cache: %s", exc)
        return {}


async def persist_frame_extractions(session_id: Any, extracted: dict[str, dict]) -> int:
    if not session_id or not extracted:
        return 0
    try:
        from app.models.live_session import LiveSession

        oid = _validate_session_id(session_id)
        updates = {
            f"notes_ocr_cache.{key}": dict(value)
            for key, value in extracted.items()
            if isinstance(key, str) and len(key) == 64 and isinstance(value, dict)
        }
        if not updates:
            return 0
        await LiveSession.get_motor_collection().update_one(
            {"_id": oid}, {"$set": updates}
        )
        logger.info("[NOTES] Persisted OCR cache entries stored: %d", len(updates))
        return len(updates)
    except Exception as exc:
        logger.debug("[notes] could not persist OCR cache: %s", exc)
        return 0


def prepare_frame_jpeg(raw_bytes: bytes, max_dim: int = 1280, quality: int = 75) -> bytes:
    """Downscale frame to max_dim (preserving aspect ratio) and encode to JPEG q~75."""
    if not raw_bytes:
        return b""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            w, h = img.size
            if w > max_dim or h > max_dim:
                scale = min(max_dim / w, max_dim / h)
                new_w = max(1, int(w * scale))
                new_h = max(1, int(h * scale))
                img = img.resize((new_w, new_h), Image.Resampling.BILINEAR)
            if img.mode != "RGB":
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            return buf.getvalue()
    except Exception as exc:
        logger.warning("[notes][frame] failed to compress frame: %s", exc)
        return raw_bytes


EXTRACTION_BATCH_PROMPT = """You are SkillSphere's expert educational vision analysis assistant.
Analyze each of the attached live class frames (numbered Image 0 through Image {num_images_minus_1}).
For EACH image, extract:
- frame_index: integer corresponding to the image (0, 1, ...)
- t_ms: the timestamp in milliseconds provided in the frame metadata list below
- source: "screen" or "whiteboard"
- slide_title: prominent slide heading, window title, or topic heading (or "" if none)
- paragraphs: list of every explanatory paragraph or sentence visible in the frame (or [] if none)
- bullets: list of every educational bullet point, fact, or instruction visible in the frame
- definitions: list of every term followed by its visible definition or explanation (or [] if none)
- code: list of verbatim educational code snippets or syntax examples, including exact indentation; include terminal commands only when the session is explicitly teaching that tool (or [] if none)
- code_output: list of verbatim lesson-relevant program output shown in the frame (or [] if none)
- examples: list of practical examples and worked examples visible in the frame (or [] if none)
- tables: list of tables, each represented as a list of rows with each row a list of cell strings (or [] if none)
- formulas: list of mathematical, chemical, or algorithmic equations/formulas (or [] if none)
- technical_terms: list of important technical terms visible in the frame (or [] if none)
- diagram_description: description of any diagram, graph, architecture, or visual UI, including labels and relationships (or "" if none)
- handwriting_text: transcribed text from any handwritten notes or drawings (especially on whiteboards) (or "" if none)
- relevance: float between 0.0 and 1.0 indicating how relevant this frame is to the class subject '{skill}' and title '{title}'
- off_topic: boolean; true ONLY if this frame is clearly off-topic desktop background, personal email/chat, social media, ads, browser blank page, or contains only setup/debug output with no educational content

Class Skill: {skill}
Session Title: {title}
Session Plan / Description: {description}

Frame Metadata:
{metadata_text}

Rules:
- Transcribe visible educational text as-is and in reading order. Preserve capitalization, numbers, indentation, and line breaks for code and output.
- If text is unreadable, use "[unclear]" instead of guessing or inventing content.
- Do not summarize away paragraphs, definitions, tables, formulas, examples, or diagram labels.
- Ignore Vite startup output, npm install/run messages, MongoDB connection logs, backend debug messages, API keys, environment variables, browser development messages, random notifications, and repeated OCR. Keep tool output only when the skill, title, or description explicitly identifies that tool as the lesson topic.
- If a frame contains only ignored output, return empty text lists for it and set off_topic to true.

Return a valid JSON array of objects, one for each image in order:
[
  {{
    "frame_index": 0,
    "t_ms": 0,
    "source": "screen",
    "slide_title": "...",
    "paragraphs": ["..."],
    "bullets": ["..."],
    "definitions": ["..."],
    "code": ["..."],
    "code_output": ["..."],
    "examples": ["..."],
    "tables": [[["cell", "cell"]]],
    "formulas": ["..."],
    "technical_terms": ["..."],
    "diagram_description": "...",
    "handwriting_text": "...",
    "relevance": 1.0,
    "off_topic": false
  }}
]
Do NOT wrap in markdown fences. Output ONLY the JSON array.
"""


def _gemini_vision_extract(raw_bytes: bytes, frame_type: str = "screen") -> Optional[dict]:
    """Single frame extraction wrapper for backward compatibility."""
    global _GEMINI_DISABLED
    if _GEMINI_DISABLED or not _gemini_available():
        return None
    h = hashlib.sha256(raw_bytes).hexdigest() if raw_bytes else ""
    cached = get_cached_frame_extraction(h) if h else None
    if cached:
        return dict(cached)

    compressed = prepare_frame_jpeg(raw_bytes)
    from PIL import Image
    from app.core.gemini import generate_with_fallback

    try:
        with Image.open(io.BytesIO(compressed)) as img:
            meta_text = f"Image 0: index=0, offset=0ms, source={frame_type}"
            prompt = EXTRACTION_BATCH_PROMPT.format(
                num_images_minus_1=0,
                skill="General",
                title="Class Frame",
                description="(none)",
                metadata_text=meta_text,
            )
            resp = generate_with_fallback(
                [prompt, "Image 0:", img],
                generation_config={"temperature": 0.0, "response_mime_type": "application/json", "max_output_tokens": 2048},
            )
            if not resp:
                return None
            raw_text = getattr(resp, "text", "") or ""
            parsed = _parse_notes_json(raw_text)
            item = None
            if isinstance(parsed, list) and parsed:
                item = parsed[0]
            elif isinstance(parsed, dict):
                item = parsed.get("frames", [parsed])[0] if isinstance(parsed.get("frames"), list) and parsed["frames"] else parsed
            if isinstance(item, dict):
                item = filter_educational_item(item, context="General Class Frame")
                res = {
                    "title": _as_str(item.get("slide_title") or item.get("title")),
                    "paragraphs": _dedupe_lines(_as_list(item.get("paragraphs"))),
                    "bullets": _dedupe_lines(_as_list(item.get("bullets"))),
                    "definitions": _dedupe_lines(_as_list(item.get("definitions"))),
                    "code": _dedupe_lines(_as_list(item.get("code"))),
                    "code_output": _dedupe_lines(_as_list(item.get("code_output"))),
                    "examples": _dedupe_lines(_as_list(item.get("examples"))),
                    "tables": [t for t in item.get("tables") or [] if isinstance(t, list) and t],
                    "formulas": _dedupe_lines(_as_list(item.get("formulas"))),
                    "technical_terms": _dedupe_lines(_as_list(item.get("technical_terms"))),
                    "diagram_description": _as_str(item.get("diagram_description")),
                    "handwriting_text": _as_str(item.get("handwriting_text")),
                    "is_off_topic": bool(item.get("off_topic", False)),
                    "relevance": float(item.get("relevance", 1.0)),
                }
                if h:
                    set_cached_frame_extraction(h, res)
                return res
    except Exception as exc:
        err_msg = str(exc)
        if any(
            tok in err_msg
            for tok in (
                "API_KEY_INVALID",
                "400",
                "PERMISSION_DENIED",
                "403",
                "Invalid API key",
                "API key not valid",
                "API_KEY",
            )
        ):
            logger.warning("[notes][vision] Gemini API key invalid (%s); disabling Gemini", exc)
            _GEMINI_DISABLED = True
        else:
            logger.warning("[notes][vision] Gemini vision extract failed: %s", exc)
    return None


async def extract_visual_frame(
    snap: dict,
    skill: str = "",
    title: str = "",
    description: str = "",
    provider: str = "auto",
    deadline: Optional[Any] = None,
) -> Optional[dict]:
    raw = snap.get("bytes") or b""
    if not raw:
        return None
    context = f"{skill} {title} {description}"
    frame_type = snap.get("type") or "screen"
    t_ms = snap.get("t_offset_ms")
    if t_ms is None and isinstance(snap.get("offset_seconds"), (int, float)):
        t_ms = int(float(snap["offset_seconds"]) * 1000)
    t_ms = int(t_ms or 0)

    use_gemini = provider in ("auto", "gemini") and _gemini_available() and not _GEMINI_DISABLED
    result = None
    if use_gemini:
        try:
            result = await asyncio.to_thread(_gemini_vision_extract, raw, frame_type)
        except Exception as exc:
            logger.warning("[notes][vision] frame extraction failed with gemini: %s", exc)

    if result is None:
        try:
            lines = await asyncio.to_thread(extract_ocr_lines, raw)
        except Exception:
            lines = []
        text_lines = filter_educational_lines(
            [_as_str(l.get("text")) for l in lines if len(_as_str(l.get("text"))) >= 2],
            context=context,
        )
        slide_title = text_lines[0] if text_lines else ""
        bullets = text_lines[1:] if len(text_lines) > 1 else text_lines
        code = [b for b in bullets if _code_like(b)]
        off_topic = is_off_topic_frame(
            " ".join(text_lines), skill=skill, title=title, description=description
        )
        result = {
            "title": slide_title,
            "bullets": bullets,
            "code": code,
            "formulas": [],
            "diagram_description": "",
            "is_off_topic": off_topic,
            "text_extraction_empty": not text_lines,
        }

    result["t_ms"] = t_ms
    result["source"] = frame_type
    result["label"] = snap.get("label") or ""
    return normalize_frame_extraction(result, context=context)


async def _extract_frames_batch_gemini(
    batch_frames: list[dict],
    *,
    skill: str,
    title: str,
    description: str,
    tracker: Optional[TimingTracker] = None,
    deadline: Optional[Deadline] = None,
    warnings: Optional[list[str]] = None,
    frame_index_offset: int = 0,
    frame_indices: Optional[list[int]] = None,
) -> list[dict]:
    global _GEMINI_DISABLED
    if not batch_frames:
        return []
    if deadline and deadline.expired():
        return []
    if _GEMINI_DISABLED or not _gemini_available():
        return []

    from PIL import Image
    from app.core.gemini import generate_with_fallback

    pil_images = []
    meta_lines = []
    for idx, snap in enumerate(batch_frames):
        raw = snap.get("bytes") or b""
        compressed = prepare_frame_jpeg(raw)
        pil_images.append(Image.open(io.BytesIO(compressed)))
        t_ms = snap.get("t_ms", 0)
        source = snap.get("type") or "screen"
        global_idx = int(frame_indices[idx]) if frame_indices and idx < len(frame_indices) else int(frame_index_offset) + idx
        meta_lines.append(f"Image {idx}: index={global_idx}, offset={t_ms}ms, source={source}")

    prompt_text = EXTRACTION_BATCH_PROMPT.format(
        num_images_minus_1=len(batch_frames) - 1,
        skill=skill or "General",
        title=title or "Session",
        description=description or "(none)",
        metadata_text="\n".join(meta_lines),
    )

    contents: list[Any] = [prompt_text]
    for idx, img in enumerate(pil_images):
        contents.append(f"Image {idx}:")
        contents.append(img)

    generation_config = {
        "temperature": 0.0,
        "response_mime_type": "application/json",
        "max_output_tokens": 4096,
    }

    t0 = time.perf_counter()
    resp = None
    try:
        max_retries = max(0, int(getattr(settings, "notes_gemini_max_retries", 2) or 2))
    except Exception:
        max_retries = 2
    attempt = 0

    while attempt <= max_retries:
        attempt += 1
        try:
            call_timeout = 60.0
            if deadline is not None:
                call_timeout = max(5.0, deadline.remaining() - deadline.reserve_for_render - 2.0)
            resp = await asyncio.wait_for(
                asyncio.to_thread(
                    generate_with_fallback,
                    contents,
                    generation_config=generation_config,
                ),
                timeout=call_timeout,
            )
            break
        except Exception as exc:
            err_msg = str(exc)
            if any(tok in err_msg for tok in ("API_KEY_INVALID", "400", "PERMISSION_DENIED", "403", "Invalid API key", "API key not valid", "API_KEY")):
                logger.warning("[notes][vision] Gemini API key invalid (%s); disabling Gemini", exc)
                _GEMINI_DISABLED = True
                if warnings is not None and not any("Gemini API key is invalid" in w for w in warnings):
                    warnings.append("Gemini API key is invalid or not configured. Cannot extract visual notes with Gemini.")
                return []

            is_quota = "429" in err_msg or "ResourceExhausted" in type(exc).__name__ or "quota" in err_msg.lower()
            if is_quota and attempt <= max_retries and (deadline is None or deadline.remaining() > 6.0):
                backoff = min(8.0, 1.5 * (2 ** (attempt - 1)))
                logger.warning("[notes][vision] Gemini 429 rate limit hit; backing off %.1fs (attempt %d)", backoff, attempt)
                await asyncio.sleep(backoff)
                continue
            if is_quota:
                logger.warning("[notes][vision] Gemini quota limit reached (429): %s", exc)
                if warnings is not None and not any("Gemini quota" in w for w in warnings):
                    warnings.append("Gemini quota limit reached (429). Trying OCR fallback.")
                return []

            logger.warning("[notes][vision] Gemini batch vision extract failed (attempt %d): %s", attempt, exc)
            if attempt > max_retries:
                return []
            if deadline is None or deadline.remaining() > 6.0:
                await asyncio.sleep(min(4.0, 1.0 * (2 ** (attempt - 1))))

    dur = time.perf_counter() - t0
    if tracker is not None:
        tracker.add("gemini_vision_batch", dur)
        meta = getattr(resp, "usage_metadata", None)
        if meta:
            p_tok = getattr(meta, "prompt_token_count", 0) or 0
            c_tok = getattr(meta, "candidates_token_count", 0) or 0
            t_tok = getattr(meta, "total_token_count", 0) or 0
            tracker.add("gemini_prompt_tokens", p_tok)
            tracker.add("gemini_candidates_tokens", c_tok)
            tracker.add("gemini_total_tokens", t_tok)

    if not resp:
        return []

    raw_text = getattr(resp, "text", "") or ""
    parsed = _parse_notes_json(raw_text)
    if isinstance(parsed, dict) and "frames" in parsed and isinstance(parsed["frames"], list):
        items = parsed["frames"]
    elif isinstance(parsed, list):
        items = parsed
    else:
        logger.warning("[notes][vision] Gemini batch response could not be parsed as list")
        return []

    results = []
    for idx, snap in enumerate(batch_frames):
        global_idx = int(frame_indices[idx]) if frame_indices and idx < len(frame_indices) else int(frame_index_offset) + idx
        matching = None
        for it in items:
            if isinstance(it, dict) and it.get("frame_index") in (idx, global_idx):
                matching = it
                break
        if matching is None and idx < len(items) and isinstance(items[idx], dict):
            matching = items[idx]

        if matching:
            paragraphs = _dedupe_lines(_as_list(matching.get("paragraphs")))
            bullets = _dedupe_lines(_as_list(matching.get("bullets")))
            definitions = _dedupe_lines(_as_list(matching.get("definitions")))
            code = _dedupe_lines(_as_list(matching.get("code")))
            code_output = _dedupe_lines(_as_list(matching.get("code_output")))
            examples = _dedupe_lines(_as_list(matching.get("examples")))
            tables = [t for t in (matching.get("tables") or []) if isinstance(t, list) and t]
            formulas = _dedupe_lines(_as_list(matching.get("formulas")))
            technical_terms = _dedupe_lines(_as_list(matching.get("technical_terms")))
            diagram = _as_str(matching.get("diagram_description"))
            handwriting = _as_str(matching.get("handwriting_text"))
            slide_title = _as_str(matching.get("slide_title") or matching.get("title"))
            res = {
                "frame_index": global_idx,
                "t_ms": snap.get("t_ms", 0),
                "source": snap.get("type") or "screen",
                "slide_title": slide_title,
                "paragraphs": paragraphs,
                "bullets": bullets,
                "definitions": definitions,
                "code": code,
                "code_output": code_output,
                "examples": examples,
                "tables": tables,
                "formulas": formulas,
                "technical_terms": technical_terms,
                "diagram_description": diagram,
                "handwriting_text": handwriting,
                "relevance": float(matching.get("relevance", 1.0)),
                "off_topic": bool(matching.get("off_topic", False)),
                "text_extraction_empty": not any((slide_title, paragraphs, bullets, definitions, code, code_output, examples, tables, formulas, technical_terms, diagram, handwriting)),
            }
            results.append(normalize_frame_extraction(
                res,
                context=f"{skill} {title} {description}",
            ))
            raw_b = snap.get("bytes") or b""
            if raw_b:
                h = hashlib.sha256(raw_b).hexdigest()
                set_cached_frame_extraction(h, res)

    return results


SUMMARIZE_AND_COMPARE_PROMPT = (
    "You are SkillSphere's expert educational notes assistant. Convert live class "
    "material into professional, beginner-friendly, topic-wise study notes.\n"
    "Class details:\n"
    "- Skill: {skill}\n"
    "- Title: {title}\n"
    "- Session Plan / Agenda: {description}\n\n"
    "Planned topics to evaluate:\n{planned_topics_text}\n\n"
    "Extracted slide & screen content:\n{slides_text}\n\n"
    "Whiteboard content & sketches:\n{whiteboard_text}\n\n"
    "In-class chat messages:\n{chat_text}\n\n"
    "Rules:\n"
    "1. Treat 'Extracted slide & screen content' as the source of truth. Preserve the "
    "teacher's topic order. Copy definitions, paragraphs, bullets, code, output, formulas, "
    "table rows, and technical terms from the source as-is. Never invent topics, facts, "
    "code, examples, numbers, or links.\n"
    "2. Ignore Vite startup output, npm install/run messages, MongoDB connection logs, "
    "backend debug messages, API keys, environment variables, browser development "
    "messages, random notifications, and repeated OCR text. Keep such content only when "
    "the skill/title/description explicitly identifies that tool as the lesson topic.\n"
    "3. Write a simple introduction from what was taught. For each topic in "
    "topic_explanations, include the simple definition, why it is used, how it works, "
    "syntax where applicable, a simple example from class, step-by-step explanation, "
    "expected output, and real-world application only when supported by the source.\n"
    "4. Expand beginner explanations when the source is terse, but put every explanation "
    "that is not directly visible in the source in supplementary_notes and label it "
    "'Supplementary:'. Never present supplementary content as teacher-taught content.\n"
    "5. For code_examples, preserve code verbatim with indentation. Explain the code line "
    "by line in plain language, give the expected output only if it is visible, and "
    "explain that output only if supported by the source.\n"
    "6. Do not copy raw OCR into detailed_explanations, practical_examples, exam_points, "
    "hints, or questions. Detailed explanations must explain the captured content.\n"
    "7. Generate exactly 5 basic, 5 understanding, and 3 practical practice_questions "
    "when programming or a procedure was taught; otherwise generate only relevant "
    "questions. Every question must come from an actual lesson topic and must not be "
    "meaningless or generic filler.\n"
    "8. Fill important_points and quick_revision with concise, non-repeated takeaways. "
    "Fill common_mistakes only when the source, output, or teacher warns about a mistake.\n"
    "9. Evaluate every planned topic in plan_vs_covered with status 'covered', "
    "'partially_covered', or 'not_covered', citing specific slide titles or whiteboard "
    "evidence. Preserve slide order and timestamps.\n"
    "10. Omit empty sections with empty strings/lists. Avoid repeated definitions, "
    "repeated examples, generic filler, and large blank areas. Target 4-6 pages of notes.\n"
    "11. Output ONLY a valid JSON object matching this schema with NO markdown fences and NO commentary:\n"
    "{notes_schema}\n"
)

REPAIR_PROMPT = (
    "You are fixing an invalid JSON response for SkillSphere study notes.\n"
    "The previous attempt failed with error:\n{error}\n\n"
    "Previous malformed output:\n{bad_output}\n\n"
    "Fix the JSON so it strictly matches this schema with NO markdown fences and NO commentary. "
    "Keep beginner-friendly educational content in the teacher's order. Remove terminal logs, "
    "Vite/npm/Mongo output, backend debug messages, API keys, environment variables, browser "
    "messages, notifications, repeated OCR, and invented topics. Mark explanations that were "
    "not visible in the source as supplementary.\n\n"
    "{notes_schema}\n"
)


async def _gemini_summarize_and_compare(
    *,
    skill: str,
    title: str,
    description: str,
    planned_topics: list[str],
    timeline_items: list[dict],
    chat_entries: list[dict],
    tracker: Optional[TimingTracker] = None,
    deadline: Optional[Deadline] = None,
    warnings: Optional[list[str]] = None,
) -> Optional[dict]:
    global _GEMINI_DISABLED
    if _GEMINI_DISABLED or not _gemini_available():
        return None
    if deadline and deadline.remaining() <= (deadline.reserve_for_render + 2.0):
        return None

    from app.core.gemini import generate_with_fallback

    planned_topics_text = "\n".join(f"- {t}" for t in planned_topics) if planned_topics else "(derive from title and slides)"
    context = f"{skill} {title} {description} {' '.join(planned_topics)}"
    timeline_items = [filter_educational_item(i, context=context) for i in timeline_items]
    slides_items = [i for i in timeline_items if i.get("source") in ("screen", "presentation")]
    slides_text_lines = []
    for s in slides_items:
        t_str = _format_ms(s.get("t_ms"))
        slide_no = s.get("slide_number")
        prefix = f"Slide {slide_no}" if slide_no else f"[{t_str}] Slide"
        slides_text_lines.append(f"{prefix}: Title: {s.get('title') or 'Slide'}")
        for key, label in (
            ("paragraphs", "Paragraphs"),
            ("bullets", "Bullets"),
            ("definitions", "Definitions"),
            ("code", "Code"),
            ("code_output", "Code Output"),
            ("examples", "Examples"),
            ("formulas", "Formulas"),
            ("technical_terms", "Technical Terms"),
        ):
            values = s.get(key) or []
            if values:
                slides_text_lines.append(f"  {label}:\n" + "\n".join(f"    {v}" for v in values))
        if s.get("tables"):
            slides_text_lines.append("  Tables:\n" + "\n".join(
                "    | " + " | ".join(_as_str(cell) for cell in row) + " |"
                for table in s["tables"] for row in table
            ))
        if s.get("diagram"):
            slides_text_lines.append(f"  Diagram: {s['diagram']}")
    slides_text = "\n".join(slides_text_lines) if slides_text_lines else "(none)"

    wb_items = [i for i in timeline_items if i.get("source") == "whiteboard"]
    wb_text = "\n".join(filter(None, [filter_educational_text(i.get("text"), context=context) for i in wb_items])) or "(none)"

    chat_text = "\n".join(
        filter(None, [filter_educational_text(c.get("text"), context=context) for c in chat_entries])
    ) or "(none)"

    prompt = SUMMARIZE_AND_COMPARE_PROMPT.format(
        skill=skill or "General",
        title=title or "Session",
        description=description or "(none)",
        planned_topics_text=planned_topics_text,
        slides_text=slides_text[:30000],
        whiteboard_text=wb_text[:10000],
        chat_text=chat_text[:10000],
        notes_schema=_NOTES_JSON_SCHEMA,
    )

    generation_config = {
        "temperature": 0.0,
        "response_mime_type": "application/json",
        "max_output_tokens": 4096,
    }

    raw_text = None
    t0 = time.perf_counter()
    max_retries = 1
    attempt = 0

    while attempt <= max_retries:
        attempt += 1
        try:
            resp = await asyncio.to_thread(
                generate_with_fallback,
                prompt,
                generation_config=generation_config,
            )
            dur = time.perf_counter() - t0
            if tracker is not None:
                tracker.add("gemini_summarize", dur)
                meta = getattr(resp, "usage_metadata", None)
                if meta:
                    tracker.add("gemini_prompt_tokens", getattr(meta, "prompt_token_count", 0) or 0)
                    tracker.add("gemini_candidates_tokens", getattr(meta, "candidates_token_count", 0) or 0)
                    tracker.add("gemini_total_tokens", getattr(meta, "total_token_count", 0) or 0)
            raw_text = getattr(resp, "text", "") or ""
            break
        except Exception as exc:
            err_msg = str(exc)
            if any(tok in err_msg for tok in ("API_KEY_INVALID", "400", "PERMISSION_DENIED", "403", "Invalid API key", "API key not valid", "API_KEY")):
                logger.warning("[notes][summarize] Gemini API key invalid (%s); disabling Gemini", exc)
                _GEMINI_DISABLED = True
                if warnings is not None and not any("Gemini API key is invalid" in w for w in warnings):
                    warnings.append("Gemini API key is invalid or not configured. Cannot summarize notes with Gemini.")
                return None

            is_quota = "429" in err_msg or "ResourceExhausted" in type(exc).__name__ or "quota" in err_msg.lower()
            if is_quota:
                if attempt <= max_retries and deadline and deadline.remaining() > 6.0:
                    logger.warning("[notes][summarize] Gemini 429 rate limit hit; backing off 2s (attempt %d)", attempt)
                    await asyncio.sleep(2.0)
                    continue
                else:
                    logger.warning("[notes][summarize] Gemini quota limit reached (429): %s", exc)
                    if warnings is not None and not any("Gemini quota" in w for w in warnings):
                        warnings.append("Gemini quota limit reached (429). Falling back to deterministic notes.")
                    return None

            logger.warning("[notes][summarize] Gemini summarize call failed: %s", exc)
            if attempt > max_retries:
                return None

    if not raw_text:
        return None

    parsed = _parse_notes_json(raw_text)
    validated = validate_notes_payload(parsed) if parsed else None

    if validated is None:
        logger.info("[notes][summarize] Gemini output invalid; attempting one repair call")
        repair_prompt = REPAIR_PROMPT.format(
            error="JSON failed schema validation or was malformed",
            bad_output=raw_text[:6000],
            notes_schema=_NOTES_JSON_SCHEMA,
        )
        t_rep = time.perf_counter()
        try:
            resp_rep = await asyncio.to_thread(
                generate_with_fallback,
                repair_prompt,
                generation_config=generation_config,
            )
            rep_dur = time.perf_counter() - t_rep
            if tracker is not None:
                tracker.add("gemini_repair", rep_dur)
                meta = getattr(resp_rep, "usage_metadata", None)
                if meta:
                    tracker.add("gemini_prompt_tokens", getattr(meta, "prompt_token_count", 0) or 0)
                    tracker.add("gemini_candidates_tokens", getattr(meta, "candidates_token_count", 0) or 0)
                    tracker.add("gemini_total_tokens", getattr(meta, "total_token_count", 0) or 0)
            rep_text = getattr(resp_rep, "text", "") or ""
            parsed_rep = _parse_notes_json(rep_text)
            validated = validate_notes_payload(parsed_rep) if parsed_rep else None
        except Exception as exc:
            logger.warning("[notes][summarize] Gemini repair call failed: %s", exc)

    return validated


def extract_whiteboard_stroke_summary(ls: Any) -> str:
    """Read strokes and whiteboard metadata from session."""
    data = getattr(ls, "whiteboard_data", None) or []
    actions = getattr(ls, "whiteboard_actions", 0) or len(data)
    if not actions and not data:
        return ""
    lines = [f"Whiteboard activity: {actions} action(s) recorded."]
    tools = set()
    for item in data:
        if isinstance(item, dict):
            t = item.get("tool") or item.get("type")
            if t:
                tools.add(str(t))
    if tools:
        lines.append(f"Tools used: {', '.join(sorted(tools))}.")
    return " ".join(lines)


def analyze_plan_coverage(
    planned_topics: list[str],
    extracted_items: list[dict],
) -> list[dict]:
    """Compare planned topics against extracted screen, whiteboard, and chat items."""
    coverage = []
    for topic in planned_topics:
        t_clean = topic.strip()
        if not t_clean:
            continue
        t_lower = t_clean.lower()
        tokens = [tok for tok in re.findall(r"\w+", t_lower) if len(tok) >= 3]

        matched_item = None
        match_type = "none"

        for item in extracted_items:
            content = _as_str(item.get("text") or item.get("title") or "").lower()
            bullets = " ".join(_as_list(item.get("bullets") or [])).lower()
            full_text = f"{content} {bullets}"
            if not full_text:
                continue

            matches = sum(1 for tok in tokens if tok in full_text)
            if tokens and matches == len(tokens):
                matched_item = item
                match_type = "full"
                break
            elif tokens and matches >= max(1, len(tokens) // 2):
                if match_type != "full":
                    matched_item = item
                    match_type = "partial"

        if matched_item and match_type == "full":
            src = matched_item.get("source") or "slide"
            t_ms = matched_item.get("t_ms")
            t_str = _format_ms(t_ms) if t_ms else ""
            title_ref = matched_item.get("title")
            if title_ref:
                ev = f"Covered on {src} '{title_ref}'" + (f" at {t_str}" if t_str else "")
            else:
                ev = f"Covered on {src}" + (f" at {t_str}" if t_str else "")
            coverage.append({"topic": t_clean, "status": "covered", "evidence": ev})
        elif matched_item and match_type == "partial":
            src = matched_item.get("source") or "slide"
            t_ms = matched_item.get("t_ms")
            t_str = _format_ms(t_ms) if t_ms else ""
            ev = f"Partially discussed on {src}" + (f" at {t_str}" if t_str else "")
            coverage.append({"topic": t_clean, "status": "partially_covered", "evidence": ev})
        else:
            coverage.append({
                "topic": t_clean,
                "status": "not_covered",
                "evidence": "Not covered in captured slides or whiteboard.",
            })
    return coverage


async def _build_visual_notes_for_session(
    ls: Any,
    tracker: Optional[Any] = None,
    on_quick_notes: Optional[Any] = None,
    deadline: Optional[Any] = None,
) -> tuple[dict, dict, list[str]]:
    if deadline is None:
        deadline = Deadline(settings.notes_job_deadline_seconds)

    warnings: list[str] = []
    sources = {"screen": False, "whiteboard": False, "chat": False, "presentation": False}
    session_id = getattr(ls, "id", None)
    skill = getattr(ls, "skill", "") or ""
    title = getattr(ls, "title", "") or ""
    description = getattr(ls, "description", "") or getattr(ls, "agenda", "") or ""
    context = f"{skill} {title} {description}"

    raw_snapshots, presentation, _persisted_extractions = await asyncio.gather(
        load_snapshot_images_for_notes(ls),
        load_presentation_extraction(ls),
        load_persisted_frame_extractions(session_id),
    )
    if presentation:
        sources["presentation"] = True
    screen_snapshots = [s for s in raw_snapshots if (s.get("type") or "screen") != "whiteboard"]
    whiteboard_snapshots = [s for s in raw_snapshots if (s.get("type") or "screen") == "whiteboard"]

    max_frames = int(getattr(settings, "notes_max_frames", 30) or 30)
    deduped_screens, deduped_wb = await asyncio.gather(
        asyncio.to_thread(deduplicate_and_sample_frames, screen_snapshots, max_frames=max_frames),
        asyncio.to_thread(deduplicate_and_sample_frames, whiteboard_snapshots, max_frames=max_frames),
    )
    all_deduped_frames = deduped_screens + deduped_wb
    all_deduped_frames.sort(key=lambda s: int(s.get("t_offset_ms") or (float(s.get("offset_seconds") or 0) * 1000)))

    if raw_snapshots and not all_deduped_frames:
        warnings.append("Snapshot files were stored, but no readable images could be loaded or processed.")
    elif not all_deduped_frames and not presentation:
        warnings.append("No screen or whiteboard content was captured for this session.")

    # Stage: reading_slides
    await _set_notes_stage(session_id, "reading_slides", tracker)
    t_reading0 = time.perf_counter()

    extracted_frames: list[Optional[dict]] = [None] * len(all_deduped_frames)
    uncached_indices: list[int] = []
    frame_hashes: dict[int, str] = {}
    frame_hashes_to_persist: dict[str, dict] = {}

    for idx, snap in enumerate(all_deduped_frames):
        raw_b = snap.get("bytes") or b""
        t_ms = snap.get("t_offset_ms")
        if t_ms is None and isinstance(snap.get("offset_seconds"), (int, float)):
            t_ms = int(float(snap["offset_seconds"]) * 1000)
        snap["t_ms"] = int(t_ms or 0)
        h = hashlib.sha256(raw_b).hexdigest() if raw_b else ""
        frame_hashes[idx] = h
        cached = get_cached_frame_extraction(h) if h else None
        if cached:
            c = normalize_frame_extraction(cached, context=context)
            c["frame_index"] = idx
            c["t_ms"] = snap["t_ms"]
            c["source"] = snap.get("type") or "screen"
            c["text_extraction_empty"] = frame_extraction_is_empty(c)
            extracted_frames[idx] = c
        else:
            uncached_indices.append(idx)

    def _store_frame_extraction(frame_idx: int, result: dict) -> None:
        snap = all_deduped_frames[frame_idx]
        normalized = normalize_frame_extraction(result, context=context)
        normalized["frame_index"] = frame_idx
        normalized["t_ms"] = snap["t_ms"]
        normalized["source"] = snap.get("type") or "screen"
        extracted_frames[frame_idx] = normalized
        h = frame_hashes.get(frame_idx, "")
        if h:
            set_cached_frame_extraction(h, normalized)
            frame_hashes_to_persist[h] = normalized

    extract_provider = (getattr(settings, "notes_extract_provider", "auto") or "auto").strip().lower()

    if uncached_indices:
        if extract_provider != "ocr" and _gemini_available() and not _GEMINI_DISABLED:
            batch_size = max(1, int(getattr(settings, "notes_frames_per_call", 6) or 6))
            index_batches = [uncached_indices[k:k+batch_size] for k in range(0, len(uncached_indices), batch_size)]
            sem = asyncio.Semaphore(max(1, int(getattr(settings, "notes_gemini_concurrency", 3) or 3)))

            async def _run_batch(frame_indices: list[int]):
                async with sem:
                    return await _extract_frames_batch_gemini(
                        [all_deduped_frames[i] for i in frame_indices],
                        skill=skill, title=title, description=description, tracker=tracker,
                        deadline=deadline, warnings=warnings, frame_indices=frame_indices,
                    )

            batch_results = await asyncio.gather(*[_run_batch(indices) for indices in index_batches])
            for frame_indices, res_list in zip(index_batches, batch_results):
                for r in res_list:
                    result_idx = int(r.get("frame_index", -1))
                    if result_idx in frame_indices:
                        _store_frame_extraction(result_idx, r)

        failed_indices = [i for i in uncached_indices if extracted_frames[i] is None]
        if failed_indices:
            if extract_provider == "ocr" or getattr(settings, "notes_ocr_fallback", False):
                for f_idx in failed_indices:
                    snap = all_deduped_frames[f_idx]
                    raw_b = snap.get("bytes") or b""
                    try:
                        lines = await asyncio.to_thread(extract_ocr_lines, raw_b)
                    except Exception:
                        lines = []
                    text_lines = filter_educational_lines(
                        [_as_str(l.get("text")) for l in lines if len(_as_str(l.get("text"))) >= 2],
                        context=context,
                    )
                    lower_lines = [t.lower() for t in text_lines]
                    slide_title = text_lines[0] if text_lines else ""
                    paragraphs = [t for t in text_lines if len(t) >= 40]
                    bullets = text_lines[1:] if len(text_lines) > 1 else text_lines
                    definitions = [t for t, low in zip(text_lines, lower_lines) if any(k in low for k in (" is a ", " is an ", " means ", " defined as "))]
                    code = [t for t in text_lines if _code_like(t)]
                    code_output = [t for t in text_lines if re.search(r"(?i)\b(output|result|prints?|returns?)\b", t)]
                    examples = [t for t, low in zip(text_lines, lower_lines) if any(k in low for k in ("example", "e.g.", "for instance"))]
                    tables = [[line.strip() for line in text_lines if "|" in line]] if any("|" in t for t in text_lines) else []
                    formula_keywords = ("=", "+", "-", "*", "/", "∑", "∫", "√", "→")
                    formulas = [t for t in text_lines if any(k in t for k in formula_keywords) and len(t) <= 120]
                    technical_terms = [t for t in text_lines if re.search(r"\b[A-Z]{2,}\b", t)]
                    diagram = " ".join(t for t, low in zip(text_lines, lower_lines) if any(k in low for k in ("diagram", "figure", "flowchart")))
                    off_topic = is_off_topic_frame(
                        " ".join(text_lines), skill=skill, title=title, description=description
                    )
                    res = {
                        "frame_index": f_idx,
                        "t_ms": snap["t_ms"],
                        "source": snap.get("type") or "screen",
                        "slide_title": slide_title,
                        "paragraphs": paragraphs,
                        "bullets": bullets,
                        "definitions": definitions,
                        "code": code,
                        "code_output": code_output,
                        "examples": examples,
                        "tables": tables,
                        "formulas": formulas,
                        "technical_terms": technical_terms,
                        "diagram_description": diagram,
                        "handwriting_text": "",
                        "relevance": 0.0 if off_topic else 1.0,
                        "off_topic": off_topic,
                    }
                    logger.info(
                        "[NOTES] OCR text from image %d (%s): %d chars: %s",
                        f_idx + 1,
                        _format_ms(snap["t_ms"]),
                        sum(len(t) for t in text_lines),
                        " | ".join(text_lines)[:500],
                    )
                    _store_frame_extraction(f_idx, res)
            else:
                if not _gemini_available() or _GEMINI_DISABLED:
                    if not any("Gemini API key is invalid" in w for w in warnings):
                        warnings.append("Gemini API key is invalid or not configured. Slide reading was skipped.")
                else:
                    warnings.append(f"Could not read {len(failed_indices)} slide frame(s) with Gemini.")

    if frame_hashes_to_persist:
        await persist_frame_extractions(session_id, frame_hashes_to_persist)

    dur_reading = time.perf_counter() - t_reading0
    logger.info("[NOTES] Images successfully processed: %d", len(all_deduped_frames))
    if tracker is not None:
        tracker.add("reading_slides", dur_reading)
        tracker.log_stage("reading_slides", dur_reading, f"total_frames={len(all_deduped_frames)} uncached={len(uncached_indices)}")

    valid_frames: list[dict] = []
    off_topic_count = 0
    rel_threshold = float(getattr(settings, "notes_relevance_threshold", 0.25) or 0.25)
    for f in extracted_frames:
        if not f:
            continue
        has_readable_content = not bool(
            f.get("text_extraction_empty", frame_extraction_is_empty(f))
        )
        if f.get("off_topic") and not has_readable_content:
            off_topic_count += 1
            continue
        if not has_readable_content and float(f.get("relevance", 1.0)) < rel_threshold:
            off_topic_count += 1
            continue
        valid_frames.append(f)

    if off_topic_count > 0:
        warnings.append(f"{off_topic_count} off-topic or empty screen capture(s) were excluded from notes.")

    screen_items = [f for f in valid_frames if f.get("source") != "whiteboard"]
    wb_items = [f for f in valid_frames if f.get("source") == "whiteboard"]
    sources["screen"] = bool(screen_items)
    sources["whiteboard"] = bool(wb_items)

    from app.services.presentation_content import presentation_to_slide_notes, presentation_to_timeline_items

    presentation_items = presentation_to_timeline_items(presentation) if presentation else []
    slide_notes_list = presentation_to_slide_notes(presentation) if presentation else [
        {
            "t_ms": f.get("t_ms", 0),
            "timestamp": _format_ms(f.get("t_ms", 0)),
            "title": f.get("slide_title") or "Slide",
            "bullets": (f.get("paragraphs") or []) + (f.get("bullets") or []) + (f.get("definitions") or []),
            "code": (f.get("code") or []) + (f.get("code_output") or []),
        }
        for f in screen_items
    ]

    timeline_items: list[dict] = []
    extracted_content: list[dict] = []
    for f in valid_frames:
        paragraphs = f.get("paragraphs") or []
        bullets = f.get("bullets") or []
        definitions = f.get("definitions") or []
        code = f.get("code") or []
        code_output = f.get("code_output") or []
        examples = f.get("examples") or []
        tables = f.get("tables") or []
        formulas = f.get("formulas") or []
        technical_terms = f.get("technical_terms") or []
        diag = f.get("diagram_description") or ""
        hw = f.get("handwriting_text") or ""
        combined_text = "\n".join(filter(None, [
            f.get("slide_title"),
            "\n".join(paragraphs),
            "\n".join(bullets),
            "\n".join(definitions),
            "\n".join(code),
            "\n".join(code_output),
            "\n".join(examples),
            "\n".join(formulas),
            "\n".join(technical_terms),
            diag,
            hw,
        ]))
        item = {
            "t_ms": f.get("t_ms", 0),
            "source": f.get("source") or "screen",
            "text": combined_text or f.get("slide_title") or "Slide content",
            "title": f.get("slide_title"),
            "paragraphs": paragraphs,
            "bullets": bullets,
            "definitions": definitions,
            "code": code,
            "code_output": code_output,
            "examples": examples,
            "tables": tables,
            "formulas": formulas,
            "technical_terms": technical_terms,
            "diagram": diag,
            "handwriting": hw,
        }
        timeline_items.append(item)
        extracted_content.append({
            "t_ms": item["t_ms"],
            "timestamp": _format_ms(item["t_ms"]),
            "source": item["source"],
            "title": item["title"],
            "paragraphs": paragraphs,
            "bullets": bullets,
            "definitions": definitions,
            "code": code,
            "code_output": code_output,
            "examples": examples,
            "tables": tables,
            "formulas": formulas,
            "technical_terms": technical_terms,
            "diagram_description": diag,
            "handwriting_text": hw,
        })

    wb_stroke_summary = extract_whiteboard_stroke_summary(ls)
    if wb_stroke_summary and not any(wb_stroke_summary in i.get("text", "") for i in timeline_items):
        timeline_items.append({
            "t_ms": 0,
            "source": "whiteboard",
            "text": wb_stroke_summary,
            "title": "Whiteboard Activity",
            "bullets": [wb_stroke_summary],
            "code": [],
            "formulas": [],
            "diagram": "",
            "handwriting": "",
        })
        sources["whiteboard"] = True

    chat_entries: list[dict] = []
    if getattr(settings, "notes_include_chat", True):
        chat_entries = _chat_timeline_entries(ls)
        for c in chat_entries:
            timeline_items.append(c)
        sources["chat"] = bool(chat_entries)

    presentation_content = [
        {
            "t_ms": p.get("t_ms", 0),
            "timestamp": _format_ms(p.get("t_ms", 0)),
            "source": "presentation",
            "title": p.get("title"),
            "paragraphs": [],
            "bullets": p.get("bullets") or [],
            "definitions": [],
            "code": p.get("code") or [],
            "code_output": [],
            "examples": [],
            "tables": [],
            "formulas": [],
            "technical_terms": [],
            "diagram_description": "",
            "handwriting_text": "",
        }
        for p in presentation_items
    ]
    extracted_content = presentation_content + extracted_content

    timeline_items = presentation_items + timeline_items
    timeline_items.sort(key=lambda x: (0 if x.get("source") == "presentation" else 1, x.get("t_ms", 0)))

    readable_frames = [f for f in valid_frames if not f.get("text_extraction_empty")]
    extracted_text_chars = 0
    for frame in readable_frames:
        parts = [frame.get("slide_title")]
        for key in ("paragraphs", "bullets", "definitions", "code", "code_output", "examples", "formulas", "technical_terms"):
            parts.extend(frame.get(key) or [])
        parts.extend([frame.get("diagram_description"), frame.get("handwriting_text")])
        extracted_text_chars += sum(len(_as_str(part).strip()) for part in parts if part)
    logger.info(
        "[NOTES] OCR text extracted: %d characters from %d frame(s)",
        extracted_text_chars,
        len(readable_frames),
    )
    if raw_snapshots and all_deduped_frames and extracted_text_chars == 0 and not presentation:
        warning = "Snapshots were loaded, but Gemini/OCR extracted no readable text from them."
        if warning not in warnings:
            warnings.append(warning)

    content_validation = validate_extracted_content(
        raw_snapshots=raw_snapshots,
        presentation=presentation,
        timeline_items=timeline_items,
        analyzed_image_count=len(extracted_frames),
        context=context,
    )

    if on_quick_notes is not None and getattr(settings, "notes_quick_first", True):
        try:
            quick_fallback = build_deterministic_notes(
                skill=skill, title=title, timeline=timeline_items, description=description,
                context=context,
            )
            quick_fallback["generated_by"] = "deterministic"
            quick_fallback["model"] = "deterministic"
            quick_fallback["content_validation"] = content_validation
            quick_notes = _populate_notes_fields(
                quick_fallback,
                ls=ls,
                timeline=timeline_items,
                sources=sources,
                warnings=warnings,
                transcript_segments=[],
                ocr_items=[
                    item for item in timeline_items
                    if item.get("source") in ("screen", "whiteboard")
                ],
            )
            await on_quick_notes(quick_notes, sources, warnings)
        except Exception as exc:
            logger.warning("[notes] on_quick_notes hook failed: %s", exc)

    # Stage: comparing
    await _set_notes_stage(session_id, "comparing", tracker)
    t_comp0 = time.perf_counter()

    planned_topics: list[str] = []
    if description and description.strip():
        lines = [line.strip().lstrip("*-1234567890.) ") for line in description.splitlines() if line.strip()]
        for l in lines:
            for p in re.split(r"[,;]+", l):
                p_clean = p.strip()
                if len(p_clean) >= 3 and p_clean not in planned_topics:
                    planned_topics.append(p_clean[:120])
    if not planned_topics:
        if title and title.strip():
            for p in re.split(r"[,:\-&]| and ", title):
                p_clean = p.strip()
                if len(p_clean) >= 3 and p_clean not in planned_topics:
                    planned_topics.append(p_clean[:120])
        for sn in slide_notes_list:
            st = sn.get("title")
            if st and st not in planned_topics and len(st) >= 3:
                planned_topics.append(st[:120])
    if not planned_topics and skill:
        planned_topics.append(f"{skill} fundamentals")

    plan_vs_covered = analyze_plan_coverage(planned_topics, timeline_items)
    dur_comp = time.perf_counter() - t_comp0
    if tracker is not None:
        tracker.add("comparing", dur_comp)
        tracker.log_stage("comparing", dur_comp, f"topics={len(plan_vs_covered)}")

    # Stage: summarizing
    await _set_notes_stage(session_id, "summarizing", tracker)
    t_sum0 = time.perf_counter()

    deterministic_fallback = build_deterministic_notes(
        skill=skill, title=title, timeline=timeline_items, description=description,
        context=context,
    )
    deterministic_fallback["plan_vs_covered"] = plan_vs_covered
    deterministic_fallback["slide_notes"] = slide_notes_list

    notes = None
    if (
        deadline.remaining() > (deadline.reserve_for_render + 3.0)
        and _gemini_available()
        and not _GEMINI_DISABLED
        and getattr(settings, "notes_extract_provider", "auto") != "ocr"
    ):
        notes = await _gemini_summarize_and_compare(
            skill=skill,
            title=title,
            description=description,
            planned_topics=planned_topics,
            timeline_items=timeline_items,
            chat_entries=chat_entries,
            tracker=tracker,
            deadline=deadline,
            warnings=warnings,
        )

    if notes is None:
        notes = deterministic_fallback
        notes["generated_by"] = "deterministic"
        notes["model"] = "deterministic"
    else:
        notes["generated_by"] = "gemini"
        notes["model"] = getattr(settings, "gemini_model", "") or "gemini"
        if is_placeholder_text(notes.get("summary")):
            notes["summary"] = ""
        if not notes.get("plan_vs_covered"):
            notes["plan_vs_covered"] = plan_vs_covered
        if presentation or not notes.get("slide_notes"):
            notes["slide_notes"] = slide_notes_list

    dur_sum = time.perf_counter() - t_sum0
    logger.info("[NOTES] Gemini summarization completed: generated_by=%s model=%s", notes.get("generated_by"), notes.get("model"))
    if tracker is not None:
        tracker.add("summarizing", dur_sum)
        tracker.log_stage("summarizing", dur_sum, f"generated_by={notes.get('generated_by')}")

    section_counts = {
        key: len(notes.get(key) or [])
        for key in (
            "summary", "learning_objectives", "basic_concepts", "topic_explanations",
            "code_examples", "important_points", "quick_revision", "practice_questions",
            "key_concepts", "definitions", "detailed_explanations", "step_by_step",
            "practical_examples", "exam_points", "supplementary_notes", "topics",
            "slide_notes", "formulas_or_code", "hints", "revision_questions",
        )
    }
    logger.info("[NOTES] Notes sections generated: %s", section_counts)

    quality_validation = validate_notes_quality(notes, context=context)
    notes["quality_validation"] = quality_validation
    if quality_validation["issues"]:
        warnings.append(
            "Some generated notes failed quality checks: "
            + "; ".join(quality_validation["warnings"])
        )
        logger.warning("[NOTES] Quality validation issues: %s", quality_validation["issues"])

    # Stage: building_pdf
    await _set_notes_stage(session_id, "building_pdf", tracker)

    notes["extracted_content"] = extracted_content
    notes["timeline"] = timeline_items
    notes["sources"] = sources
    notes["warnings"] = warnings
    notes["content_validation"] = content_validation
    notes["presentation"] = {
        "filename": (presentation or {}).get("filename"),
        "kind": (presentation or {}).get("kind"),
        "slide_count": (presentation or {}).get("slide_count"),
    } if presentation else None
    notes["transcript_available"] = False
    content_items_for_screen = screen_items or presentation_items
    notes["screen_share_content"] = build_screen_bullets(
        [
            {
                "text": item.get("text") or item.get("slide_title") or item.get("title"),
                "offset_seconds": (item.get("t_ms") or 0) / 1000.0,
            }
            for item in content_items_for_screen
        ]
    )
    notes["whiteboard_content"] = "\n".join(
        _dedupe_lines([i.get("text") for i in wb_items if i.get("text")])
    )
    notes["questions_asked"] = _dedupe_lines(
        [
            _as_str(t.get("message"))
            for t in (getattr(ls, "transcript", None) or [])
            if isinstance(t, dict) and _as_str(t.get("message")).endswith("?")
        ]
    )
    return ensure_notes_schema(notes, context=context), sources, warnings


async def build_notes_for_session(
    ls: Any,
    tracker: Optional[Any] = None,
    on_quick_notes: Optional[Any] = None,
    deadline: Optional[Any] = None,
) -> tuple[dict, dict, list[str]]:
    """Extract every source and merge into final notes. Never raises for one source."""
    if not getattr(settings, "notes_use_audio", False):
        return await _build_visual_notes_for_session(
            ls, tracker=tracker, on_quick_notes=on_quick_notes, deadline=deadline
        )
    if deadline is None:
        deadline = Deadline()

    warnings: list[str] = []
    sources = {"audio": False, "screen": False, "whiteboard": False, "chat": False}

    await _set_notes_stage(getattr(ls, "id", None), "transcribing", tracker)

    transcribe_max = float(getattr(settings, "notes_budget_transcribe", 25) or 25)
    ocr_max = float(getattr(settings, "notes_budget_ocr", 20) or 20)
    llm_max = float(getattr(settings, "notes_budget_llm", 25) or 25)

    transcribe_budget = deadline.stage_budget(transcribe_max)
    ocr_budget = deadline.stage_budget(ocr_max)

    async def _do_transcribe():
        try:
            return await asyncio.wait_for(
                transcribe_session_recording(ls, tracker=tracker, deadline=deadline),
                timeout=max(2.0, transcribe_budget + 0.5),
            )
        except asyncio.TimeoutError:
            logger.warning("[notes][transcribe] timed out after %.1fs", transcribe_budget)
            deadline.deadline_hit = True
            cached = get_cached_session_transcripts(str(getattr(ls, "id", "")))
            return cached, f"Audio transcription partial (timed out after {int(transcribe_budget)}s)."
        except TypeError:
            return await transcribe_session_recording(ls)
        except Exception as exc:
            logger.warning("[notes][transcribe] failed: %s", exc)
            return [], f"Audio transcription failed: {exc}"

    async def _do_ocr():
        images = await load_snapshot_images_for_notes(ls)
        if not images:
            return [], images, []
        try:
            try:
                items = await asyncio.wait_for(
                    extract_snapshot_ocr(images, tracker=tracker, deadline=deadline, budget=ocr_budget),
                    timeout=max(2.0, ocr_budget + 0.5),
                )
            except TypeError:
                items = await extract_snapshot_ocr(images)
            return items, images, []
        except asyncio.TimeoutError:
            logger.warning("[notes][ocr] timed out after %.1fs", ocr_budget)
            deadline.deadline_hit = True
            return [], images, [f"OCR text extraction partial (timed out after {int(ocr_budget)}s)."]
        except Exception as exc:
            logger.warning("[notes][ocr] extraction failed: %s", exc)
            return [], images, ["Screen/whiteboard text extraction failed."]

    trans_res, ocr_res = await asyncio.gather(_do_transcribe(), _do_ocr())
    transcript_segments, audio_warning = trans_res
    ocr_items, snapshot_images, ocr_warnings = ocr_res

    if audio_warning:
        warnings.append(audio_warning)
    if ocr_warnings:
        warnings.extend(ocr_warnings)
    if snapshot_images and not ocr_items:
        warnings.append("No readable text was found in the captured screen/whiteboard frames.")

    sources["audio"] = bool(transcript_segments)
    sources["screen"] = any(i.get("source") == "screen" for i in ocr_items)
    sources["whiteboard"] = any(i.get("source") == "whiteboard" for i in ocr_items)

    chat_entries = _chat_timeline_entries(ls)
    sources["chat"] = bool(chat_entries)

    timeline = merge_timeline(
        audio_segments=transcript_segments,
        ocr_items=ocr_items,
        chat_entries=chat_entries,
    )

    # Progressive Quick Notes: emit early deterministic notes if requested
    if on_quick_notes is not None and getattr(settings, "notes_quick_first", True):
        try:
            quick_fallback = build_deterministic_notes(
                skill=getattr(ls, "skill", "") or "",
                title=getattr(ls, "title", "") or "",
                timeline=timeline,
                description=getattr(ls, "description", "") or "",
            )
            quick_fallback["generated_by"] = "deterministic"
            quick_fallback["model"] = "deterministic"
            quick_fallback["content_validation"] = content_validation
            quick_notes = _populate_notes_fields(
                quick_fallback,
                ls=ls,
                timeline=timeline,
                sources=sources,
                warnings=warnings,
                transcript_segments=transcript_segments,
                ocr_items=ocr_items,
            )
            await on_quick_notes(quick_notes, sources, warnings)
        except Exception as exc:
            logger.warning("[notes] on_quick_notes hook failed: %s", exc)

    await _set_notes_stage(getattr(ls, "id", None), "summarizing", tracker)

    llm_budget = deadline.stage_budget(llm_max)
    if deadline.remaining() <= (deadline.reserve_for_render + 2.0) or llm_budget < 3.0:
        logger.info("[notes][summarize] Remaining time low (%.1fs); using deterministic notes", deadline.remaining())
        deadline.deadline_hit = True
        warnings.append("LLM stage skipped to meet 90s deadline; used deterministic notes.")
        notes = build_deterministic_notes(
            skill=getattr(ls, "skill", "") or "",
            title=getattr(ls, "title", "") or "",
            timeline=timeline,
        )
        notes["generated_by"] = "deterministic"
        notes["model"] = "deterministic"
    else:
        try:
            try:
                notes = await asyncio.wait_for(
                    summarize_timeline(
                        skill=getattr(ls, "skill", "") or "",
                        title=getattr(ls, "title", "") or "",
                        timeline=timeline,
                        transcript_available=bool(transcript_segments),
                        ocr_items=ocr_items,
                        chat_entries=chat_entries,
                        tracker=tracker,
                        deadline=deadline,
                    ),
                    timeout=max(2.0, llm_budget + 0.5),
                )
            except asyncio.TimeoutError:
                logger.warning("[notes][summarize] LLM timed out after %.1fs; falling back to deterministic", llm_budget)
                warnings.append(f"LLM summarization timed out after {int(llm_budget)}s; used deterministic notes.")
                deadline.deadline_hit = True
                notes = build_deterministic_notes(
                    skill=getattr(ls, "skill", "") or "",
                    title=getattr(ls, "title", "") or "",
                    timeline=timeline,
                )
                notes["generated_by"] = "fallback"
                notes["model"] = "deterministic"
        except TypeError:
            notes = await summarize_timeline(
                skill=getattr(ls, "skill", "") or "",
                title=getattr(ls, "title", "") or "",
                timeline=timeline,
                transcript_available=bool(transcript_segments),
                ocr_items=ocr_items,
                chat_entries=chat_entries,
            )

    await _set_notes_stage(getattr(ls, "id", None), "rendering", tracker)
    notes = _populate_notes_fields(
        notes,
        ls=ls,
        timeline=timeline,
        sources=sources,
        warnings=warnings,
        transcript_segments=transcript_segments,
        ocr_items=ocr_items,
    )
    return notes, sources, warnings


# ── Job lifecycle ───────────────────────────────────────────────────

_JOB_TASKS: dict[str, asyncio.Task] = {}


def _notes_timeout_seconds() -> int:
    return max(10, int(getattr(settings, "notes_job_timeout_seconds", 900) or 900))


async def enqueue_notes_job(
    session_id: Any,
    *,
    schedule: bool = True,
    force: bool = False,
) -> tuple[bool, str]:
    """Atomically queue a notes job.

    Returns ``(queued_now, current_status)``. A double trigger while already
    queued/processing/done returns the current status and does nothing.
    """
    from app.models.live_session import LiveSession
    from pymongo import ReturnDocument

    oid = _validate_session_id(session_id)
    collection = LiveSession.get_motor_collection()
    now = datetime.utcnow()

    allowed_statuses = ["not_started", "failed"]
    if force:
        allowed_statuses.append("not_available")

    updated = await collection.find_one_and_update(
        {
            "_id": oid,
            "$or": [
                {"notes_status": {"$in": allowed_statuses}},
                {"notes_status": {"$exists": False}},
            ],
        },
        {
            "$set": {
                "notes_status": "queued",
                "notes_stage": None,
                "notes_error": None,
                "notes_warnings": [],
                "notes_queued_at": now,
                "notes_started_at": None,
                "notes_heartbeat_at": None,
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
                "notes_quality": None,
                "notes_heartbeat_at": None,
                "notes_finished_at": now,
                "updated_at": now,
            }
        },
    )


async def _mark_notes_no_content(session_id: Any, validation: dict, warnings: list[str]) -> None:
    """Leave a clear error instead of generating a fabricated study document."""
    from app.models.live_session import LiveSession

    oid = _validate_session_id(session_id)
    now = datetime.utcnow()
    message = (
        "No presentation text or readable screen content was captured for this session. "
        "Upload the original PPTX/PDF or capture the shared screen, then generate notes again."
    )
    await LiveSession.get_motor_collection().update_one(
        {"_id": oid, "notes_status": "processing"},
        {
            "$set": {
                "notes_status": "not_available",
                "notes_stage": None,
                "notes_error": message,
                "notes_warnings": warnings,
                "notes_content_validation": validation,
                "notes_quality": None,
                "notes_heartbeat_at": None,
                "notes_finished_at": now,
                "updated_at": now,
            }
        },
    )
    logger.warning("[notes] session %s has no source content; notes marked not_available", session_id)


def cancel_notes_job(session_id: Any) -> bool:
    """Cancel the active asyncio Task running the notes pipeline for a session."""
    key = str(session_id)
    task = _JOB_TASKS.get(key)
    if task and not task.done():
        task.cancel()
        return True
    return False


async def _claim_session_notes_job(session_id: Any) -> Optional[dict]:
    from app.models.live_session import LiveSession
    from pymongo import ReturnDocument

    oid = _validate_session_id(session_id)
    now = datetime.utcnow()
    return await LiveSession.get_motor_collection().find_one_and_update(
        {"_id": oid, "notes_status": "queued"},
        {
            "$set": {
                "notes_status": "processing",
                "notes_stage": "preparing" if not getattr(settings, "notes_use_audio", False) else "transcribing",
                "notes_started_at": now,
                "notes_heartbeat_at": now,
                "notes_error": None,
                "updated_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
    )


async def _claim_next_queued_notes_job() -> Optional[dict]:
    from app.models.live_session import LiveSession
    from pymongo import ReturnDocument

    now = datetime.utcnow()
    return await LiveSession.get_motor_collection().find_one_and_update(
        {
            "notes_status": "queued",
            "$or": [
                {"notes_queued_at": {"$exists": False}},
                {"notes_queued_at": {"$lte": now}},
            ],
        },
        {
            "$set": {
                "notes_status": "processing",
                "notes_stage": "preparing" if not getattr(settings, "notes_use_audio", False) else "transcribing",
                "notes_started_at": now,
                "notes_heartbeat_at": now,
                "notes_error": None,
                "updated_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
        sort=[("notes_queued_at", 1)],
    )


async def _delete_gridfs_pdf(pdf_id: Any) -> None:
    if not pdf_id:
        return
    try:
        from bson import ObjectId
        from app.core.database import get_gridfs_bucket

        bucket = get_gridfs_bucket()
        if bucket is not None:
            await bucket.delete(ObjectId(str(pdf_id)))
    except Exception as exc:
        logger.debug("[notes] could not delete temporary notes PDF %s: %s", pdf_id, exc)


async def _fail_notes_job_without_pdf(session_id: Any, reason: str) -> None:
    from app.models.live_session import LiveSession

    oid = _validate_session_id(session_id)
    collection = LiveSession.get_motor_collection()
    doc = await collection.find_one(
        {"_id": oid, "notes_status": {"$in": ["queued", "processing"]}},
        {"notes_pdf_gridfs_id": 1},
    )
    if not doc:
        return
    await _delete_gridfs_pdf(doc.get("notes_pdf_gridfs_id"))
    now = datetime.utcnow()
    await collection.update_one(
        {"_id": oid, "notes_status": {"$in": ["queued", "processing"]}},
        {
            "$set": {
                "notes_status": "failed",
                "notes_stage": None,
                "notes_error": reason,
                "notes_quality": None,
                "notes_pdf_gridfs_id": None,
                "notes_heartbeat_at": None,
                "notes_finished_at": now,
                "updated_at": now,
            }
        },
    )
    logger.error("[notes] session %s failed without a notes PDF: %s", session_id, reason)


async def _heartbeat_notes_job(session_id: Any) -> None:
    from app.models.live_session import LiveSession

    oid = _validate_session_id(session_id)
    interval = max(1.0, float(getattr(settings, "notes_job_heartbeat_seconds", 15) or 15))
    while True:
        try:
            await asyncio.sleep(interval)
            await LiveSession.get_motor_collection().update_one(
                {"_id": oid, "notes_status": "processing"},
                {"$set": {"notes_heartbeat_at": datetime.utcnow(), "updated_at": datetime.utcnow()}},
            )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.debug("[notes] heartbeat update failed for %s: %s", session_id, exc)


async def _run_claimed_notes_job(session_id: Any, claimed: dict) -> None:
    deadline_sec = float(getattr(settings, "notes_job_deadline_seconds", 90) or 90)
    heartbeat_task: Optional[asyncio.Task] = None
    key = str(session_id)
    current = asyncio.current_task()
    if current is not None:
        _JOB_TASKS[key] = current
    try:
        heartbeat_task = asyncio.create_task(_heartbeat_notes_job(session_id))
        await asyncio.wait_for(
            _execute_claimed_notes_job(session_id, claimed),
            timeout=deadline_sec,
        )
    except asyncio.TimeoutError:
        reason = f"Notes generation exceeded the {int(deadline_sec)}s deadline; no partial notes were saved."
        logger.error("[notes] %s Session %s", reason, session_id)
        await _fail_notes_job_without_pdf(session_id, reason)
    except asyncio.CancelledError:
        logger.info("[notes] job cancelled for session %s", session_id)
        await _mark_notes_failed(session_id, "Notes generation was cancelled by user.")
        clear_cached_transcripts(key)
        raise
    except Exception as exc:
        logger.exception("[notes] job failed for session %s", session_id)
        await _mark_notes_failed(session_id, f"Notes generation failed: {exc}")
    finally:
        if heartbeat_task is not None:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass
        if _JOB_TASKS.get(key) is current:
            _JOB_TASKS.pop(key, None)
        clear_cached_transcripts(key)


async def _run_notes_job(session_id: Any) -> None:
    claimed = await _claim_session_notes_job(session_id)
    if claimed:
        await _run_claimed_notes_job(session_id, claimed)


async def _process_notes_job(session_id: Any) -> None:
    claimed = await _claim_session_notes_job(session_id)
    if claimed:
        await _execute_claimed_notes_job(session_id, claimed)


async def _execute_claimed_notes_job(session_id: Any, claimed: dict) -> None:
    from app.models.live_session import LiveSession

    oid = _validate_session_id(session_id)
    collection = LiveSession.get_motor_collection()
    now = datetime.utcnow()
    ls = await LiveSession.get(str(session_id))
    if ls is None:
        await _mark_notes_failed(session_id, "Live session not found.")
        return

    deadline = Deadline(settings.notes_job_deadline_seconds)
    tracker = TimingTracker(session_id=str(session_id))
    tracker.start("total")
    finalize_sec = getattr(ls, "recording_finalize_seconds", None)
    if finalize_sec is not None:
        tracker.set("finalize_recording", float(finalize_sec))

    quick_pdf_id_holder: list[str] = []

    async def _handle_quick_notes(quick_notes: dict, current_sources: dict, current_warnings: list[str]) -> None:
        try:
            if not (quick_notes.get("content_validation") or {}).get("is_valid"):
                return
            quick_pdf_id, _ = await _render_basic_notes_pdf(
                ls, quick_notes, tracker=tracker, require_content=True
            )
            if quick_pdf_id:
                quick_pdf_id_holder.append(quick_pdf_id)
                now_quick = datetime.utcnow()
                await collection.update_one(
                    {"_id": oid, "notes_status": "processing"},
                    {
                        "$set": {
                            "notes_pdf_gridfs_id": quick_pdf_id,
                            "notes_quality": "quick",
                            "notes_stage": "summarizing",
                            "notes_json": quick_notes,
                            "notes_timings": tracker.to_dict(),
                            "updated_at": now_quick,
                        }
                    },
                )
                logger.info("[notes] progressive quick PDF %s generated for session %s", quick_pdf_id, session_id)
        except Exception as exc:
            logger.warning("[notes] failed to render progressive quick PDF: %s", exc)

    notes, sources, warnings = await build_notes_for_session(
        ls, tracker=tracker, on_quick_notes=_handle_quick_notes, deadline=deadline
    )
    notes["sources"] = sources

    validation = notes.get("content_validation") or {}
    if not validation.get("is_valid"):
        validation.setdefault("is_valid", False)
        warnings.append("No readable presentation or screen content was available; no notes PDF was generated.")
        await _mark_notes_no_content(session_id, validation, warnings)
        return

    await _set_notes_stage(session_id, "building_pdf" if not getattr(settings, "notes_use_audio", False) else "rendering", tracker)
    render_timeout = max(3.0, deadline.stage_budget(getattr(settings, "notes_budget_render", 5) or 5, reserve=0.0))
    page_count = None
    try:
        pdf_res = await _render_basic_notes_pdf(
            ls, notes, tracker=tracker, timeout=render_timeout,
            return_page_count=True, require_content=True,
        )
        if len(pdf_res) == 3:
            pdf_id, pdf_warning, page_count = pdf_res
        else:
            pdf_id, pdf_warning = pdf_res
    except TypeError:
        try:
            pdf_id, pdf_warning = await _render_basic_notes_pdf(
                ls, notes, tracker=tracker, timeout=render_timeout, require_content=True
            )
        except TypeError:
            pdf_id, pdf_warning = await _render_basic_notes_pdf(ls, notes)
    if pdf_warning:
        warnings.append(pdf_warning)
    notes["warnings"] = warnings
    if pdf_id:
        notes["notes_pdf_gridfs_id"] = pdf_id
    if page_count:
        notes["page_count"] = page_count

    if not pdf_id:
        await _fail_notes_job_without_pdf(
            session_id,
            "Final notes PDF could not be rendered; no partial notes were saved.",
        )
        return

    if quick_pdf_id_holder and quick_pdf_id_holder[-1] != pdf_id:
        await _delete_gridfs_pdf(quick_pdf_id_holder[-1])

    finished = datetime.utcnow()
    tracker.stop("total")
    total_sec = tracker.get("total", 0.0)
    tracker.set("total_seconds", total_sec)
    tracker.set("deadline_hit", bool(deadline.deadline_hit or total_sec >= deadline.total_seconds))
    tracker.set("partial", False)
    timings = tracker.to_dict()
    timings["gemini_tokens"] = {
        "prompt": tracker.get("gemini_prompt_tokens", 0),
        "candidates": tracker.get("gemini_candidates_tokens", 0),
        "total": tracker.get("gemini_total_tokens", 0),
    }
    notes["timings"] = timings
    quality = "full"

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
                "notes_page_count": page_count,
                "notes_quality": quality,
                "notes_content_validation": validation,
                "notes_timings": timings,
                "notes_finished_at": finished,
                "notes_started_at": claimed.get("notes_started_at") or now,
                "notes_heartbeat_at": None,
                "updated_at": finished,
                "ai_notes": json.dumps(notes, ensure_ascii=False, default=str),
            }
        },
    )
    if result.modified_count:
        await _notify_notes_ready(oid, notes, sources)
    logger.info("[notes][timings] session=%s timings=%s", session_id, timings)


async def _render_basic_notes_pdf(
    ls: Any,
    notes: dict,
    tracker: Optional[Any] = None,
    timeout: Optional[float] = None,
    return_page_count: bool = False,
    require_content: bool = False,
) -> tuple:
    try:
        from app.services.notes_pdf import notes_pdf_filename, render_notes_pdf
        from app.services.reportlab_notes_pdf import has_meaningful_note_content, render_notes_pdf_reportlab
        from app.services.session_notes import basic_session_notes, enrich_session_notes

        projection = ensure_notes_schema(notes)
        base = await basic_session_notes(ls, 0)
        merged = {**base, **{k: v for k, v in projection.items() if k not in ("date", "time")}}
        enriched = await enrich_session_notes(ls, merged, 0, viewer_is_teacher=True)
        enriched["sources"] = projection.get("sources") or notes.get("sources") or {}
        enriched["warnings"] = projection.get("warnings") or notes.get("warnings") or []
        if require_content and not has_meaningful_note_content(enriched):
            message = (
                "No presentation or screen content was extracted. A notes PDF was not generated "
                "to avoid producing a generic placeholder document."
            )
            if return_page_count:
                return None, message, None
            return None, message
        t_pdf0 = time.perf_counter()
        pdf_timeout = float(timeout if timeout is not None else (getattr(settings, "notes_pdf_timeout_seconds", 60) or 60))
        page_count = None
        try:
            engine = (getattr(settings, "notes_pdf_engine", "reportlab") or "reportlab").strip().lower()
            renderer = render_notes_pdf_reportlab if engine == "reportlab" else render_notes_pdf
            renderer_kwargs = {"return_page_count": True}
            if engine == "reportlab":
                renderer_kwargs["require_content"] = require_content
            render_res = await asyncio.wait_for(
                asyncio.to_thread(
                    renderer,
                    enriched,
                    getattr(ls, "skill", "") or "",
                    **renderer_kwargs,
                ),
                timeout=pdf_timeout,
            )
            if isinstance(render_res, tuple):
                pdf_bytes, page_count = render_res
            else:
                pdf_bytes = render_res
        except asyncio.TimeoutError:
            logger.warning("[notes] PDF rendering timed out after %ds", pdf_timeout)
            err_msg = f"The session notes PDF rendering timed out after {int(pdf_timeout)}s."
            if return_page_count:
                return None, err_msg, None
            return None, err_msg
        except ValueError as exc:
            logger.warning("[notes] PDF rendering rejected empty content: %s", exc)
            if return_page_count:
                return None, str(exc), None
            return None, str(exc)

        pdf_dur = time.perf_counter() - t_pdf0
        if tracker is not None:
            tracker.add("pdf_render", pdf_dur)
            tracker.log_stage("pdf_render", pdf_dur)

        if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
            if return_page_count:
                return None, "The session notes PDF could not be rendered.", None
            return None, "The session notes PDF could not be rendered."
        from app.core.database import get_gridfs_bucket

        bucket = get_gridfs_bucket()
        if bucket is None:
            if return_page_count:
                return None, "The session notes PDF was rendered but GridFS is unavailable.", None
            return None, "The session notes PDF was rendered but GridFS is unavailable."
        filename = notes_pdf_filename(
            getattr(ls, "skill", "") or "",
            getattr(ls, "ended_at", None) or getattr(ls, "scheduled_time", None),
        )

        t_store0 = time.perf_counter()
        file_id = await bucket.upload_from_stream(
            filename,
            pdf_bytes,
            metadata={"contentType": "application/pdf", "session_id": str(ls.id), "kind": "session_notes_pdf"},
        )
        if tracker is not None:
            tracker.add("gridfs_store", time.perf_counter() - t_store0)
        logger.info(
            "[NOTES] PDF generated: %s (%d bytes, %s pages)",
            file_id, len(pdf_bytes), page_count if page_count is not None else "unknown",
        )

        if return_page_count:
            return str(file_id), None, page_count
        return str(file_id), None
    except Exception as exc:
        logger.warning("[notes] PDF rendering failed for %s: %s", getattr(ls, "id", "?"), exc)
        if return_page_count:
            return None, "The session notes PDF could not be rendered.", None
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


async def recover_stuck_notes_jobs(
    stuck_seconds: Optional[int] = None,
    stuck_minutes: Optional[int] = None,
) -> int:
    """Requeue stale queued jobs and fail stale processing jobs without partial PDFs."""
    from app.models.live_session import LiveSession

    deadline_sec = float(getattr(settings, "notes_job_deadline_seconds", 90) or 90)
    if stuck_minutes is not None:
        stuck_seconds = float(stuck_minutes) * 60.0
    sec = float(stuck_seconds if stuck_seconds is not None else (deadline_sec + 30.0))
    threshold = datetime.utcnow() - timedelta(seconds=max(1.0, sec))
    now = datetime.utcnow()
    collection = LiveSession.get_motor_collection()

    queued_stale_seconds = float(
        getattr(settings, "notes_queued_stale_seconds", 120) or 120
    )
    if stuck_seconds is not None:
        queued_stale_seconds = sec
    queued_threshold = now - timedelta(seconds=max(1.0, queued_stale_seconds))
    requeued = await collection.update_many(
        {
            "notes_status": "queued",
            "$or": [
                {"notes_queued_at": {"$lt": queued_threshold}},
                {"notes_queued_at": None, "updated_at": {"$lt": queued_threshold}},
                {"notes_queued_at": None, "notes_started_at": {"$lt": queued_threshold}},
                {"notes_queued_at": None, "created_at": {"$lt": queued_threshold}},
            ],
        },
        {
            "$set": {
                "notes_queued_at": now,
                "notes_stage": None,
                "notes_error": None,
                "notes_heartbeat_at": None,
                "updated_at": now,
            }
        },
    )

    cursor = collection.find(
        {
            "notes_status": "processing",
            "$or": [
                {"notes_heartbeat_at": {"$lt": threshold}},
                {"notes_heartbeat_at": None, "notes_started_at": {"$lt": threshold}},
                {"notes_heartbeat_at": {"$exists": False}, "notes_started_at": {"$lt": threshold}},
                {"updated_at": {"$lt": threshold}},
                {"created_at": {"$lt": threshold}},
            ],
        }
    )
    stuck_docs = [doc async for doc in cursor]
    recovered = int(requeued.modified_count or 0)

    for doc in stuck_docs:
        sid = str(doc["_id"])
        await _fail_notes_job_without_pdf(
            sid,
            f"Notes generation stalled for more than {int(sec)}s; no partial notes were saved.",
        )
        recovered += 1

    if recovered:
        logger.warning("[notes] recovered %d stuck notes job(s)", recovered)
    return recovered


async def reconcile_not_available_sessions(stale_days: Optional[int] = None) -> int:
    """Mark sessions older than stale_days with no recording and no notes as not_available."""
    from app.models.live_session import LiveSession

    days = int(stale_days if stale_days is not None else (getattr(settings, "notes_stale_days", 7) or 7))
    threshold = datetime.utcnow() - timedelta(days=max(1, days))
    now = datetime.utcnow()
    collection = LiveSession.get_motor_collection()

    result = await collection.update_many(
        {
            "notes_status": {"$nin": ["done", "processing"]},
            "$or": [
                {"recording_file_id": None},
                {"recording_file_id": ""},
                {"recording_file_id": {"$exists": False}},
            ],
            "$and": [
                {"$or": [
                    {"notes_json": None},
                    {"notes_json": {"$exists": False}},
                ]},
                {"$or": [
                    {"notes_pdf_gridfs_id": None},
                    {"notes_pdf_gridfs_id": {"$exists": False}},
                ]},
                {"$or": [
                    {"ended_at": {"$lt": threshold}},
                    {"class_started_at": {"$lt": threshold}},
                    {"scheduled_time": {"$lt": threshold}},
                    {"created_at": {"$lt": threshold}},
                ]},
            ],
        },
        {
            "$set": {
                "notes_status": "not_available",
                "notes_stage": None,
                "notes_error": None,
                "updated_at": now,
            }
        },
    )
    if result.modified_count:
        logger.info("[notes] marked %d stale session(s) as notes_status='not_available'", result.modified_count)
    return int(result.modified_count or 0)


async def start_notes_worker(interval_seconds: Optional[float] = None) -> None:
    """Durable queue worker that claims and runs queued notes jobs across restarts."""
    poll = float(
        interval_seconds
        if interval_seconds is not None
        else (getattr(settings, "notes_worker_poll_seconds", 2.0) or 2.0)
    )
    poll = max(0.25, poll)
    logger.info("[notes][worker] Background notes worker started (poll=%.1fs)", poll)
    while True:
        try:
            claimed = await _claim_next_queued_notes_job()
            if claimed:
                await _run_claimed_notes_job(str(claimed["_id"]), claimed)
            else:
                await asyncio.sleep(poll)
        except asyncio.CancelledError:
            logger.info("[notes][worker] Background notes worker cancelled")
            break
        except Exception as exc:
            logger.warning("[notes][worker] Worker loop iteration failed: %s", exc)
            await asyncio.sleep(poll)


async def start_notes_sweeper(interval_seconds: int = 60) -> None:
    """Periodic background task that cleans up stuck jobs and stale sessions."""
    logger.info("[notes][sweeper] Background sweeper started (interval=%ds)", interval_seconds)
    while True:
        try:
            await asyncio.sleep(interval_seconds)
            recovered = await recover_stuck_notes_jobs()
            stale_old = await reconcile_not_available_sessions()
            if recovered or stale_old:
                logger.info("[notes][sweeper] Recovered %d stuck jobs, %d old sessions marked not_available", recovered, stale_old)
        except asyncio.CancelledError:
            logger.info("[notes][sweeper] Background sweeper cancelled")
            break
        except Exception as exc:
            logger.warning("[notes][sweeper] Sweeper loop iteration failed: %s", exc)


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
    """Run startup recovery for stuck notes jobs, stale live sessions, and old not_available sessions."""
    result = {"stuck_jobs": 0, "stale_sessions": 0, "not_available_sessions": 0}
    try:
        result["stuck_jobs"] = await recover_stuck_notes_jobs()
    except Exception:
        logger.exception("[notes] stuck-job recovery failed")
    try:
        result["not_available_sessions"] = await reconcile_not_available_sessions()
    except Exception:
        logger.exception("[notes] not_available reconciliation failed")
    try:
        result["stale_sessions"] = await reconcile_stale_live_sessions()
    except Exception:
        logger.exception("[notes] stale live session reconciliation failed")
    return result
