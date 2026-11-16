from __future__ import annotations

import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"

BRAND_RGB = (255, 127, 80)
INK_RGB = (38, 38, 43)
MUTED_RGB = (105, 105, 115)
RULE_RGB = (229, 229, 234)
CODE_BG_RGB = (246, 246, 248)
WARN_RGB = (170, 92, 15)
MAX_KEY_CONCEPTS = 30
MAX_TOPICS = 24
MAX_TOPIC_NOTES = 24
MAX_TOPIC_CODE = 12
MAX_FORMULAS = 28
MAX_HINTS = 24
MAX_MISTAKES = 24
MAX_REVISION = 36
MAX_NEXT_STEPS = 24
MAX_WARNINGS = 12
MAX_SNAPSHOTS = 16
MAX_TOKEN = 58
MAX_CODE_COLUMNS = 92

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_EMOJI_RE = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")
_SPACE_RE = re.compile(r"[ \t]+")


def _clean(value: Any) -> str:
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_RE.sub("", text)
    text = _EMOJI_RE.sub("", text)
    text = text.replace("\u00a0", " ").replace("\t", "    ")
    text = "".join(
        ch for ch in text
        if ch == "\n" or (ord(ch) >= 32 and not 0xD800 <= ord(ch) <= 0xDFFF)
    )
    return text.strip()


def _clean_list(value: Any, limit: int) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = _clean(item)
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def _as_dict_list(value: Any, limit: int) -> list[dict]:
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[dict] = []
    for item in value[:limit]:
        if isinstance(item, dict):
            out.append(item)
        elif isinstance(item, str) and item.strip():
            out.append({"title": _clean(item), "notes": [], "code": []})
    return out


def _soft_wrap_line(line: str, width: int = MAX_TOKEN) -> str:
    words = line.split(" ")
    if not any(len(word) > width for word in words):
        return line
    out: list[str] = []
    for word in words:
        if len(word) <= width:
            out.append(word)
        else:
            out.extend(word[i:i + width] for i in range(0, len(word), width))
    return " ".join(out)


def _soft_wrap_text(text: str) -> str:
    return "\n".join(_soft_wrap_line(line) for line in text.split("\n"))


def _soft_wrap_code(line: str) -> list[str]:
    if not line:
        return [""]
    return [line[i:i + MAX_CODE_COLUMNS] for i in range(0, len(line), MAX_CODE_COLUMNS)]


def _ascii_fallback(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return normalized.encode("ascii", "replace").decode("ascii")


def _format_timestamp(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        secs = int(value)
        m = secs // 60
        s = secs % 60
        return f"{m:02d}:{s:02d}"
    text = _clean(value)
    if not text:
        return ""
    if text.isdigit():
        secs = int(text)
        m = secs // 60
        s = secs % 60
        return f"{m:02d}:{s:02d}"
    if re.match(r"^\d{1,2}:\d{2}$", text):
        parts = text.split(":")
        return f"{int(parts[0]):02d}:{parts[1]}"
    if re.match(r"^\d{1,2}:\d{2}:\d{2}$", text):
        parts = text.split(":")
        if int(parts[0]) == 0:
            return f"{int(parts[1]):02d}:{parts[2]}"
        return text
    return text[:32]


def _coerce_notes(notes: Any) -> dict:
    if not isinstance(notes, dict):
        notes = {}
    summary = _clean(notes.get("summary") or notes.get("topic_summary") or notes.get("description"))
    key_concepts = _clean_list(
        notes.get("key_concepts") or notes.get("important_points") or notes.get("key_takeaways"),
        MAX_KEY_CONCEPTS,
    )
    topics = _as_dict_list(notes.get("topics"), MAX_TOPICS)
    formulas = _clean_list(notes.get("formulas_or_code"), MAX_FORMULAS)
    hints = _as_dict_list(notes.get("hints"), MAX_HINTS)
    mistakes = _clean_list(notes.get("common_mistakes"), MAX_MISTAKES)
    revision = _as_dict_list(notes.get("revision_questions"), MAX_REVISION)
    next_steps = _clean_list(notes.get("next_steps") or notes.get("practice_task"), MAX_NEXT_STEPS)
    return {
        "summary": summary,
        "key_concepts": key_concepts,
        "topics": topics,
        "formulas_or_code": formulas,
        "hints": hints,
        "common_mistakes": mistakes,
        "revision_questions": revision,
        "next_steps": next_steps,
    }


def _register_font(pdf: Any, family: str, style: str, filename: str) -> bool:
    path = FONT_DIR / filename
    if not path.is_file():
        return False
    try:
        pdf.add_font(family, style, str(path))
        return True
    except Exception as exc:
        logger.warning("Could not register PDF font %s: %s", path.name, exc)
        return False


def _register_font_set(pdf: Any, family: str, regular: str, bold: Optional[str] = None) -> bool:
    if not _register_font(pdf, family, "", regular):
        return False
    if bold:
        _register_font(pdf, family, "B", bold)
    return True


def _configure_fonts(pdf: Any) -> None:
    has_dejavu = _register_font_set(pdf, "DejaVuSans", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf")
    has_noto = _register_font_set(pdf, "NotoSans", "NotoSans-Regular.ttf", "NotoSans-Bold.ttf")
    has_tamil = _register_font_set(
        pdf, "NotoSansTamil", "NotoSansTamil-Regular.ttf", "NotoSansTamil-Bold.ttf"
    )
    has_mono = _register_font_set(
        pdf, "DejaVuSansMono", "DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf"
    )

    fallbacks: list[str] = []
    if has_noto:
        pdf.body_family = "NotoSans"
        if has_tamil:
            fallbacks.append("NotoSansTamil")
        if has_dejavu:
            fallbacks.append("DejaVuSans")
    elif has_dejavu:
        pdf.body_family = "DejaVuSans"
        if has_tamil:
            fallbacks.append("NotoSansTamil")
    elif has_tamil:
        pdf.body_family = "NotoSansTamil"
    else:
        pdf.body_family = "Helvetica"
        pdf.brand_fonts = False

    pdf.mono_family = "DejaVuSansMono" if has_mono else pdf.body_family
    pdf.fallback_families = fallbacks

    if fallbacks:
        try:
            pdf.set_fallback_fonts(fallbacks, exact_match=False)
        except Exception as exc:
            logger.warning("PDF font fallback unavailable: %s", exc)
            pdf.fallback_families = []

    try:
        import uharfbuzz  # noqa: F401

        pdf.set_text_shaping(True)
        pdf.shaping_enabled = True
    except Exception as exc:
        logger.info("PDF text shaping unavailable: %s", exc)
        pdf.shaping_enabled = False


def create_notes_pdf_class():
    from fpdf import FPDF

    class SkillSphereNotesPDF(FPDF):
        def __init__(
            self,
            document_title: str = "SkillSphere Session Notes",
            footer_prefix: str = "SkillSphere Live Classroom",
            teacher: str = "",
            session_date: str = "",
        ):
            super().__init__(orientation="P", unit="mm", format="A4")
            self.document_title = _clean(document_title) or "SkillSphere Session Notes"
            self.footer_prefix = _clean(footer_prefix) or "SkillSphere Live Classroom"
            self.teacher = _clean(teacher)
            self.session_date = _clean(session_date)
            self.body_family = "Helvetica"
            self.mono_family = "Courier"
            self.fallback_families: list[str] = []
            self.brand_fonts = False
            self.shaping_enabled = False
            self.set_margins(15, 30, 15)
            self.set_auto_page_break(auto=True, margin=18)
            _configure_fonts(self)
            self.alias_nb_pages()

        def usable_width(self) -> float:
            return max(10.0, float(self.w) - float(self.l_margin) - float(self.r_margin))

        def ensure_space(self, height: float) -> None:
            if self.get_y() + height > (self.h - self.b_margin):
                self.add_page()

        def _font(self, family: str, style: str, size: float) -> None:
            try:
                self.set_font(family, style, size)
            except Exception:
                self.set_font("Helvetica", style if style in ("", "B", "I") else "", size)

        def render_text(
            self,
            value: Any,
            size: float = 10,
            style: str = "",
            color: tuple[int, int, int] = INK_RGB,
            line_height: float = 5.4,
            indent: float = 0,
            family: Optional[str] = None,
            fill: bool = False,
        ) -> None:
            text = _clean(value)
            if not text:
                return
            text = _soft_wrap_text(text)
            self.set_text_color(*color)
            self._font(family or self.body_family, style, size)
            x = float(self.l_margin) + max(0.0, float(indent))
            width = max(12.0, float(self.w) - float(self.r_margin) - x)
            if fill:
                self.set_fill_color(*CODE_BG_RGB)
            try:
                self.set_x(x)
                self.multi_cell(
                    width,
                    line_height,
                    text,
                    align="L",
                    new_x="LMARGIN",
                    new_y="NEXT",
                    fill=fill,
                )
            except Exception:
                self._font("Helvetica", style if style in ("", "B", "I") else "", size)
                self.set_x(float(self.l_margin))
                self.multi_cell(
                    self.usable_width(),
                    line_height,
                    _ascii_fallback(text),
                    align="L",
                    new_x="LMARGIN",
                    new_y="NEXT",
                    fill=fill,
                )

        def section_heading(self, heading: str) -> None:
            self.ensure_space(13)
            self.ln(1.5)
            self._font(self.body_family, "B", 12.5)
            self.set_text_color(*BRAND_RGB)
            self.render_text(heading, size=12.5, style="B", color=BRAND_RGB, line_height=6.5)
            self.set_draw_color(*RULE_RGB)
            y = self.get_y()
            self.line(float(self.l_margin), y, float(self.w) - float(self.r_margin), y)
            self.ln(2.5)

        def subheading(self, heading: str) -> None:
            self.ensure_space(9)
            self.render_text(heading, size=10.5, style="B", color=(60, 60, 68), line_height=5.4)
            self.ln(0.8)

        def bullet(self, value: Any, indent: float = 4.0, size: float = 9.8) -> None:
            self.render_text(f"- {value}", size=size, line_height=5.2, indent=indent)

        def code_line(self, value: Any) -> None:
            text = _clean(value)
            if not text:
                return
            for chunk in _soft_wrap_code(text):
                self.render_text(
                    chunk,
                    size=8.2,
                    line_height=4.4,
                    indent=3,
                    family=self.mono_family,
                    fill=True,
                )

        def detail_row(self, label: str, value: Any, label_width: float = 36.0) -> None:
            text = _clean(value) or "-"
            self.ensure_space(7)
            x = float(self.l_margin)
            avail = self.usable_width()
            lw = min(label_width, avail * 0.36)
            self.set_x(x)
            self._font(self.body_family, "B", 9.2)
            self.set_text_color(*MUTED_RGB)
            self.cell(lw, 5.3, _soft_wrap_line(_clean(label)), new_x="RIGHT", new_y="TOP")
            self.render_text(text, size=9.4, line_height=5.3, indent=lw)

        def render_snapshot(self, snap: dict, index: int) -> None:
            if not isinstance(snap, dict):
                return
            from app.services.session_notes import _prepare_pdf_image

            prepared = _prepare_pdf_image(snap.get("bytes") or b"")
            if not prepared:
                return
            img_buf, width_px, height_px = prepared
            avail = self.usable_width()
            max_w = min(172.0, max(20.0, avail - 4.0))
            max_h = 92.0
            aspect = height_px / width_px if width_px else 0.5625
            img_w = max_w
            img_h = img_w * aspect
            if img_h > max_h:
                img_h = max_h
                img_w = img_h / aspect
            label = _clean(snap.get("label")) or f"Snapshot #{index}"
            self.ensure_space(img_h + 16)
            self.render_text(f"Snapshot {index}: {label}", size=9.2, style="B", color=(65, 65, 75), line_height=5.0)
            x = float(self.l_margin) + (avail - img_w) / 2.0
            y = self.get_y() + 0.8
            self.set_draw_color(210, 210, 215)
            self.rect(x, y, img_w, img_h)
            self.image(img_buf, x=x, y=y, w=img_w, h=img_h)
            self.set_xy(float(self.l_margin), y + img_h + 4.0)

        def header(self) -> None:
            self.set_fill_color(*BRAND_RGB)
            self.rect(0, 0, self.w, 24, "F")
            self._font(self.body_family, "B", 14)
            self.set_text_color(255, 255, 255)
            self.set_xy(float(self.l_margin), 7)
            self.cell(
                self.usable_width(),
                8,
                _soft_wrap_line(_clean(f"SkillSphere  |  {self.document_title}")),
                align="C",
                new_x="LMARGIN",
                new_y="NEXT",
            )
            self.set_xy(float(self.l_margin), 30)

        def footer(self) -> None:
            self.set_y(-14)
            self._font(self.body_family, "", 8)
            self.set_text_color(*MUTED_RGB)
            self.set_x(float(self.l_margin))
            self.cell(
                self.usable_width(),
                8,
                _clean(f"{self.footer_prefix}  |  Page {self.page_no()} of {{nb}}"),
                align="C",
                new_x="LMARGIN",
                new_y="TOP",
            )

    return SkillSphereNotesPDF


def _render_source_labels(sources: Any) -> list[str]:
    sources = sources if isinstance(sources, dict) else {}
    labels = []
    if sources.get("audio"):
        labels.append("Class audio transcript")
    if sources.get("screen"):
        labels.append("Shared screen OCR")
    if sources.get("whiteboard"):
        labels.append("Whiteboard OCR")
    if sources.get("chat"):
        labels.append("Classroom chat")
    return labels


def render_notes_pdf(
    notes: dict,
    skill: str,
    snapshot_images: Optional[list[dict]] = None,
) -> bytes:
    notes = notes if isinstance(notes, dict) else {}
    data = _coerce_notes(notes)
    clean_skill = _clean(skill)
    title = _clean(notes.get("title")) or (
        f"{clean_skill} - Session Notes" if clean_skill else "Session Notes"
    )

    teacher = _clean(notes.get("teacher"))
    session_date = _clean(notes.get("date"))
    PDFClass = create_notes_pdf_class()
    pdf = PDFClass(
        document_title=title,
        teacher=teacher,
        session_date=session_date,
    )
    pdf.add_page()

    pdf._font(pdf.body_family, "B", 16)
    pdf.render_text(title, size=16, style="B", color=INK_RGB, line_height=7.6)
    if clean_skill:
        pdf.render_text(f"Skill Focus: {clean_skill}", size=9.6, style="I", color=MUTED_RGB, line_height=5.2)
    pdf.ln(1.5)

    pdf.detail_row("Teacher:", notes.get("teacher"))
    pdf.detail_row("Learner:", notes.get("student"))
    pdf.detail_row("Date:", notes.get("date"))
    duration = _clean(notes.get("duration"))
    actual = _clean(notes.get("actual_duration"))
    if actual:
        duration = f"{duration} (Actual: {actual})" if duration else actual
    pdf.detail_row("Time:", notes.get("time"))
    pdf.detail_row("Duration:", duration)

    agenda = _clean(notes.get("session_agenda"))
    if agenda:
        pdf.section_heading("Session Plan")
        pdf.render_text(agenda, size=9.6, color=(55, 55, 63))

    if data["summary"]:
        pdf.section_heading("Summary")
        pdf.render_text(data["summary"], size=10, line_height=5.5)

    if data["key_concepts"]:
        pdf.section_heading("Key Concepts")
        for item in data["key_concepts"]:
            pdf.bullet(item)

    if data["topics"]:
        pdf.section_heading("Topic-wise Notes")
        for topic in data["topics"]:
            topic_title = _clean(topic.get("title")) or "Topic"
            timestamp = _format_timestamp(topic.get("timestamp"))
            label = f"{topic_title}  ({timestamp})" if timestamp else topic_title
            pdf.subheading(label)
            for note in _clean_list(topic.get("notes"), MAX_TOPIC_NOTES):
                pdf.bullet(note, indent=5)
            for code in _clean_list(topic.get("code"), MAX_TOPIC_CODE):
                pdf.code_line(code)

    if data["formulas_or_code"]:
        pdf.section_heading("Code & Formulas")
        for item in data["formulas_or_code"]:
            if "\n" in item or re.search(r"[{};=<>]", item):
                pdf.code_line(item)
            else:
                pdf.bullet(item, indent=3)

    if data["hints"]:
        pdf.section_heading("Hints")
        for item in data["hints"]:
            question = _clean(item.get("question") or item.get("title"))
            hint = _clean(item.get("hint"))
            difficulty = _clean(item.get("difficulty")).lower() or "medium"
            if difficulty not in ("easy", "medium", "hard"):
                difficulty = "medium"
            if not question:
                continue
            pdf.render_text(question, size=9.9, style="B", color=(52, 52, 60), line_height=5.3)
            pdf.render_text(f"Difficulty: {difficulty.upper()}", size=8.2, style="B", color=MUTED_RGB, line_height=4.6, indent=3)
            if hint:
                pdf.render_text(f"Hint: {hint}", size=9.4, color=(70, 70, 80), line_height=5.1, indent=3)
            pdf.ln(1)

    if data["common_mistakes"]:
        pdf.section_heading("Common Mistakes")
        for item in data["common_mistakes"]:
            pdf.bullet(item)

    if data["revision_questions"]:
        pdf.section_heading("Revision Questions")
        for index, item in enumerate(data["revision_questions"], start=1):
            question = _clean(item.get("question") or item.get("title"))
            hint = _clean(item.get("hint"))
            if not question:
                continue
            pdf.render_text(f"{index}. {question}", size=9.8, style="B", color=(52, 52, 60), line_height=5.3)
            if hint:
                pdf.render_text(f"Hint: {hint}", size=9.2, color=(78, 78, 88), line_height=5.0, indent=4)
            pdf.ln(0.8)

    if data["next_steps"]:
        pdf.section_heading("Next Steps")
        for item in data["next_steps"]:
            pdf.bullet(item)

    source_labels = _render_source_labels(notes.get("sources"))
    warnings = _clean_list(notes.get("warnings"), MAX_WARNINGS)
    if source_labels or warnings:
        pdf.section_heading("Sources Used")
        if source_labels:
            for label in source_labels:
                pdf.bullet(label, indent=3, size=9.4)
        else:
            pdf.render_text("No source material was recorded for this session.", size=9.4, color=MUTED_RGB)
        if warnings:
            pdf.subheading("Warnings")
            for warning in warnings:
                pdf.render_text(f"- {warning}", size=9.1, color=WARN_RGB, line_height=5.0, indent=3)

    screen_info = notes.get("screen_sharing") if isinstance(notes.get("screen_sharing"), dict) else {}
    screen_summary = _clean(screen_info.get("summary"))
    screen_bullets = _clean_list(notes.get("screen_share_content"), 24)
    if screen_summary or screen_bullets or snapshot_images:
        pdf.section_heading("Screen-Sharing Content & Captured Snapshots")
        if screen_summary:
            pdf.render_text(screen_summary, size=9.7, line_height=5.2)
        for item in screen_bullets:
            pdf.bullet(item, indent=3, size=9.5)
        for index, snap in enumerate((snapshot_images or [])[:MAX_SNAPSHOTS], start=1):
            pdf.render_snapshot(snap, index)

    whiteboard = _clean(notes.get("whiteboard_content"))
    if whiteboard:
        pdf.section_heading("Whiteboard Content")
        pdf.render_text(whiteboard, size=9.7, line_height=5.2)

    questions = _clean_list(notes.get("questions_asked"), 30)
    if questions:
        pdf.section_heading("Questions Asked by the Learner")
        for item in questions:
            pdf.bullet(item, indent=3, size=9.5)

    discussion = _clean_list(notes.get("discussion_content"), 40)
    if discussion:
        pdf.section_heading("Classroom Chat")
        for item in discussion:
            pdf.bullet(item, indent=3, size=8.8)

    pdf.section_heading("Recording Information")
    rec_info = notes.get("recording_info") if isinstance(notes.get("recording_info"), dict) else {}
    if rec_info.get("available"):
        status = "Recording present"
        if rec_info.get("duration_display"):
            status += f" ({_clean(rec_info['duration_display'])})"
        pdf.detail_row("Status:", status)
        access = (
            "Shared with teacher and learner"
            if rec_info.get("shared_with_student", True)
            else "Restricted to teacher"
        )
        pdf.detail_row("Access:", access)
        if rec_info.get("permitted", True):
            if rec_info.get("file_id"):
                pdf.detail_row("Reference ID:", rec_info["file_id"])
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
        if notes.get("transcript_available")
        else "Not available - no audio was captured for this session.",
    )

    return bytes(pdf.output())


def notes_pdf_filename(skill: str, session_date: Any = None) -> str:
    raw_skill = _clean(skill) or "Session"
    safe_skill = re.sub(r"[^A-Za-z0-9\u0B80-\u0BFF]+", "-", raw_skill).strip("-")
    safe_skill = re.sub(r"-{2,}", "-", safe_skill)[:60].strip("-") or "Session"
    if hasattr(session_date, "strftime"):
        date_text = session_date.strftime("%Y-%m-%d")
    else:
        date_text = _clean(session_date)[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_text):
            from datetime import datetime, timezone

            date_text = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return f"SkillSphere-Notes-{safe_skill}-{date_text}.pdf"
