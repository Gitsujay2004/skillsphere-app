from __future__ import annotations

import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)
logging.getLogger("fontTools").setLevel(logging.WARNING)
logging.getLogger("fontTools.subset").setLevel(logging.WARNING)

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
MAX_SNAPSHOTS = 6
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


def _text_entry_pairs(value: Any) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if not isinstance(value, (list, tuple)):
        return pairs
    for item in value:
        if isinstance(item, dict):
            heading = _clean(item.get("title") or item.get("heading") or item.get("term"))
            details = _clean(item.get("details") or item.get("explanation") or item.get("text") or item.get("definition"))
            if heading and details:
                pairs.append((heading, details))
            elif heading or details:
                pairs.append(("", heading or details))
        else:
            text = _clean(item)
            if text:
                pairs.append(("", text))
    return pairs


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
    plan_vs_covered = _as_dict_list(notes.get("plan_vs_covered"), 50)
    topics = _as_dict_list(notes.get("topics"), MAX_TOPICS)
    definitions = _clean_list(
        notes.get("definitions") or notes.get("key_definitions"), MAX_KEY_CONCEPTS
    )
    key_points = _clean_list(
        notes.get("key_points") or notes.get("revision_points"), MAX_KEY_CONCEPTS
    )
    formulas = _clean_list(notes.get("formulas_or_code"), MAX_FORMULAS)
    hints = _as_dict_list(notes.get("hints"), MAX_HINTS)
    mistakes = _clean_list(notes.get("common_mistakes"), MAX_MISTAKES)
    revision = _as_dict_list(notes.get("revision_questions"), MAX_REVISION)
    next_steps = _clean_list(notes.get("next_steps") or notes.get("practice_task"), MAX_NEXT_STEPS)
    return {
        "summary": summary,
        "key_concepts": key_concepts,
        "definitions": definitions,
        "key_points": key_points,
        "plan_vs_covered": plan_vs_covered,
        "topics": topics,
        "formulas_or_code": formulas,
        "hints": hints,
        "common_mistakes": mistakes,
        "revision_questions": revision,
        "next_steps": next_steps,
    }


def _available_educational_sections(notes: dict, data: dict) -> list[str]:
    sections: list[str] = []
    if _clean_list(notes.get("learning_objectives"), 8) or data["key_concepts"]:
        sections.append("1. Learning Objectives")
    if _clean(notes.get("introduction") or data["summary"]):
        sections.append("2. Introduction")
    if _clean_list(notes.get("basic_concepts"), 8) or data["definitions"]:
        sections.append("3. Basic Concepts")
    if (
        _as_dict_list(notes.get("topic_explanations"), 20)
        or data["topics"]
        or _as_dict_list(notes.get("slide_notes") or notes.get("slides"), 60)
    ):
        sections.append("4. Topic-wise Detailed Explanation")
    if _as_dict_list(notes.get("code_examples"), 20) or data["formulas_or_code"]:
        sections.append("5. Syntax and Code Examples")
    if _clean_list(notes.get("practical_examples"), 20):
        sections.append("6. Practical Examples")
    if data["common_mistakes"]:
        sections.append("7. Common Mistakes")
    if _clean_list(notes.get("important_points"), 20) or data["key_points"]:
        sections.append("8. Important Points")
    if _clean_list(notes.get("quick_revision"), 20) or data["key_points"]:
        sections.append("9. Quick Revision")
    if _as_dict_list(notes.get("practice_questions"), 30) or data["revision_questions"] or data["hints"]:
        sections.append("10. Practice Questions")
    if _clean(notes.get("conclusion")):
        sections.append("11. Conclusion")
    return sections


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
            font_scale: float = 1.0,
        ):
            super().__init__(orientation="P", unit="mm", format="A4")
            self.document_title = _clean(document_title) or "SkillSphere Session Notes"
            self.footer_prefix = _clean(footer_prefix) or "SkillSphere Live Classroom"
            self.teacher = _clean(teacher)
            self.session_date = _clean(session_date)
            self.font_scale = max(0.5, float(font_scale or 1.0))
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
            line_height: Optional[float] = None,
            indent: float = 0,
            family: Optional[str] = None,
            fill: bool = False,
        ) -> None:
            text = _clean(value)
            if not text:
                return
            text = _soft_wrap_text(text)
            eff_size = round(size * self.font_scale, 1)
            eff_lh = round((line_height if line_height is not None else (size * 0.54)) * self.font_scale, 1)
            self.set_text_color(*color)
            self._font(family or self.body_family, style, eff_size)
            x = float(self.l_margin) + max(0.0, float(indent))
            width = max(12.0, float(self.w) - float(self.r_margin) - x)
            if fill:
                self.set_fill_color(*CODE_BG_RGB)
            try:
                self.set_x(x)
                self.multi_cell(
                    width,
                    eff_lh,
                    text,
                    align="L",
                    new_x="LMARGIN",
                    new_y="NEXT",
                    fill=fill,
                )
            except Exception:
                self._font("Helvetica", style if style in ("", "B", "I") else "", eff_size)
                self.set_x(float(self.l_margin))
                self.multi_cell(
                    self.usable_width(),
                    eff_lh,
                    _ascii_fallback(text),
                    align="L",
                    new_x="LMARGIN",
                    new_y="NEXT",
                    fill=fill,
                )

        def section_heading(self, heading: str) -> None:
            self.ensure_space(11 * self.font_scale)
            self.ln(1.5 * self.font_scale)
            sz = round(12.5 * self.font_scale, 1)
            lh = round(6.5 * self.font_scale, 1)
            self._font(self.body_family, "B", sz)
            self.set_text_color(*BRAND_RGB)
            self.render_text(heading, size=12.5, style="B", color=BRAND_RGB, line_height=6.5)
            self.set_draw_color(*RULE_RGB)
            y = self.get_y()
            self.line(float(self.l_margin), y, float(self.w) - float(self.r_margin), y)
            self.ln(2.2 * self.font_scale)

        def subheading(self, heading: str) -> None:
            self.ensure_space(8 * self.font_scale)
            sz = round(10.5 * self.font_scale, 1)
            lh = round(5.4 * self.font_scale, 1)
            self.render_text(heading, size=10.5, style="B", color=(60, 60, 68), line_height=5.4)
            self.ln(0.6 * self.font_scale)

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
            self.ensure_space(6 * self.font_scale)
            x = float(self.l_margin)
            avail = self.usable_width()
            lw = min(label_width, avail * 0.36)
            self.set_x(x)
            sz = round(9.2 * self.font_scale, 1)
            lh = round(5.3 * self.font_scale, 1)
            self._font(self.body_family, "B", sz)
            self.set_text_color(*MUTED_RGB)
            self.cell(lw, lh, _soft_wrap_line(_clean(label)), new_x="RIGHT", new_y="TOP")
            self.render_text(text, size=9.4, line_height=5.3, indent=lw)

        def render_callout(self, text: str) -> None:
            self.ensure_space(14)
            self.ln(1.5)
            avail = self.usable_width()
            x = float(self.l_margin)
            y = self.get_y()
            self.set_fill_color(255, 248, 240)
            self.set_draw_color(255, 179, 102)
            self.rect(x, y, avail, 9.5, "DF")
            self.set_xy(x + 4, y + 2.2)
            sz = round(9.5 * self.font_scale, 1)
            self._font(self.body_family, "B", sz)
            self.set_text_color(180, 80, 20)
            self.cell(avail - 8, 5, _clean(text), align="L")
            self.set_xy(x, y + 12.0)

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
    if sources.get("screen"):
        labels.append("Shared screen (slides/code)")
    if sources.get("whiteboard"):
        labels.append("Whiteboard notes & sketches")
    if sources.get("chat"):
        labels.append("Classroom chat")
    if sources.get("audio"):
        labels.append("Class audio transcript")
    else:
        from app.core.config import settings

        if not getattr(settings, "notes_use_audio", False):
            labels.append("Audio not used for notes")
    return labels


def _group_slides(slides: list[dict]) -> list[dict]:
    """Merge consecutive slides with the same title into a single slide entry."""
    grouped: list[dict] = []
    for s in slides:
        title = _clean(s.get("title")) or "Slide"
        raw_notes = s.get("notes") or s.get("bullets") or []
        notes_list = [raw_notes] if isinstance(raw_notes, str) else list(raw_notes)
        raw_code = s.get("code") or []
        code_list = [raw_code] if isinstance(raw_code, str) else list(raw_code)

        if grouped and _clean(grouped[-1].get("title")) == title:
            existing = grouped[-1]
            ext_notes = existing.get("notes", [])
            ext_code = existing.get("code", [])
            for n in notes_list:
                cleaned_n = _clean(n)
                if cleaned_n and cleaned_n not in ext_notes:
                    ext_notes.append(cleaned_n)
            for c in code_list:
                cleaned_c = _clean(c)
                if cleaned_c and cleaned_c not in ext_code:
                    ext_code.append(cleaned_c)
        else:
            cleaned_notes = [_clean(n) for n in notes_list if _clean(n)]
            cleaned_code = [_clean(c) for c in code_list if _clean(c)]
            grouped.append({
                "title": title,
                "timestamp": s.get("timestamp"),
                "notes": cleaned_notes,
                "code": cleaned_code,
            })
    return grouped


def _truncate_code(code_lines: list[str], max_lines: int = 3) -> list[str]:
    """Truncate code lines at max_lines and append safe continuation notice."""
    cleaned = [_clean(c) for c in code_lines if _clean(c)]
    if len(cleaned) <= max_lines:
        return cleaned
    return cleaned[:max_lines] + ["# ... (see recording/slides)"]


def _build_study_plan_points(data: dict, clean_skill: str) -> list[str]:
    """Generate high-utility study plan points derived strictly from session topics and concepts."""
    points: list[str] = []
    if data.get("key_concepts"):
        top_concepts = ", ".join(data["key_concepts"][:3])
        points.append(f"Review core concepts thoroughly: {top_concepts}.")

    uncovered: list[str] = []
    for item in (data.get("plan_vs_covered") or []):
        topic = _clean(item.get("topic") or item.get("title"))
        status = _clean(item.get("status")).lower()
        if topic and status not in ("covered", "yes", "completed"):
            uncovered.append(topic)
    if uncovered:
        pending_str = ", ".join(uncovered[:3])
        points.append(f"Follow up on topics not fully covered during class: {pending_str}.")

    if data.get("hints"):
        points.append("Attempt the guided practice problems; use hints progressively only when stuck.")

    if data.get("revision_questions"):
        points.append(f"Self-test with the {len(data['revision_questions'])} revision questions before reviewing the provided solutions.")

    if data.get("common_mistakes"):
        points.append("Review the identified common pitfalls to avoid them in practice exercises.")

    if data.get("next_steps"):
        points.append(f"Action item: {data['next_steps'][0]}")

    if not points:
        points.append(f"Review key takeaways from {clean_skill or 'this session'} and prepare questions for the next class.")
    points.append(f"Schedule a 15-minute spaced review session within 48 hours to consolidate retention of {clean_skill or 'these concepts'}.")
    return points


def _render_pdf_pass(
    notes: dict,
    skill: str,
    snapshot_images: Optional[list[dict]],
    *,
    level: int = 0,
    min_3_mode: bool = False,
    slide_rows_limit: Optional[int] = None,
    common_mistakes_limit: Optional[int] = None,
    code_mode: str = "full",  # "full" | "truncated" | "none"
    hints_limit: Optional[int] = None,
    questions_limit: Optional[int] = None,
    concepts_limit: Optional[int] = None,
) -> Any:
    notes = notes if isinstance(notes, dict) else {}
    data = _coerce_notes(notes)
    clean_skill = _clean(skill)
    title = _clean(notes.get("title")) or (
        f"{clean_skill} - Session Notes" if clean_skill else "Session Notes"
    )
    teacher = _clean(notes.get("teacher"))
    session_date = _clean(notes.get("date"))

    # Determine layout parameters by level
    if min_3_mode:
        font_scale = 1.05
        bullets_per_slide = MAX_TOPIC_NOTES
        use_slide_table = False
        group_slides_flag = False
    elif level == 0:
        font_scale = 1.0
        bullets_per_slide = MAX_TOPIC_NOTES
        use_slide_table = False
        group_slides_flag = False
    elif level == 1:
        font_scale = 0.90
        bullets_per_slide = 4
        use_slide_table = False
        group_slides_flag = True
    elif level == 2:
        font_scale = 0.84
        bullets_per_slide = 2
        use_slide_table = True
        group_slides_flag = True
        hints_limit = hints_limit if hints_limit is not None else 6
        questions_limit = questions_limit if questions_limit is not None else 6
        code_mode = code_mode if code_mode != "full" else "truncated"
    else:  # level == 3
        font_scale = 0.78
        bullets_per_slide = 2
        use_slide_table = True
        group_slides_flag = True
        hints_limit = hints_limit if hints_limit is not None else 5
        questions_limit = questions_limit if questions_limit is not None else 5
        slide_rows_limit = slide_rows_limit if slide_rows_limit is not None else 12
        code_mode = code_mode if code_mode != "full" else "truncated"

    PDFClass = create_notes_pdf_class()
    pdf = PDFClass(
        document_title=title,
        teacher=teacher,
        session_date=session_date,
        font_scale=font_scale,
    )
    pdf.add_page()

    pdf.render_text("SKILLSPHERE", size=10, style="B", color=MUTED_RGB, line_height=5.2)
    pdf.render_text("AI Generated Educational Notes", size=17, style="B", color=INK_RGB, line_height=8.0)
    pdf.render_text(title, size=12, style="B", color=BRAND_RGB, line_height=6.2)
    pdf.ln(2 * font_scale)
    pdf.detail_row("Subject:", clean_skill or "General")
    pdf.detail_row("Main Topic:", title)
    pdf.detail_row("Teacher:", teacher)
    pdf.detail_row("Session Date:", session_date)
    pdf.detail_row("Learning Level:", "Beginner")
    pdf.ln(2 * font_scale)
    toc_sections = _available_educational_sections(notes, data)
    if toc_sections:
        pdf.section_heading("Table of Contents")
        for section in toc_sections:
            pdf.bullet(section, indent=3, size=9.4)
    pdf.add_page()

    # Title & Metadata
    pdf._font(pdf.body_family, "B", round(16 * font_scale, 1))
    pdf.render_text(title, size=16, style="B", color=INK_RGB, line_height=7.6)
    if clean_skill:
        pdf.render_text(f"Skill Focus: {clean_skill}", size=9.6, style="I", color=MUTED_RGB, line_height=5.2)
    pdf.ln(1.5 * font_scale)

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

    objectives = _clean_list(notes.get("learning_objectives"), 8) or data["key_concepts"][:5]
    if objectives:
        pdf.section_heading("1. Learning Objectives")
        for item in objectives:
            pdf.bullet(item)

    introduction = _clean(notes.get("introduction") or data["summary"])
    if introduction:
        pdf.section_heading("2. Introduction")
        pdf.render_text(introduction, size=9.8, line_height=5.4)

    basic_concepts = _clean_list(notes.get("basic_concepts"), 10) or data["definitions"]
    if basic_concepts:
        pdf.section_heading("3. Basic Concepts")
        for item in basic_concepts:
            pdf.bullet(item)

    topic_explanations = _as_dict_list(notes.get("topic_explanations"), 20)
    if topic_explanations:
        pdf.section_heading("4. Topic-wise Detailed Explanation")
        for index, item in enumerate(topic_explanations, start=1):
            label = _clean(item.get("title")) or f"Topic {index}"
            timestamp = _format_timestamp(item.get("timestamp"))
            pdf.subheading(f"{label} ({timestamp})" if timestamp else label)
            for field_label, field_key in (
                ("Simple definition", "simple_definition"),
                ("Why it is used", "why_it_is_used"),
                ("How it works", "how_it_works"),
                ("Syntax", "syntax"),
                ("Simple example", "simple_example"),
                ("Expected output", "expected_output"),
                ("Real-world application", "real_world_application"),
            ):
                value = _clean(item.get(field_key))
                if value:
                    pdf.render_text(f"{field_label}: {value}", size=9.4, line_height=5.0, indent=3)
            for step in _clean_list(item.get("step_by_step"), 8):
                pdf.bullet(step, indent=5)

    code_examples = _as_dict_list(notes.get("code_examples"), 20)
    if code_examples:
        pdf.section_heading("5. Syntax and Code Examples")
        for index, item in enumerate(code_examples, start=1):
            pdf.subheading(_clean(item.get("title")) or f"Code Example {index}")
            for code in _clean_list(item.get("code"), 4):
                pdf.code_line(code)
            for field_label, field_key in (
                ("Explanation", "explanation"),
                ("Expected output", "expected_output"),
                ("Output explanation", "output_explanation"),
            ):
                value = _clean(item.get(field_key))
                if value:
                    pdf.render_text(f"{field_label}: {value}", size=9.4, line_height=5.0, indent=3)

    practical_examples = _clean_list(notes.get("practical_examples"), 20)
    if practical_examples:
        pdf.section_heading("6. Practical Examples")
        for item in practical_examples:
            pdf.bullet(item)

    duration_str = _clean(notes.get("duration") or notes.get("actual_duration")).lower()
    short_duration = any(k in duration_str for k in ("min", "sec")) and not any(k in duration_str for k in ("45", "50", "60", "hr", "hour"))
    is_sparse = (
        min_3_mode
        and (
            short_duration
            or (
                len(data["key_concepts"])
                + len(data["topics"])
                + len(data["hints"])
                + len(data["revision_questions"])
                + len(data.get("plan_vs_covered") or [])
                <= 8
            )
        )
    )
    if is_sparse:
        pdf.render_callout("Short class: limited content captured")

    # Sources & Recording info (on Page 1 if min_3_mode)
    if min_3_mode:
        source_labels = _render_source_labels(notes.get("sources"))
        warnings = _clean_list(notes.get("warnings"), MAX_WARNINGS)
        if source_labels or warnings:
            pdf.section_heading("Sources Used")
            if source_labels:
                for label in source_labels:
                    pdf.bullet(label, indent=3, size=9.4)
            if warnings:
                pdf.subheading("Warnings")
                for warning in warnings:
                    pdf.render_text(f"- {warning}", size=9.1, color=WARN_RGB, line_height=5.0, indent=3)

        pdf.section_heading("Recording Information")
        rec_info = notes.get("recording_info") if isinstance(notes.get("recording_info"), dict) else {}
        if rec_info.get("available"):
            status_text = "Recording present"
            if rec_info.get("duration_display"):
                status_text += f" ({_clean(rec_info['duration_display'])})"
            pdf.detail_row("Status:", status_text)
            pdf.detail_row("Access:", "Shared with teacher and learner" if rec_info.get("shared_with_student", True) else "Restricted to teacher")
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

        # Force page break to Page 2
        pdf.add_page()

    # Page 2 content (or continuation in normal mode)
    if data.get("plan_vs_covered"):
        pdf.section_heading("Planned vs Covered Topics")
        for item in data["plan_vs_covered"]:
            topic = _clean(item.get("topic") or item.get("title"))
            raw_status = _clean(item.get("status")).lower()
            evidence = _clean(item.get("evidence"))
            if not topic:
                continue
            if raw_status in ("covered", "yes", "completed"):
                badge = "[COVERED]"
                color = (34, 139, 34)
            elif raw_status in ("partially_covered", "partial", "partially"):
                badge = "[PARTIALLY COVERED]"
                color = (204, 136, 0)
            else:
                badge = "[NOT COVERED]"
                color = (178, 34, 34)
            pdf.render_text(f"{badge}  {topic}", size=9.8, style="B", color=color, line_height=5.2)
            if evidence:
                pdf.render_text(f"Evidence: {evidence}", size=8.8, color=MUTED_RGB, line_height=4.8, indent=4)
            pdf.ln(0.8 * font_scale)

    concepts = data["key_concepts"]
    if concepts_limit is not None:
        concepts = concepts[:concepts_limit]
    if concepts:
        pdf.section_heading("Key Concepts")
        for item in concepts:
            pdf.bullet(item)

    if data["definitions"]:
        pdf.section_heading("Important Definitions")
        for item in data["definitions"]:
            pdf.bullet(item)

    if data["key_points"]:
        pdf.section_heading("Key Points")
        for item in data["key_points"]:
            pdf.bullet(item)

    important_points = _clean_list(notes.get("important_points"), 20) or data["key_points"][:8]
    if important_points:
        pdf.section_heading("8. Important Points")
        for item in important_points:
            pdf.bullet(item)

    quick_revision = _clean_list(notes.get("quick_revision"), 20) or data["key_points"][:8]
    if quick_revision:
        pdf.section_heading("9. Quick Revision")
        for item in quick_revision:
            pdf.bullet(item)

    practice_questions = _as_dict_list(notes.get("practice_questions"), 30)
    if practice_questions:
        pdf.section_heading("10. Practice Questions")
        for category, label in (
            ("basic", "Basic Questions"),
            ("understanding", "Understanding Questions"),
            ("practical", "Practical Questions"),
        ):
            matching = [q for q in practice_questions if _clean(q.get("category")).lower() == category]
            if not matching:
                continue
            pdf.subheading(label)
            for index, item in enumerate(matching, start=1):
                question = _clean(item.get("question"))
                if not question:
                    continue
                hint = _clean(item.get("hint"))
                pdf.render_text(f"{index}. {question}", size=9.5, line_height=5.1, indent=3)
                if hint:
                    pdf.render_text(f"Hint: {hint}", size=8.8, color=MUTED_RGB, line_height=4.7, indent=6)

    # Slide-by-slide notes
    raw_slides = _as_dict_list(notes.get("slide_notes") or notes.get("slides"), 60)
    slides = _group_slides(raw_slides) if group_slides_flag else raw_slides
    if slide_rows_limit is not None and len(slides) > slide_rows_limit:
        # Cut from the middle to preserve both early and late slides
        half = slide_rows_limit // 2
        slides = slides[:half] + slides[-(slide_rows_limit - half):]

    if slides:
        pdf.section_heading("Slide-by-Slide Notes")
        if use_slide_table:
            avail_w = pdf.usable_width()
            w_time = 18.0
            w_title = 48.0
            w_pts = max(20.0, avail_w - w_time - w_title)

            pdf.ensure_space(14)
            pdf.set_fill_color(240, 240, 245)
            pdf._font(pdf.body_family, "B", round(8.5 * font_scale, 1))
            pdf.set_text_color(*INK_RGB)
            pdf.cell(w_time, 6.0, "Time", border=1, align="C", fill=True)
            pdf.cell(w_title, 6.0, "Slide Title", border=1, align="L", fill=True)
            pdf.cell(w_pts, 6.0, "Key Points", border=1, align="L", fill=True)
            pdf.ln()

            for slide in slides:
                slide_title = _clean(slide.get("title")) or "Slide"
                timestamp = _format_timestamp(slide.get("timestamp")) or "-"
                bullet_items = _clean_list(slide.get("notes") or slide.get("bullets"), bullets_per_slide)
                points_str = " • ".join(bullet_items) if bullet_items else "-"

                pdf.ensure_space(7)
                pdf._font(pdf.mono_family, "", round(8.0 * font_scale, 1))
                pdf.set_text_color(*MUTED_RGB)
                pdf.cell(w_time, 5.8, timestamp, border=1, align="C")

                pdf._font(pdf.body_family, "B", round(8.0 * font_scale, 1))
                pdf.set_text_color(*INK_RGB)
                pdf.cell(w_title, 5.8, _soft_wrap_line(slide_title[:32]), border=1, align="L")

                pdf._font(pdf.body_family, "", round(8.0 * font_scale, 1))
                pdf.set_text_color(55, 55, 65)
                pdf.cell(w_pts, 5.8, _soft_wrap_line(points_str[:85]), border=1, align="L")
                pdf.ln()
        else:
            for slide in slides:
                slide_title = _clean(slide.get("title")) or "Slide"
                timestamp = _format_timestamp(slide.get("timestamp"))
                label = f"{slide_title}  ({timestamp})" if timestamp else slide_title
                pdf.subheading(label)
                for note in _clean_list(slide.get("notes") or slide.get("bullets"), bullets_per_slide):
                    pdf.bullet(note, indent=5)
                if code_mode != "none":
                    slide_code = _clean_list(slide.get("code"), MAX_TOPIC_CODE)
                    if code_mode == "truncated":
                        slide_code = _truncate_code(slide_code, 3)
                    for code in slide_code:
                        pdf.code_line(code)

    if data["topics"]:
        pdf.section_heading("Topic-wise Notes")
        for topic in data["topics"]:
            topic_title = _clean(topic.get("title")) or "Topic"
            timestamp = _format_timestamp(topic.get("timestamp"))
            label = f"{topic_title}  ({timestamp})" if timestamp else topic_title
            pdf.subheading(label)
            for note in _clean_list(topic.get("notes"), bullets_per_slide):
                pdf.bullet(note, indent=5)
            if code_mode != "none":
                topic_code = _clean_list(topic.get("code"), MAX_TOPIC_CODE)
                if code_mode == "truncated":
                    topic_code = _truncate_code(topic_code, 3)
                for code in topic_code:
                    pdf.code_line(code)

    for heading, key in (
        ("Detailed Explanations", "detailed_explanations"),
        ("Step-by-Step Procedures", "step_by_step"),
        ("Practical Examples", "practical_examples"),
        ("Exam-Focus Points", "exam_points"),
        ("Supplementary Explanations", "supplementary_notes"),
        ("Unclear or Unreadable Text", "unclear_text"),
    ):
        entries = _text_entry_pairs(notes.get(key))
        if entries:
            pdf.section_heading(heading)
            for entry_heading, details in entries:
                if entry_heading:
                    pdf.subheading(entry_heading)
                if details:
                    pdf.render_text(details, size=9.6, line_height=5.2)

    conclusion = _clean(notes.get("conclusion"))
    if conclusion:
        pdf.section_heading("Conclusion")
        pdf.render_text(conclusion, size=9.7, line_height=5.2)

    # Extracted slide text, screen content & whiteboard
    extracted_content = _as_dict_list(notes.get("extracted_content"), 60)
    if extracted_content:
        pdf.section_heading("Supporting Source Details")
        for item in extracted_content:
            slide_title = _clean(item.get("title") or item.get("slide_title")) or "Slide"
            timestamp = _format_timestamp(item.get("timestamp") or item.get("time"))
            label = f"{slide_title}  ({timestamp})" if timestamp else slide_title
            pdf.subheading(label)
            for paragraph in _clean_list(item.get("paragraphs"), 12):
                pdf.render_text(paragraph, size=9.4, line_height=5.0)
            for bullet in _clean_list(item.get("bullets"), 16):
                pdf.bullet(bullet, indent=4, size=9.4)
            for definition in _clean_list(item.get("definitions") or item.get("technical_terms"), 12):
                pdf.bullet(f"Definition / term: {definition}", indent=4, size=9.4)
            if code_mode != "none":
                for code in _clean_list(item.get("code"), MAX_TOPIC_CODE):
                    pdf.code_line(code)
            for formula in _clean_list(item.get("formulas"), 12):
                pdf.code_line(formula)
            diagram = _clean(item.get("diagram_description"))
            if diagram:
                pdf.render_text(f"Diagram: {diagram}", size=9.2, line_height=5.0, indent=4)

    screen_info = notes.get("screen_sharing") if isinstance(notes.get("screen_sharing"), dict) else {}
    screen_summary = _clean(screen_info.get("summary"))
    screen_bullets = _clean_list(notes.get("screen_share_content"), 24)
    if screen_summary or screen_bullets:
        pdf.section_heading("Screen-Sharing Content")
        if screen_summary:
            pdf.render_text(screen_summary, size=9.7, line_height=5.2)
        for item in screen_bullets:
            pdf.bullet(item, indent=3, size=9.5)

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

    if min_3_mode:
        # Force page break to Page 3
        pdf.add_page()

    # Page 3 / Practice & Revision
    if code_mode != "none" and data["formulas_or_code"]:
        pdf.section_heading("Code & Formulas")
        formula_items = data["formulas_or_code"]
        if code_mode == "truncated":
            formula_items = _truncate_code(formula_items, 4)
        for item in formula_items:
            if "\n" in item or re.search(r"[{};=<>]", item):
                pdf.code_line(item)
            else:
                pdf.bullet(item, indent=3)

    hints_list = data["hints"]
    if hints_limit is not None:
        hints_list = hints_list[:hints_limit]
    if hints_list:
        pdf.section_heading("Hints")
        for item in hints_list:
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
            pdf.ln(1 * font_scale)

    mistakes_list = data["common_mistakes"]
    if common_mistakes_limit is not None:
        mistakes_list = mistakes_list[:common_mistakes_limit]
    if mistakes_list:
        pdf.section_heading("Common Mistakes")
        for item in mistakes_list:
            pdf.bullet(item)

    rev_list = data["revision_questions"]
    if questions_limit is not None:
        rev_list = rev_list[:questions_limit]
    if rev_list:
        pdf.section_heading("Revision Questions")
        for index, item in enumerate(rev_list, start=1):
            question = _clean(item.get("question") or item.get("title"))
            hint = _clean(item.get("hint"))
            if not question:
                continue
            pdf.render_text(f"{index}. {question}", size=9.8, style="B", color=(52, 52, 60), line_height=5.3)
            if hint:
                pdf.render_text(f"Hint: {hint}", size=9.2, color=(78, 78, 88), line_height=5.0, indent=4)
            pdf.ln(0.8 * font_scale)

    if data["next_steps"]:
        pdf.section_heading("Next Steps")
        for item in data["next_steps"]:
            pdf.bullet(item)

    # In min_3_mode or if requested, add the study-plan block
    if min_3_mode:
        pdf.section_heading("How to Revise This Class")
        for point in _build_study_plan_points(data, clean_skill):
            pdf.bullet(point, indent=4, size=9.5)

    # In normal mode, sources & recording info are at the bottom
    if not min_3_mode:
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

        pdf.section_heading("Recording Information")
        rec_info = notes.get("recording_info") if isinstance(notes.get("recording_info"), dict) else {}
        if rec_info.get("available"):
            status_text = "Recording present"
            if rec_info.get("duration_display"):
                status_text += f" ({_clean(rec_info['duration_display'])})"
            pdf.detail_row("Status:", status_text)
            pdf.detail_row("Access:", "Shared with teacher and learner" if rec_info.get("shared_with_student", True) else "Restricted to teacher")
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
        transcript_msg = "Not available - audio was not used for notes generation."
        try:
            from app.core.config import settings
            if getattr(settings, "notes_use_audio", False):
                transcript_msg = "Not available - no audio was captured for this session."
        except Exception:
            pass
        pdf.detail_row(
            "Transcript:",
            "Available - generated from the session audio."
            if notes.get("transcript_available")
            else transcript_msg,
        )

    # Guarantee minimum 3 pages in min_3_mode
    if min_3_mode:
        while pdf.page_no() < 3:
            pdf.add_page()
            pdf.subheading("Additional Practice & Reflection")
            pdf.render_text(
                "Use this space to solve the revision questions and record your personal takeaways from the session.",
                size=9.2,
                color=MUTED_RGB,
            )

    return pdf


def _hard_trim_loop(
    notes: dict,
    skill: str,
    max_pages: int,
) -> tuple[Any, int]:
    """Iteratively trim non-essential items at clean boundaries until page_count <= max_pages."""
    # Step 1: drop code details entirely
    pdf = _render_pdf_pass(notes, skill, None, level=3, code_mode="none")
    if pdf.page_no() <= max_pages:
        return pdf, pdf.page_no()

    # Step 2: drop code details and trim common mistakes
    pdf = _render_pdf_pass(notes, skill, None, level=3, code_mode="none", common_mistakes_limit=3)
    if pdf.page_no() <= max_pages:
        return pdf, pdf.page_no()

    # Step 3: cut slide rows from the middle down to 8
    pdf = _render_pdf_pass(
        notes, skill, None, level=3, code_mode="none", common_mistakes_limit=3, slide_rows_limit=8
    )
    if pdf.page_no() <= max_pages:
        return pdf, pdf.page_no()

    # Step 4: cut slide rows to 4, hints & questions to 3
    pdf = _render_pdf_pass(
        notes,
        skill,
        None,
        level=3,
        code_mode="none",
        common_mistakes_limit=2,
        slide_rows_limit=4,
        hints_limit=3,
        questions_limit=3,
        concepts_limit=6,
    )
    if pdf.page_no() <= max_pages:
        return pdf, pdf.page_no()

    # Step 5: ultimate compact trim: slide rows to 2, hints/questions to 2, concepts to 4
    pdf = _render_pdf_pass(
        notes,
        skill,
        None,
        level=3,
        code_mode="none",
        common_mistakes_limit=1,
        slide_rows_limit=2,
        hints_limit=2,
        questions_limit=2,
        concepts_limit=4,
    )
    return pdf, pdf.page_no()


def render_notes_pdf(
    notes: dict,
    skill: str,
    snapshot_images: Optional[list[dict]] = None,
    return_page_count: bool = False,
) -> Union[bytes, tuple[bytes, int]]:
    """Render branded learner-friendly notes PDF enforcing [min_pages, max_pages] bounds.

    - Min pages (default 3): short/sparse classes expand via 3-page layout with study plan.
    - Max pages (default 8): compaction ladder (L0 -> L1 -> L2 -> L3 -> hard trim).
    """
    try:
        from app.core.config import settings
        min_pages = int(getattr(settings, "notes_pdf_min_pages", 3) or 3)
        max_pages = int(getattr(settings, "notes_pdf_max_pages", 8) or 8)
    except Exception:
        min_pages, max_pages = 3, 8

    # Pass 0: Try standard Level 0
    pdf = _render_pdf_pass(notes, skill, snapshot_images, level=0, min_3_mode=False)
    page_count = pdf.page_no()
    level_used = "Level 0"

    if page_count < min_pages:
        # Sparse/short session: switch to structured 3-page format
        logger.info("[notes_pdf] Initial page count %d < min %d; re-rendering with 3-page layout", page_count, min_pages)
        pdf = _render_pdf_pass(notes, skill, snapshot_images, level=0, min_3_mode=True)
        page_count = pdf.page_no()
        level_used = "Min 3 Pages"
    elif page_count > max_pages:
        # Compaction ladder: Level 1 -> Level 2 -> Level 3
        ladder_levels = [
            (1, "Level 1 (reduced font/spacing, grouped slides, max 4 bullets)"),
            (2, "Level 2 (compact table, hints/questions <= 6, code truncated)"),
            (3, "Level 3 (hard trim: top 12 slide rows, hints/questions <= 5)"),
        ]
        compacted = False
        for lvl_num, lvl_desc in ladder_levels:
            logger.info(
                "[notes_pdf] Page count %d exceeds max %d; retrying at %s",
                page_count,
                max_pages,
                lvl_desc,
            )
            pdf = _render_pdf_pass(notes, skill, snapshot_images, level=lvl_num, min_3_mode=False)
            page_count = pdf.page_no()
            if page_count <= max_pages:
                level_used = f"Level {lvl_num}"
                compacted = True
                break

        if not compacted and page_count > max_pages:
            logger.warning("[notes_pdf] Page count %d still exceeds %d after Level 3; applying hard trim loop", page_count, max_pages)
            pdf, page_count = _hard_trim_loop(notes, skill, max_pages)
            level_used = "Level 3 Hard Trim"

    if page_count < min_pages:
        while pdf.page_no() < min_pages:
            pdf.add_page()
            pdf.subheading("Additional Practice & Notes")
            pdf.render_text(
                "Use this section for independent study, exercise solutions, and class reflection notes.",
                size=9.2,
                color=MUTED_RGB,
            )
        page_count = pdf.page_no()

    logger.info(
        "Rendered notes PDF: level=%s, final_page_count=%d (bounds=[%d, %d])",
        level_used,
        page_count,
        min_pages,
        max_pages,
    )

    pdf_bytes = bytes(pdf.output())
    if return_page_count:
        return pdf_bytes, page_count
    return pdf_bytes


def render_notes_pdf_bounded(
    notes: dict,
    skill: str,
    snapshot_images: Optional[list[dict]] = None,
) -> tuple[bytes, int]:
    """Convenience helper returning both the rendered PDF bytes and final page count."""
    result = render_notes_pdf(notes, skill, snapshot_images=snapshot_images, return_page_count=True)
    if isinstance(result, tuple):
        return result
    return result, 1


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
