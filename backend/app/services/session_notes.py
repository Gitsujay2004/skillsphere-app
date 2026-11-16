import io
import logging
import os
import re
import unicodedata
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from app.core.gemini import get_gemini_client

logger = logging.getLogger(__name__)


def _as_clean_str(value: Any) -> str:
    """Coerce arbitrary values (strings, lists, dicts, numbers) into clean text."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = [_as_clean_str(item) for item in value]
        return "\n".join(p for p in parts if p)
    if isinstance(value, dict):
        parts = [f"{k}: {_as_clean_str(v)}" for k, v in value.items() if _as_clean_str(v)]
        return "\n".join(parts)
    return str(value).strip()


def _as_clean_str_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [line.strip() for line in value.splitlines() if line.strip()]
    if isinstance(value, list):
        items = [_as_clean_str(v) for v in value]
        return [item for item in items if item]
    cleaned = _as_clean_str(value)
    return [cleaned] if cleaned else []


async def _generate_description(skill: str) -> Optional[str]:
    """Generate a short 2-line description of a session on ``skill``.

    Uses a single lightweight Gemini text call (no audio/video involved).
    Returns ``None`` if the AI backend is unavailable or the call fails.
    """
    model = get_gemini_client()
    if not model:
        return None

    prompt = (
        f"Write exactly 2 short, natural sentences about what a student "
        f"would learn in a session on {skill}. Start directly with the "
        f"skill content. Do NOT begin with generic lead-ins such as "
        f"'In a typical session', 'In this session', or 'Students will "
        f"learn'. Be specific and concise, with no lists or bullet points."
    )

    try:
        response = model.generate_content(
            prompt,
            generation_config={"temperature": 0.4, "max_output_tokens": 128},
        )
        text = (response.text or "").strip()
        return text or None
    except Exception as e:
        logger.error(f"Notes description generation failed: {e}")
        return None


def _to_local(scheduled, tz_offset_minutes=0):
    """Shift a naive-UTC scheduled time into the viewer's local time.

    ``tz_offset_minutes`` is the browser's ``getTimezoneOffset()`` value
    (UTC minus local time in minutes), so local = UTC - offset. A negative
    value (east of UTC, e.g. India) moves the time forward; a positive value
    (west of UTC) moves it back. Falls back to UTC when the offset is unset.
    """
    if scheduled is None:
        return None
    return scheduled - timedelta(minutes=tz_offset_minutes or 0)


async def basic_session_notes(ls, tz_offset_minutes: int = 0) -> dict:
    """Build the guaranteed-minimum notes block for any session.

    This never fails: it only uses data already stored on the LiveSession
    (skill, title, scheduled time, duration) plus the participant names. The
    PDF layer always has this, so a download can never be blocked on AI.
    """
    from app.models.user import User

    teacher = await User.get(ls.teacher_id)
    teacher_name = teacher.name if teacher else "Unknown"
    student = await User.get(ls.student_id)
    student_name = student.name if student else "Unknown"

    local = _to_local(ls.scheduled_time, tz_offset_minutes)
    if local is not None:
        date = local.strftime("%B %d, %Y")
        time = local.strftime("%I:%M %p").lstrip("0")
    else:
        date, time = "", ""
    duration_minutes = ls.duration_minutes
    custom_title = (getattr(ls, "title", None) or "").strip()

    return {
        "title": custom_title or f"{ls.skill} — Session Notes",
        "date": date,
        "time": time,
        "duration": f"{duration_minutes} minute{'s' if duration_minutes != 1 else ''}",
        "teacher": teacher_name,
        "student": student_name,
    }


def _format_duration_seconds(seconds: Optional[int]) -> str:
    if not seconds or seconds <= 0:
        return ""
    mins = int(seconds // 60)
    secs = int(seconds % 60)
    if mins > 0 and secs > 0:
        return f"{mins} min {secs} sec"
    if mins > 0:
        return f"{mins} minute{'s' if mins != 1 else ''}"
    return f"{secs} sec"


def _format_iso_local(value: Any, tz_offset_minutes: int = 0) -> str:
    if value is None:
        return ""
    dt = None
    if isinstance(value, datetime):
        if value.tzinfo:
            from datetime import timezone as _tz
            dt = value.astimezone(_tz.utc).replace(tzinfo=None)
        else:
            dt = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo:
                from datetime import timezone as _tz
                dt = parsed.astimezone(_tz.utc).replace(tzinfo=None)
            else:
                dt = parsed
        except ValueError:
            return value
    if dt is None:
        return ""
    local_dt = _to_local(dt, tz_offset_minutes)
    return local_dt.strftime("%b %d, %Y %I:%M %p").replace(" 0", " ")


async def enrich_session_notes(
    ls,
    base_notes: dict,
    tz_offset_minutes: int = 0,
    viewer_is_teacher: bool = True,
) -> dict:
    """Attach full structured session context (discussion, key points,
    screen-sharing summary & snapshot metadata, recording reference) to notes.
    """
    notes = dict(base_notes or {})
    notes.setdefault("skill", ls.skill)

    custom_title = _as_clean_str(getattr(ls, "title", None))
    if custom_title:
        notes["title"] = custom_title

    session_agenda = _as_clean_str(getattr(ls, "description", None))
    if session_agenda and not _as_clean_str(notes.get("session_agenda")):
        notes["session_agenda"] = session_agenda

    # Actual elapsed duration from attendance / recording / ended_at
    attendance = getattr(ls, "attendance", None) or []
    att_durations = [int(a.get("duration_seconds") or 0) for a in attendance if isinstance(a, dict) and a.get("duration_seconds")]
    actual_secs = max(att_durations) if att_durations else (getattr(ls, "recording_duration_seconds", None) or 0)
    if not actual_secs and getattr(ls, "ended_at", None) and getattr(ls, "scheduled_time", None):
        sched_naive = ls.scheduled_time.replace(tzinfo=None) if ls.scheduled_time.tzinfo else ls.scheduled_time
        ended_naive = ls.ended_at.replace(tzinfo=None) if ls.ended_at.tzinfo else ls.ended_at
        diff = int((ended_naive - sched_naive).total_seconds())
        if 0 < diff <= (ls.duration_minutes or 60) * 60 * 3:
            actual_secs = diff
    actual_disp = _format_duration_seconds(actual_secs)
    if actual_disp:
        notes["actual_duration"] = actual_disp

    # Discussion content from transcript / chat
    transcript = getattr(ls, "transcript", None) or []
    discussion_lines: list[str] = []
    for entry in transcript:
        if not isinstance(entry, dict):
            continue
        speaker = _as_clean_str(entry.get("name")) or "Participant"
        msg = _as_clean_str(entry.get("message"))
        if not msg:
            continue
        ts_str = _format_iso_local(entry.get("timestamp"), tz_offset_minutes)
        prefix = f"[{ts_str}] " if ts_str else ""
        discussion_lines.append(f"{prefix}{speaker}: {msg}")
    if discussion_lines:
        notes["discussion_content"] = discussion_lines

    # Important points discussed
    points: list[str] = []
    for key in ("important_points", "key_topics", "important_explanations", "key_takeaways"):
        for item in _as_clean_str_list(notes.get(key)):
            if item not in points:
                points.append(item)

    if session_agenda and session_agenda not in points:
        points.append(f"Session objective: {session_agenda}")

    for entry in transcript:
        if not isinstance(entry, dict):
            continue
        msg = _as_clean_str(entry.get("message"))
        speaker = _as_clean_str(entry.get("name")) or "Participant"
        if msg and len(msg) >= 10:
            item = f"{speaker}: {msg[:180]}{'...' if len(msg) > 180 else ''}"
            if item not in points and len(points) < 8:
                points.append(item)

    if getattr(ls, "whiteboard_actions", 0):
        wb_point = f"Interactive whiteboard used ({ls.whiteboard_actions} drawing action{'s' if ls.whiteboard_actions != 1 else ''})."
        if wb_point not in points:
            points.append(wb_point)

    raw_snapshots = getattr(ls, "screen_snapshots", None) or []
    screen_used = bool(
        getattr(ls, "screen_share_used", False)
        or any((s.get("type") or "screen") == "screen" for s in raw_snapshots)
    )
    formatted_snapshots = []
    for idx, snap in enumerate(raw_snapshots):
        snap_type = snap.get("type") or "screen"
        label = (snap.get("label") or "").strip() or (
            f"{'Whiteboard' if snap_type == 'whiteboard' else 'Shared Screen'} Snapshot #{idx + 1}"
        )
        source = snap.get("source") or "auto"
        captured_local = _format_iso_local(snap.get("captured_at"), tz_offset_minutes)
        formatted_snapshots.append({
            "id": str(snap.get("id") or snap.get("file_id") or idx),
            "file_id": str(snap.get("file_id") or ""),
            "type": snap_type,
            "offset_seconds": snap.get("offset_seconds"),
            "label": label,
            "source": source,
            "captured_at": captured_local or str(snap.get("captured_at") or ""),
            "image_url": f"/api/live-sessions/{ls.id}/snapshots/{snap.get('id') or snap.get('file_id')}",
        })
        if label and not label.startswith("Shared Screen Snapshot #"):
            snap_pt = f"Screen capture ({label})"
            if snap_pt not in points and len(points) < 10:
                points.append(snap_pt)

    if not points and (notes.get("description") or ls.skill):
        points.append(f"Live instruction and guided practice focused on {ls.skill}.")

    notes["important_points"] = _dedupe_lines(points)

    if screen_used:
        if formatted_snapshots:
            ss_summary = (
                f"Teacher shared their screen during the session; "
                f"{len(formatted_snapshots)} snapshot{'s' if len(formatted_snapshots) != 1 else ''} "
                f"captured and attached below."
            )
        else:
            ss_summary = "Teacher shared their screen during the live session."
    else:
        ss_summary = "No screen-sharing snapshots were captured during this session."

    notes["screen_sharing"] = {
        "used": screen_used,
        "snapshot_count": len(formatted_snapshots),
        "summary": ss_summary,
        "snapshots": formatted_snapshots,
    }

    has_rec = bool(getattr(ls, "recording_file_id", None))
    rec_secs = getattr(ls, "recording_duration_seconds", None)
    shared = bool(getattr(ls, "recording_shared_with_student", True))
    permitted = has_rec and (viewer_is_teacher or shared)
    notes["recording_info"] = {
        "available": has_rec,
        "permitted": permitted,
        "shared_with_student": shared,
        "duration_seconds": rec_secs,
        "duration_display": _format_duration_seconds(rec_secs) if rec_secs else "",
        "reference": f"/api/live-sessions/{ls.id}/recording" if permitted else None,
        "viewer_route": f"/classroom/{ls.id}/notes" if permitted else None,
        "file_id": str(ls.recording_file_id) if permitted else None,
    }

    events = getattr(ls, "events", None) or []
    if events:
        notes["session_timeline"] = [
            {
                **event,
                "timestamp": _format_iso_local(event.get("timestamp"), tz_offset_minutes)
                or str(event.get("timestamp") or ""),
            }
            for event in events
            if isinstance(event, dict)
        ]

    return notes


async def real_session_summary(ls) -> Optional[str]:
    """Describe what actually happened using data logged during the session.

    Draws on attendance records (who joined and for how long), in-classroom
    chat/transcript messages, and whiteboard activity. Returns ``None`` when
    the session has no real recorded activity to draw from.
    """
    from app.models.user import User

    teacher = await User.get(ls.teacher_id)
    teacher_name = teacher.name if teacher else "Teacher"
    student = await User.get(ls.student_id)
    student_name = student.name if student else "Student"

    attendance = ls.attendance or []
    attended = [a for a in attendance if a.get("join_time") or (a.get("duration_seconds") or 0) > 0]

    if not attended and (ls.chat_count or 0) == 0 and (ls.whiteboard_actions or 0) == 0:
        return None

    parts = []

    if attended:
        joined_ids = {str(a.get("user_id", "")) for a in attended}
        teacher_joined = str(ls.teacher_id) in joined_ids
        student_joined = str(ls.student_id) in joined_ids
        if teacher_joined and student_joined:
            parts.append(
                f"Both {teacher_name} (teacher) and {student_name} (student) joined the live session."
            )
        elif teacher_joined:
            parts.append(f"{teacher_name} (teacher) joined the live session.")
        elif student_joined:
            parts.append(f"{student_name} (student) joined the live session.")

        durations = [a.get("duration_seconds") or 0 for a in attended]
        best = max(durations)
        if best >= 60:
            minutes = int(best // 60)
            seconds = int(best % 60)
            if seconds:
                parts.append(f"The active participant stayed for about {minutes} min {seconds} sec.")
            else:
                parts.append(f"The active participant stayed for about {minutes} minutes.")
        else:
            parts.append("The participants connected only briefly.")

    messages = [(t.get("name") or "Participant", (t.get("message") or "").strip()) for t in (ls.transcript or [])]
    messages = [(n, m) for n, m in messages if m]
    if messages:
        parts.append("Highlights from the chat:")
        for name, msg in messages[:2]:
            clipped = msg[:140] + "\u2026" if len(msg) > 140 else msg
            parts.append(f"\u2022 {name}: \"{clipped}\"")
    elif ls.chat_count:
        parts.append(f"{ls.chat_count} chat message{'s' if ls.chat_count != 1 else ''} were exchanged during the session.")

    if ls.whiteboard_actions:
        parts.append(f"The whiteboard was used {ls.whiteboard_actions} time{'s' if ls.whiteboard_actions != 1 else ''}.")

    return "\n".join(parts)


async def generate_session_notes(ls, tz_offset_minutes: int = 0) -> dict:
    """Generate complete structured notes for a LiveSession.

    Combines session metadata, logged classroom activity (attendance,
    discussion chat, whiteboard, screen-sharing snapshots, recording reference),
    and optional Gemini summary when no logged activity exists yet.
    """
    notes = await basic_session_notes(ls, tz_offset_minutes)

    summary = await real_session_summary(ls)
    if summary:
        notes["description"] = summary
    else:
        description = await _generate_description(ls.skill)
        if description:
            notes["description"] = description
        elif getattr(ls, "description", None):
            notes["description"] = ls.description.strip()
        else:
            notes["description"] = f"Live mentoring session covering {ls.skill}."

    return await enrich_session_notes(ls, notes, tz_offset_minutes)


_UNICODE_TO_ASCII = {
    "\u2014": " - ",  # em-dash (—)
    "\u2013": "-",    # en-dash (–)
    "\u2018": "'",    # left single quotation mark (')
    "\u2019": "'",    # right single quotation mark (')
    "\u201c": '"',    # left double quotation mark (")
    "\u201d": '"',    # right double quotation mark (")
    "\u2026": "...",  # horizontal ellipsis (…)
    "\u00a0": " ",    # non-breaking space
    "\u2212": "-",    # minus sign (−)
    "\u2022": "-",    # bullet (•)
    "\u2192": "->",   # right arrow (→)
    "\u2190": "<-",   # left arrow (←)
    "\u2264": "<=",   # less than or equal (≤)
    "\u2265": ">=",   # greater than or equal (≥)
    "\u2260": "!=",   # not equal (≠)
}

_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def _sanitize_control_chars(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "  ")
    return _CTRL_CHARS_RE.sub("", text)


def _soft_wrap_long_tokens(text: str, max_token_len: int = 64) -> str:
    """Break extraordinarily long contiguous words/URLs cleanly so text wraps."""
    out_lines: list[str] = []
    for line in text.split("\n"):
        words = line.split(" ")
        new_words: list[str] = []
        for word in words:
            if len(word) <= max_token_len:
                new_words.append(word)
            else:
                chunks = [word[i:i + max_token_len] for i in range(0, len(word), max_token_len)]
                new_words.append(" ".join(chunks))
        out_lines.append(" ".join(new_words))
    return "\n".join(out_lines)


def _pdf_safe(value) -> str:
    """Coerce a value to a str that fpdf2 core fonts (latin-1) can render."""
    if value is None:
        return ""
    s = _sanitize_control_chars(value if isinstance(value, str) else str(value))
    for char, replacement in _UNICODE_TO_ASCII.items():
        s = s.replace(char, replacement)
    return s.encode("latin-1", errors="replace").decode("latin-1")


@lru_cache(maxsize=8)
def _load_font_codepoints(font_path: str) -> Optional[frozenset[int]]:
    try:
        from fontTools.ttLib import TTFont

        with TTFont(font_path, fontNumber=0) as tt:
            cmap = tt.getBestCmap()
            if cmap:
                return frozenset(cmap.keys())
    except Exception as exc:
        logger.debug("Could not inspect cmap for %s: %s", font_path, exc)
    return None


@lru_cache(maxsize=1)
def _discover_unicode_font_spec() -> Optional[dict[str, str]]:
    """Locate a Unicode-capable TrueType font family on disk cleanly."""
    backend_fonts = Path(__file__).resolve().parent.parent / "assets" / "fonts"
    candidates = [
        {
            "family": "SkillSphereUnicode",
            "regular": str(backend_fonts / "DejaVuSans.ttf"),
            "bold": str(backend_fonts / "DejaVuSans-Bold.ttf"),
            "italic": str(backend_fonts / "DejaVuSans-Oblique.ttf"),
        },
        {
            "family": "SkillSphereUnicode",
            "regular": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "bold": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "italic": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
        },
        {
            "family": "SkillSphereUnicode",
            "regular": "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "bold": "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "italic": "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
        },
        {
            "family": "SkillSphereUnicode",
            "regular": "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
            "bold": "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "italic": "/usr/share/fonts/truetype/noto/NotoSans-Italic.ttf",
        },
        {
            "family": "SkillSphereUnicode",
            "regular": r"C:\Windows\Fonts\segoeui.ttf",
            "bold": r"C:\Windows\Fonts\segoeuib.ttf",
            "italic": r"C:\Windows\Fonts\segoeuii.ttf",
        },
        {
            "family": "SkillSphereUnicode",
            "regular": r"C:\Windows\Fonts\arial.ttf",
            "bold": r"C:\Windows\Fonts\arialbd.ttf",
            "italic": r"C:\Windows\Fonts\ariali.ttf",
        },
        {
            "family": "SkillSphereUnicode",
            "regular": "/System/Library/Fonts/Supplemental/Arial.ttf",
            "bold": "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "italic": "/System/Library/Fonts/Supplemental/Arial Italic.ttf",
        },
    ]
    for spec in candidates:
        if os.path.isfile(spec["regular"]):
            return spec
    return None


def _prepare_unicode_text(value: Any, supported_codepoints: Optional[frozenset[int]]) -> str:
    """Prepare text preserving Unicode characters supported by the active font."""
    if value is None:
        return ""
    if supported_codepoints is None:
        return _pdf_safe(value)

    raw = _sanitize_control_chars(_as_clean_str(value) if not isinstance(value, str) else value)
    out: list[str] = []
    for ch in raw:
        code = ord(ch)
        if ch == "\n" or code in supported_codepoints:
            out.append(ch)
        elif ch in _UNICODE_TO_ASCII:
            out.append(_UNICODE_TO_ASCII[ch])
        else:
            norm = unicodedata.normalize("NFKD", ch)
            ascii_piece = norm.encode("ascii", "ignore").decode("ascii")
            out.append(ascii_piece if ascii_piece else "?")
    return "".join(out)


def create_skillsphere_pdf_class():
    """Return a configured FPDF subclass with safe layout helpers and Unicode font support."""
    from fpdf import FPDF

    class SkillSpherePDF(FPDF):
        def __init__(
            self,
            header_title: str = "SkillSphere Session Notes",
            footer_prefix: str = "SkillSphere Live Classroom",
        ):
            super().__init__(orientation="P", unit="mm", format="A4")
            self.header_title = header_title
            self.footer_prefix = footer_prefix
            self.font_family_name = "Helvetica"
            self.supported_codepoints: Optional[frozenset[int]] = None

            self.set_margins(15, 32, 15)
            self.set_auto_page_break(auto=True, margin=20)
            self._init_fonts()
            self.alias_nb_pages()

        def _init_fonts(self) -> None:
            spec = _discover_unicode_font_spec()
            if not spec:
                return
            reg = spec["regular"]
            bold = spec["bold"] if os.path.isfile(spec["bold"]) else reg
            italic = spec["italic"] if os.path.isfile(spec["italic"]) else reg
            try:
                self.add_font(spec["family"], "", reg)
                self.add_font(spec["family"], "B", bold)
                self.add_font(spec["family"], "I", italic)
                self.font_family_name = spec["family"]
                self.supported_codepoints = _load_font_codepoints(reg)
            except Exception as exc:
                logger.warning("Falling back to Helvetica PDF font: %s", exc)
                self.font_family_name = "Helvetica"
                self.supported_codepoints = None

        def prepare_text(self, value: Any) -> str:
            return _prepare_unicode_text(value, self.supported_codepoints)

        def usable_width(self) -> float:
            """Printable horizontal width accounting strictly for page margins."""
            return max(10.0, float(self.w) - float(self.l_margin) - float(self.r_margin))

        def ensure_cursor_in_bounds(self, min_width: float = 20.0) -> float:
            """Reset cursor X to left margin if near/beyond right margin and return usable width."""
            max_x = float(self.w) - float(self.r_margin)
            if self.get_x() < float(self.l_margin) or (max_x - self.get_x()) < min_width:
                self.set_x(float(self.l_margin))
            avail = max_x - self.get_x()
            if avail <= 0:
                self.set_x(float(self.l_margin))
                avail = self.usable_width()
            return avail

        def render_wrapped_text(
            self,
            value: Any,
            line_height: float = 5.5,
            width: Optional[float] = None,
            align: str = "L",
            reset_x: bool = True,
        ) -> None:
            """Render text with explicit positive width and X-reset to avoid FPDFException."""
            cleaned = self.prepare_text(value)
            if not cleaned:
                return

            if reset_x:
                self.set_x(float(self.l_margin))

            avail = self.ensure_cursor_in_bounds()
            target_w = min(avail, float(width)) if width and width > 0 else avail
            min_glyph_box = 2.0 * float(getattr(self, "c_margin", 1.0)) + 4.0
            if target_w < min_glyph_box:
                self.set_x(float(self.l_margin))
                target_w = self.usable_width()

            try:
                self.multi_cell(
                    target_w,
                    line_height,
                    cleaned,
                    align=align,
                    new_x="LMARGIN",
                    new_y="NEXT",
                )
            except Exception:
                soft_wrapped = _soft_wrap_long_tokens(cleaned, max_token_len=48)
                self.set_x(float(self.l_margin))
                safe_w = self.usable_width()
                try:
                    self.multi_cell(
                        safe_w,
                        line_height,
                        soft_wrapped,
                        align=align,
                        new_x="LMARGIN",
                        new_y="NEXT",
                    )
                except Exception:
                    # Guarantee text still renders even if an unexpected glyph width edge case occurs
                    prev_family = self.font_family
                    prev_style = self.font_style
                    prev_size = self.font_size_pt
                    self.set_font("Helvetica", "", prev_size or 10)
                    self.set_x(float(self.l_margin))
                    self.multi_cell(
                        safe_w,
                        line_height,
                        _pdf_safe(soft_wrapped),
                        align=align,
                        new_x="LMARGIN",
                        new_y="NEXT",
                    )
                    if prev_family:
                        self.set_font(prev_family, prev_style, prev_size)

        def section_heading(self, heading: str) -> None:
            if self.get_y() + 14 > (self.h - self.b_margin):
                self.add_page()
            self.set_x(float(self.l_margin))
            self.set_font(self.font_family_name, "B", 12)
            self.set_text_color(230, 100, 55)
            self.render_wrapped_text(heading, line_height=7)
            self.set_draw_color(235, 235, 235)
            y = self.get_y()
            self.line(float(self.l_margin), y, float(self.w) - float(self.r_margin), y)
            self.ln(3)

        def detail_row(self, label: str, value: Any, label_width: float = 38.0) -> None:
            if self.get_y() + 10 > (self.h - self.b_margin):
                self.add_page()
            self.set_x(float(self.l_margin))
            avail = self.usable_width()
            lw = min(label_width, avail * 0.35)
            vw = max(20.0, avail - lw)
            self.set_font(self.font_family_name, "B", 10)
            self.set_text_color(80, 80, 90)
            self.cell(lw, 6, self.prepare_text(label), new_x="RIGHT", new_y="TOP")
            self.set_font(self.font_family_name, "", 10)
            self.set_text_color(35, 35, 40)
            self.render_wrapped_text(
                _as_clean_str(value) or "-",
                line_height=6,
                width=vw,
                reset_x=False,
            )

        def render_paragraphs(self, text: Any, line_height: float = 5.5) -> None:
            raw = _as_clean_str(text)
            if not raw:
                return
            self.set_font(self.font_family_name, "", 10)
            self.set_text_color(51, 51, 51)
            for paragraph in raw.split("\n"):
                stripped = paragraph.strip()
                if stripped:
                    self.render_wrapped_text(stripped, line_height=line_height)
                    self.ln(1.5)
                else:
                    self.ln(2)

        def render_snapshot_gallery(self, snapshot_images: Optional[list[dict]]) -> None:
            if not snapshot_images:
                return
            avail_w = self.usable_width()
            avail_page_h = float(self.h) - float(self.t_margin) - float(self.b_margin)
            max_img_w = min(172.0, max(20.0, avail_w - 4.0))
            max_img_h = min(92.0, max(30.0, avail_page_h - 24.0))

            for idx, snap in enumerate(snapshot_images, start=1):
                if not isinstance(snap, dict):
                    continue
                prepared = _prepare_pdf_image(snap.get("bytes") or b"")
                if not prepared:
                    continue
                img_buf, width_px, height_px = prepared
                aspect = height_px / width_px if width_px else 0.5625
                img_w = max_img_w
                img_h = img_w * aspect
                if img_h > max_img_h:
                    img_h = max_img_h
                    img_w = img_h / aspect

                label = _as_clean_str(snap.get("label")) or f"Shared Screen Snapshot #{idx}"
                captured_at = _as_clean_str(snap.get("captured_at"))
                offset = _format_offset(snap.get("offset_seconds"))
                snap_type = _as_clean_str(snap.get("type") or "screen")
                source = _as_clean_str(snap.get("source") or "auto")
                kind = "Whiteboard" if snap_type == "whiteboard" else "Screen"
                meta_parts = [
                    p for p in (
                        f"at {offset}" if offset else "",
                        captured_at,
                        f"{source} capture" if source else "",
                    ) if p
                ]
                caption = f"{kind} snapshot {idx}: {label}" + (f" ({', '.join(meta_parts)})" if meta_parts else "")

                est_caption_lines = max(1, (len(caption) // 70) + 1)
                needed_h = est_caption_lines * 5.5 + img_h + 7.0
                if self.get_y() + needed_h > (self.h - self.b_margin):
                    self.add_page()

                self.set_x(float(self.l_margin))
                self.set_font(self.font_family_name, "B", 9.5)
                self.set_text_color(70, 70, 80)
                self.render_wrapped_text(caption, line_height=5.5)

                x_pos = float(self.l_margin) + (avail_w - img_w) / 2.0
                y_pos = self.get_y() + 1.0
                self.set_draw_color(210, 210, 215)
                self.rect(x_pos, y_pos, img_w, img_h)
                self.image(img_buf, x=x_pos, y=y_pos, w=img_w, h=img_h)
                self.set_xy(float(self.l_margin), y_pos + img_h + 5.0)

        def header(self):
            self.set_fill_color(255, 127, 80)
            self.rect(0, 0, self.w, 26, "F")
            self.set_font(self.font_family_name, "B", 16)
            self.set_text_color(255, 255, 255)
            self.set_xy(float(self.l_margin), 7)
            self.cell(
                self.usable_width(),
                10,
                self.prepare_text(self.header_title),
                align="C",
                new_x="LMARGIN",
                new_y="NEXT",
            )
            self.set_xy(float(self.l_margin), 32)

        def footer(self):
            self.set_y(-15)
            self.set_x(float(self.l_margin))
            self.set_font(self.font_family_name, "I", 8)
            self.set_text_color(140, 140, 140)
            self.cell(
                self.usable_width(),
                10,
                self.prepare_text(f"{self.footer_prefix}  |  Page {self.page_no()}/{{nb}}"),
                align="C",
                new_x="LMARGIN",
                new_y="TOP",
            )

    return SkillSpherePDF


_TEMPLATE_LEADINS = (
    "in a typical session",
    "in this session",
    "during a typical session",
    "during this session",
    "in a typical",
    "typically, in a session",
    "typically in a session",
)


def _strip_template_leadin(text: str) -> str:
    """Remove generic template lead-ins from a description.

    Older AI-generated notes began with filler like "In a typical session, ...".
    This trims such lead-ins (and any trailing comma/colon) so the text starts
    directly on the skill content.
    """
    s = text.strip()
    lowered = s.lower()
    for lead in _TEMPLATE_LEADINS:
        if lowered.startswith(lead):
            rest = s[len(lead):].lstrip(" ,;:-–—\t")
            if not rest:
                return s
            return rest[0].upper() + rest[1:]
    return s


def _dedupe_lines(lines: Any) -> list[str]:
    """Normalize and drop duplicate/overlapping lines (case-insensitive)."""
    seen: set[str] = set()
    out: list[str] = []
    for line in _as_clean_str_list(lines):
        cleaned = re.sub(r"\s+", " ", line).strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
    return out


def _format_offset(seconds: Any) -> str:
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if total < 0:
        return ""
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    return f"{hours:02d}:{mins:02d}:{secs:02d}" if hours else f"{mins:02d}:{secs:02d}"


def _prepare_pdf_image(raw_bytes: bytes) -> Optional[tuple[io.BytesIO, int, int]]:
    """Decode raw image bytes with Pillow and convert to an RGB JPEG buffer for fpdf2."""
    if not raw_bytes:
        return None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            rgb.thumbnail((1600, 1600))
            width_px, height_px = rgb.size
            if width_px <= 0 or height_px <= 0:
                return None
            out = io.BytesIO()
            rgb.save(out, format="JPEG", quality=88)
            out.seek(0)
            return out, width_px, height_px
    except Exception as exc:
        logger.warning("Skipping invalid snapshot image for PDF: %s", exc)
        return None


def generate_notes_pdf(
    notes: dict,
    skill: str,
    snapshot_images: Optional[list[dict]] = None,
) -> bytes:
    from app.services.notes_pdf import render_notes_pdf

    return render_notes_pdf(notes, skill, snapshot_images=snapshot_images)

    if not isinstance(notes, dict):
        notes = {}

    SkillSpherePDF = create_skillsphere_pdf_class()
    pdf = SkillSpherePDF(
        header_title="SkillSphere Session Notes",
        footer_prefix="SkillSphere Live Classroom",
    )
    pdf.add_page()

    clean_skill = _as_clean_str(skill)
    title = _as_clean_str(notes.get("title")) or (f"{clean_skill} - Session Notes" if clean_skill else "Session Notes")

    pdf.set_x(float(pdf.l_margin))
    pdf.set_font(pdf.font_family_name, "B", 16)
    pdf.set_text_color(35, 35, 40)
    pdf.render_wrapped_text(title, line_height=8)

    if clean_skill:
        pdf.set_font(pdf.font_family_name, "I", 10)
        pdf.set_text_color(110, 110, 120)
        pdf.render_wrapped_text(f"Skill Focus: {clean_skill}", line_height=5.5)
    pdf.ln(3)

    # 1-5: Core session metadata
    pdf.section_heading("Session Overview")
    pdf.detail_row("Teacher:", notes.get("teacher") or "-")
    pdf.detail_row("Learner:", notes.get("student") or "-")
    pdf.detail_row("Date:", notes.get("date") or "-")

    session_time = _as_clean_str(notes.get("time"))
    duration = _as_clean_str(notes.get("duration"))
    actual_duration = _as_clean_str(notes.get("actual_duration"))
    duration_display = duration
    if actual_duration:
        duration_display = f"{duration} (Actual: {actual_duration})" if duration else actual_duration
    pdf.detail_row("Time:", session_time or "-")
    pdf.detail_row("Duration:", duration_display or "-")
    pdf.ln(3)

    # ── Topic summary (3-5 lines) ──
    agenda = _as_clean_str(notes.get("session_agenda"))
    topic_summary = _as_clean_str(
        notes.get("topic_summary") or notes.get("description") or notes.get("summary")
    )
    if agenda or topic_summary:
        pdf.section_heading("Topic Summary")
        if agenda and agenda.lower() not in topic_summary.lower():
            pdf.set_font(pdf.font_family_name, "B", 10)
            pdf.set_text_color(55, 55, 65)
            pdf.render_wrapped_text("Session Plan:", line_height=5.5)
            pdf.render_paragraphs(agenda, line_height=5.5)
        if topic_summary:
            pdf.render_paragraphs(_strip_template_leadin(topic_summary), line_height=5.5)
        elif not notes.get("discussion_content"):
            pdf.set_font(pdf.font_family_name, "I", 10)
            pdf.set_text_color(110, 110, 120)
            fallback_topic = clean_skill or "the scheduled topic"
            pdf.render_wrapped_text(f"Live session conducted on {fallback_topic}.", line_height=5.5)
            pdf.ln(2)

    # ── Key concepts explained ──
    key_concepts = _dedupe_lines(notes.get("key_concepts")) or _dedupe_lines(notes.get("important_points"))
    if key_concepts:
        pdf.section_heading("Key Concepts Explained")
        pdf.set_font(pdf.font_family_name, "", 10)
        pdf.set_text_color(45, 45, 50)
        for point in key_concepts:
            pdf.render_wrapped_text(f"- {point}", line_height=5.5)
            pdf.ln(0.5)
        pdf.ln(2)

    # ── Screen-sharing content & embedded snapshot images ──
    ss_info = notes.get("screen_sharing") if isinstance(notes.get("screen_sharing"), dict) else {}
    ss_summary = _as_clean_str(ss_info.get("summary"))
    screen_bullets = _dedupe_lines(notes.get("screen_share_content"))
    if ss_summary or screen_bullets or snapshot_images:
        pdf.section_heading("Screen-Sharing Content & Captured Snapshots")
        if ss_summary:
            pdf.render_paragraphs(ss_summary, line_height=5.5)
        if screen_bullets:
            pdf.set_font(pdf.font_family_name, "", 10)
            pdf.set_text_color(45, 45, 50)
            for bullet in screen_bullets:
                pdf.render_wrapped_text(f"- {bullet}", line_height=5.5)
                pdf.ln(0.5)
        if snapshot_images:
            pdf.render_snapshot_gallery(snapshot_images)

    # ── Whiteboard content ──
    whiteboard_content = _as_clean_str(notes.get("whiteboard_content"))
    if whiteboard_content:
        pdf.section_heading("Whiteboard Content")
        pdf.render_paragraphs(whiteboard_content, line_height=5.5)

    # ── Questions asked by the learner ──
    questions = _dedupe_lines(notes.get("questions_asked"))
    if questions:
        pdf.section_heading("Questions Asked by the Learner")
        pdf.set_font(pdf.font_family_name, "", 10)
        pdf.set_text_color(45, 45, 50)
        for q in questions:
            pdf.render_wrapped_text(f"- {q}", line_height=5.5)
            pdf.ln(0.5)
        pdf.ln(2)

    # ── Practice task / next steps (only when mentioned) ──
    practice = _dedupe_lines(notes.get("practice_task"))
    if practice:
        pdf.section_heading("Practice Task / Next Steps")
        pdf.set_font(pdf.font_family_name, "", 10)
        pdf.set_text_color(45, 45, 50)
        for task in practice:
            pdf.render_wrapped_text(f"- {task}", line_height=5.5)
            pdf.ln(0.5)
        pdf.ln(2)

    # ── Short revision points ──
    revision = _dedupe_lines(notes.get("revision_points"))[:5]
    if revision:
        pdf.section_heading("Short Revision Points")
        pdf.set_font(pdf.font_family_name, "", 10)
        pdf.set_text_color(45, 45, 50)
        for point in revision:
            pdf.render_wrapped_text(f"- {point}", line_height=5.5)
            pdf.ln(0.5)
        pdf.ln(2)

    # ── Classroom chat ──
    discussion = _dedupe_lines(notes.get("discussion_content"))
    if discussion:
        pdf.section_heading("Classroom Chat")
        pdf.set_font(pdf.font_family_name, "", 9.5)
        pdf.set_text_color(51, 51, 51)
        for line in discussion[:40]:
            pdf.render_wrapped_text(f"- {line}", line_height=5)
        pdf.ln(2)

    # ── Recording information & real status line ──
    rec_info = notes.get("recording_info") if isinstance(notes.get("recording_info"), dict) else {}
    transcript_available = bool(notes.get("transcript_available"))
    pdf.section_heading("Recording Information")
    if rec_info.get("available"):
        status = "Recording present"
        if rec_info.get("duration_display"):
            status += f" ({rec_info['duration_display']})"
        pdf.detail_row("Status:", status)
        access_text = (
            "Shared with teacher and learner"
            if rec_info.get("shared_with_student", True)
            else "Restricted to teacher"
        )
        pdf.detail_row("Access:", access_text)
        if rec_info.get("permitted", True):
            if rec_info.get("file_id"):
                pdf.detail_row("Reference ID:", str(rec_info["file_id"]))
            if rec_info.get("viewer_route"):
                pdf.detail_row("Classroom View:", f"SkillSphere Portal {rec_info['viewer_route']}")
            if rec_info.get("reference"):
                pdf.detail_row("Secure API:", rec_info["reference"])
        else:
            pdf.detail_row("Note:", "Playback permission has not been granted to the learner.")
    else:
        pdf.detail_row("Status:", "No recording was saved for this session.")
    pdf.detail_row(
        "Transcript:",
        "Available - generated from the session audio."
        if transcript_available
        else "Not available - no audio was captured for this session.",
    )

    return bytes(pdf.output())
