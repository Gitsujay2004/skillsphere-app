import io
import logging
import re
from copy import deepcopy
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Table,
    TableStyle,
    XPreformatted,
)

logger = logging.getLogger(__name__)

_FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
_BRAND = colors.HexColor("#7C3AED")
_INK = colors.HexColor("#1C1917")
_MUTED = colors.HexColor("#6B7280")
_RULE = colors.HexColor("#E7E5E4")
_CODE_BG = colors.HexColor("#F5F5F4")


_PLACEHOLDER_FRAGMENTS = (
    "no specific slide",
    "no slide or whiteboard content",
    "no specific content was provided",
    "content was not provided",
    "no content was provided",
)


def _is_placeholder(value: Any) -> bool:
    text = _clean(value).lower()
    return not text or any(fragment in text for fragment in _PLACEHOLDER_FRAGMENTS)


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (dict, list, tuple)):
        return ""
    return str(value).strip()


def _esc(value: Any) -> str:
    return escape(_clean(value))


def _lines(value: Any, limit: Optional[int] = None) -> list[str]:
    if isinstance(value, str):
        items = [line.strip() for line in value.split("\n") if line.strip()]
    elif isinstance(value, (list, tuple)):
        items = [_clean(item) for item in value if _clean(item)]
    else:
        items = []
    return items[:limit] if limit else items


def _dicts(value: Any, limit: Optional[int] = None) -> list[dict]:
    if not isinstance(value, (list, tuple)):
        return []
    items = [item for item in value if isinstance(item, dict)]
    return items[:limit] if limit else items


def _register_fonts() -> None:
    for name, filename in (
        ("SkillSphere", "DejaVuSans.ttf"),
        ("SkillSphere-Bold", "DejaVuSans-Bold.ttf"),
        ("SkillSphere-Mono", "DejaVuSansMono.ttf"),
        ("SkillSphere-Tamil", "NotoSansTamil-Regular.ttf"),
        ("SkillSphere-Tamil-Bold", "NotoSansTamil-Bold.ttf"),
    ):
        if name in pdfmetrics.getRegisteredFontNames():
            continue
        path = _FONT_DIR / filename
        if not path.exists():
            continue
        try:
            pdfmetrics.registerFont(TTFont(name, str(path)))
        except Exception as exc:
            logger.warning("[notes][reportlab] could not register font %s: %s", filename, exc)


def _has_tamil(value: str) -> bool:
    return any("\u0b80" <= char <= "\u0bff" for char in value)


def _styles(body: str, bold: str) -> dict:
    def make(name: str, size: float, leading: float, **kwargs) -> ParagraphStyle:
        options = {
            "fontName": body,
            "fontSize": size,
            "leading": leading,
            "textColor": _INK,
            "alignment": TA_LEFT,
            "spaceAfter": 2,
        }
        options.update(kwargs)
        return ParagraphStyle(name, **options)

    return {
        "title": make("SkillTitle", 18, 23, fontName=bold, spaceAfter=4),
        "subtitle": make("SkillSubtitle", 9.5, 13, textColor=_MUTED, spaceAfter=8),
        "heading": make("SkillHeading", 12.5, 16, fontName=bold, textColor=_BRAND, spaceBefore=10, spaceAfter=5),
        "subheading": make("SkillSubheading", 10.5, 14, fontName=bold, spaceBefore=6, spaceAfter=3),
        "body": make("SkillBody", 9.8, 14.5, spaceAfter=4),
        "bullet": make("SkillBullet", 9.6, 14, leftIndent=10, bulletIndent=0, spaceAfter=2),
        "code": make("SkillCode", 8.2, 11, fontName="SkillSphere-Mono", backColor=_CODE_BG, leftIndent=6, spaceAfter=2),
        "caption": make("SkillCaption", 8, 11, fontName=bold, textColor=_MUTED, spaceBefore=2, spaceAfter=6),
    }


def _draw_header(canvas, doc, title: str, bold: str) -> None:
    canvas.saveState()
    canvas.setFillColor(_BRAND)
    canvas.rect(0, A4[1] - 21 * mm, A4[0], 21 * mm, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont(bold, 12)
    canvas.drawCentredString(A4[0] / 2.0, A4[1] - 13 * mm, _clean(f"SkillSphere  |  {title}")[:110])
    canvas.restoreState()


def _section(story: list, heading: str, styles: dict) -> None:
    story.append(Paragraph(_esc(heading), styles["heading"]))


def _bullets(story: list, items: list[str], styles: dict, escape_text: bool = True) -> None:
    for item in items:
        if _is_placeholder(item):
            continue
        text = _esc(item) if escape_text else item
        story.append(Paragraph(text, styles["bullet"], bulletText="•"))


def _code_block(code: str, styles: dict) -> Table:
    style = ParagraphStyle(
        "SkillCodeBlock",
        parent=styles["code"],
        fontName=styles["code"].fontName,
        fontSize=8.2,
        leading=11,
    )
    preserved = escape(code).replace(" ", "&nbsp;")
    table = Table([[XPreformatted(preserved, style)]], colWidths=[166 * mm], hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), _CODE_BG),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return table


def _table_of_rows(rows: list[list[str]], styles: dict) -> Table:
    data = [[Paragraph(_esc(cell), styles["body"]) for cell in row] for row in rows]
    table = Table(data, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, _RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def _metadata_table(rows: list[tuple[str, str]], styles: dict) -> Table:
    data = [
        [
            Paragraph(f"<b>{_esc(label)}</b>", styles["body"]),
            Paragraph(_esc(value) if _clean(value) else "-", styles["body"]),
        ]
        for label, value in rows
    ]
    table = Table(data, colWidths=[36 * mm, 130 * mm], hAlign="LEFT")
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, _RULE),
    ]))
    return table


def _numbered_section(story: list, number: int, heading: str, styles: dict) -> None:
    story.append(Paragraph(f"<b>{number}. {_esc(heading)}</b>", styles["heading"]))


def _meaningful_lines(value: Any, limit: Optional[int] = None) -> list[str]:
    lines = [line for line in _lines(value, limit=limit) if not _is_placeholder(line)]
    return lines


def _objective_lines(notes: dict) -> list[str]:
    objectives = _meaningful_lines(notes.get("learning_objectives"))
    return objectives or _meaningful_lines(notes.get("key_concepts"), limit=5)


def _nested_field_lines(notes: dict, container: str, field: str) -> list[str]:
    values: list[str] = []
    for item in _dicts(notes.get(container)):
        values.extend(_meaningful_lines(item.get(field)))
    return values


def _available_sections(notes: dict) -> list[str]:
    sections: list[str] = []
    if _objective_lines(notes):
        sections.append("Learning Objectives")
    if any(_clean(notes.get(key)) and not _is_placeholder(notes.get(key)) for key in ("introduction", "summary", "topic_summary")):
        sections.append("Introduction")
    if _meaningful_lines(notes.get("basic_concepts") or notes.get("definitions") or notes.get("key_concepts")):
        sections.append("Basic Concepts")
    if (
        _dicts(notes.get("topic_explanations"))
        or _dicts(notes.get("topics"))
        or _dicts(notes.get("slide_notes") or notes.get("slides"))
    ):
        sections.append("Topic-wise Detailed Explanation")
    if (
        _dicts(notes.get("code_examples"))
        or _meaningful_lines(notes.get("formulas_or_code"))
        or _nested_field_lines(notes, "topics", "code")
        or _nested_field_lines({"slide_notes": notes.get("slide_notes") or notes.get("slides")}, "slide_notes", "code")
    ):
        sections.append("Syntax and Code Examples")
    if _meaningful_lines(notes.get("practical_examples") or notes.get("examples")):
        sections.append("Practical Examples")
    if _meaningful_lines(notes.get("common_mistakes")):
        sections.append("Common Mistakes")
    if _meaningful_lines(notes.get("important_points") or notes.get("exam_points") or notes.get("key_points")):
        sections.append("Important Points")
    if _meaningful_lines(notes.get("quick_revision") or notes.get("revision_points")):
        sections.append("Quick Revision")
    if (
        _dicts(notes.get("practice_questions"))
        or _dicts(notes.get("revision_questions"))
        or _dicts(notes.get("hints"))
    ):
        sections.append("Practice Questions")
    if _clean(notes.get("conclusion")) and not _is_placeholder(notes.get("conclusion")):
        sections.append("Conclusion")
    return sections


def _text_entry_pairs(value: Any) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for item in value if isinstance(value, (list, tuple)) else []:
        if isinstance(item, dict):
            heading = _clean(item.get("title") or item.get("heading") or item.get("term"))
            details = _clean(item.get("details") or item.get("explanation") or item.get("text") or item.get("definition"))
            if heading and details:
                pairs.append((heading, details))
            elif heading:
                pairs.append(("", heading))
            elif details:
                pairs.append(("", details))
        else:
            text = _clean(item)
            if text:
                pairs.append(("", text))
    return pairs


def _text_entries(story: list, value: Any, styles: dict) -> None:
    for heading, details in _text_entry_pairs(value):
        if heading:
            story.append(Paragraph(_esc(heading), styles["subheading"]))
        if details:
            story.append(Paragraph(_esc(details), styles["body"]))


def _labeled_text(story: list, label: str, value: Any, styles: dict) -> None:
    text = _clean(value)
    if text and not _is_placeholder(text):
        story.append(Paragraph(f"<b>{_esc(label)}:</b> {_esc(text)}", styles["body"]))


def _topic_explanation_blocks(story: list, notes: dict, styles: dict) -> None:
    for index, topic in enumerate(_dicts(notes.get("topic_explanations")), start=1):
        title = _clean(topic.get("title")) or f"Topic {index}"
        stamp = _clean(topic.get("timestamp"))
        block: list[Any] = [Paragraph(
            f"<b>{index}. {_esc(title)}</b>" + (f" [{_esc(stamp)}]" if stamp else ""),
            styles["subheading"],
        )]
        _labeled_text(block, "Simple definition", topic.get("simple_definition"), styles)
        _labeled_text(block, "Why it is used", topic.get("why_it_is_used"), styles)
        _labeled_text(block, "How it works", topic.get("how_it_works"), styles)
        _labeled_text(block, "Syntax", topic.get("syntax"), styles)
        _labeled_text(block, "Simple example", topic.get("simple_example"), styles)
        for step in _meaningful_lines(topic.get("step_by_step")):
            block.append(Paragraph(_esc(step), styles["bullet"], bulletText="-"))
        _labeled_text(block, "Expected output", topic.get("expected_output"), styles)
        _labeled_text(block, "Real-world application", topic.get("real_world_application"), styles)
        _labeled_text(block, "Source basis", topic.get("source_basis"), styles)
        story.append(KeepTogether(block))


def _code_example_blocks(story: list, notes: dict, styles: dict) -> None:
    for index, example in enumerate(_dicts(notes.get("code_examples")), start=1):
        code = _clean(example.get("code"))
        if not code:
            continue
        block: list[Any] = [Paragraph(
            f"<b>{_esc(_clean(example.get('title')) or f'Code Example {index}')}</b>",
            styles["subheading"],
        )]
        block.append(_code_block(code, styles))
        _labeled_text(block, "Explanation", example.get("explanation"), styles)
        _labeled_text(block, "Expected output", example.get("expected_output"), styles)
        _labeled_text(block, "Output explanation", example.get("output_explanation"), styles)
        story.append(KeepTogether(block))


def _practice_question_blocks(story: list, notes: dict, styles: dict) -> None:
    categories = (("basic", "Basic Questions"), ("understanding", "Understanding Questions"), ("practical", "Practical Questions"))
    practice = _dicts(notes.get("practice_questions"))
    if practice:
        for category, label in categories:
            matching = [q for q in practice if _clean(q.get("category")).lower() == category]
            if not matching:
                continue
            story.append(Paragraph(_esc(label), styles["subheading"]))
            for index, question in enumerate(matching, start=1):
                text = _clean(question.get("question"))
                if not text:
                    continue
                hint = _clean(question.get("hint"))
                suffix = f" <i>(Hint: {_esc(hint)})</i>" if hint else ""
                story.append(Paragraph(f"{index}. {_esc(text)}{suffix}", styles["bullet"]))
        return
    for index, question in enumerate(_dicts(notes.get("revision_questions")), start=1):
        text = _clean(question.get("question") or question.get("title"))
        if not text:
            continue
        hint = _clean(question.get("hint"))
        suffix = f" <i>(Hint: {_esc(hint)})</i>" if hint else ""
        story.append(Paragraph(f"{index}. {_esc(text)}{suffix}", styles["bullet"]))
    for hint in _dicts(notes.get("hints")):
        text = _clean(hint.get("question"))
        if text:
            story.append(Paragraph(_esc(text), styles["bullet"], bulletText="-"))


def has_meaningful_note_content(notes: Any) -> bool:
    notes = notes if isinstance(notes, dict) else {}
    educational_keys = (
        "summary", "topic_summary", "introduction", "learning_objectives", "basic_concepts",
        "topic_explanations", "code_examples", "important_points", "quick_revision",
        "practice_questions", "key_concepts", "definitions", "key_points", "topics",
        "slide_notes", "formulas_or_code", "screen_share_content", "whiteboard_content",
        "extracted_content", "detailed_explanations", "step_by_step", "practical_examples",
        "exam_points", "supplementary_notes", "conclusion",
    )
    return any(
        [line for line in _lines(notes.get(key)) if not _is_placeholder(line)]
        or [
            item for item in _dicts(notes.get(key))
            if not _is_placeholder(item.get("title") or item.get("text") or item)
        ]
        for key in educational_keys
    )


def render_notes_pdf_reportlab(
    notes: Any,
    skill: str = "",
    snapshot_images: Optional[list[dict]] = None,
    return_page_count: bool = False,
    require_content: bool = False,
) -> Any:
    notes = notes if isinstance(notes, dict) else {}
    if require_content and not has_meaningful_note_content(notes):
        raise ValueError(
            "No presentation or screen content was extracted. A notes PDF was not generated "
            "to avoid producing a generic placeholder document."
        )
    clean_skill = _clean(skill)
    title = _clean(notes.get("title")) or (
        f"{clean_skill} - Session Notes" if clean_skill else "Session Notes"
    )

    _register_fonts()
    dump_parts = [
        _clean(notes.get(key))
        for key in ("summary", "topic_summary", "description", "session_agenda")
    ]
    for key in ("key_concepts", "definitions", "key_points", "topics", "slide_notes", "important_points"):
        value = notes.get(key) or []
        dump_parts.extend(str(item) for item in value if isinstance(item, (str, dict, list)))
    registered = pdfmetrics.getRegisteredFontNames()
    body = (
        "SkillSphere-Tamil"
        if _has_tamil("\n".join(dump_parts)) and "SkillSphere-Tamil" in registered
        else "SkillSphere"
    )
    bold = (
        "SkillSphere-Tamil-Bold"
        if body == "SkillSphere-Tamil" and "SkillSphere-Tamil-Bold" in registered
        else "SkillSphere-Bold"
    )
    mono = "SkillSphere-Mono" if "SkillSphere-Mono" in registered else bold
    styles = _styles(body, bold)
    styles["code"] = ParagraphStyle(
        "SkillCode",
        fontName=mono,
        fontSize=8.2,
        leading=11,
        textColor=_INK,
        backColor=_CODE_BG,
        leftIndent=6,
        spaceAfter=2,
    )

    story: list[Any] = []
    story.append(Paragraph("SKILLSPHERE", styles["caption"]))
    story.append(Paragraph("AI Generated Educational Notes", styles["title"]))
    story.append(Paragraph(_esc(title), styles["subtitle"]))
    story.append(_metadata_table([
        ("Subject", clean_skill or "General"),
        ("Main Topic", title),
        ("Teacher", _clean(notes.get("teacher"))),
        ("Learner", _clean(notes.get("student"))),
        ("Session Date", _clean(notes.get("date"))),
        ("Learning Level", "Beginner"),
        ("Duration", _clean(notes.get("duration") or notes.get("actual_duration"))),
    ], styles))
    agenda = _clean(notes.get("session_agenda") or notes.get("description"))
    if agenda:
        story.append(Paragraph("<b>Session Plan</b>", styles["subheading"]))
        for line in agenda.split("\n"):
            if line.strip():
                story.append(Paragraph(_esc(line), styles["body"]))
    story.append(PageBreak())

    sections = _available_sections(notes)
    if sections:
        story.append(Paragraph("Table of Contents", styles["heading"]))
        for index, section in enumerate(sections, start=1):
            story.append(Paragraph(f"{index}. {_esc(section)}", styles["bullet"]))
        story.append(PageBreak())

    section_number = 0

    objectives = _objective_lines(notes)
    if objectives:
        section_number += 1
        _numbered_section(story, section_number, "Learning Objectives", styles)
        _bullets(story, objectives, styles)

    introduction = _clean(
        notes.get("introduction") or notes.get("summary") or notes.get("topic_summary") or notes.get("description")
    )
    if introduction and not _is_placeholder(introduction):
        section_number += 1
        _numbered_section(story, section_number, "Introduction", styles)
        for line in introduction.split("\n"):
            if line.strip():
                story.append(Paragraph(_esc(line), styles["body"]))

    basic_concepts = _meaningful_lines(notes.get("basic_concepts") or notes.get("definitions") or notes.get("key_concepts"))
    if basic_concepts:
        section_number += 1
        _numbered_section(story, section_number, "Basic Concepts", styles)
        _bullets(story, basic_concepts, styles)

    topic_explanations = _dicts(notes.get("topic_explanations"))
    topics = _dicts(notes.get("topics"))
    slides = _dicts(notes.get("slide_notes") or notes.get("slides"))
    if topic_explanations or topics or slides:
        section_number += 1
        _numbered_section(story, section_number, "Topic-wise Detailed Explanation", styles)
        if topic_explanations:
            _topic_explanation_blocks(story, notes, styles)
        for topic in topics:
            block: list[Any] = [Paragraph(_esc(_clean(topic.get("title")) or "Topic"), styles["subheading"])]
            for item in _meaningful_lines(topic.get("notes") or topic.get("bullets")):
                block.append(Paragraph(_esc(item), styles["bullet"], bulletText="•"))
            for rows in topic.get("tables") or []:
                if isinstance(rows, list) and rows:
                    block.append(_table_of_rows(rows, styles))
            story.append(KeepTogether(block))
        for slide in slides:
            heading = _clean(slide.get("title")) or "Slide"
            stamp = _clean(slide.get("timestamp") or slide.get("time"))
            if stamp:
                heading = f"{heading} [{stamp}]"
            block = [Paragraph(_esc(heading), styles["subheading"])]
            for item in _meaningful_lines(slide.get("notes") or slide.get("bullets")):
                block.append(Paragraph(_esc(item), styles["bullet"], bulletText="•"))
            for rows in slide.get("tables") or []:
                if isinstance(rows, list) and rows:
                    block.append(_table_of_rows(rows, styles))
            story.append(KeepTogether(block))
        for heading, key in (
            ("Detailed Explanations", "detailed_explanations"),
            ("Step-by-Step Procedures", "step_by_step"),
            ("Supplementary Explanations", "supplementary_notes"),
            ("Unclear or Unreadable Text", "unclear_text"),
        ):
            if _text_entry_pairs(notes.get(key)):
                story.append(Paragraph(_esc(heading), styles["subheading"]))
                _text_entries(story, notes.get(key), styles)

    code_examples = _dicts(notes.get("code_examples"))
    formulas = _meaningful_lines(notes.get("formulas_or_code"))
    nested_code = _nested_field_lines(notes, "topics", "code") + _nested_field_lines(
        {"slide_notes": slides}, "slide_notes", "code"
    )
    tables = [rows for rows in (notes.get("tables") or []) if isinstance(rows, list) and rows]
    if code_examples or formulas or nested_code or tables:
        section_number += 1
        _numbered_section(story, section_number, "Syntax and Code Examples", styles)
        if code_examples:
            _code_example_blocks(story, notes, styles)
        seen_code: set[str] = set()
        for code in nested_code + formulas:
            if code in seen_code:
                continue
            seen_code.add(code)
            story.append(KeepTogether([_code_block(code, styles)]))
        for rows in tables:
            story.append(_table_of_rows(rows, styles))

    practical_examples = _meaningful_lines(notes.get("practical_examples") or notes.get("examples"))
    if practical_examples:
        section_number += 1
        _numbered_section(story, section_number, "Practical Examples", styles)
        _bullets(story, practical_examples, styles)

    mistakes = _meaningful_lines(notes.get("common_mistakes"))
    if mistakes:
        section_number += 1
        _numbered_section(story, section_number, "Common Mistakes", styles)
        _bullets(story, mistakes, styles)

    important_points = _meaningful_lines(notes.get("important_points") or notes.get("exam_points") or notes.get("key_points"))
    if important_points:
        section_number += 1
        _numbered_section(story, section_number, "Important Points", styles)
        _bullets(story, important_points, styles)

    quick_revision = _meaningful_lines(notes.get("quick_revision") or notes.get("revision_points"))
    if quick_revision:
        section_number += 1
        _numbered_section(story, section_number, "Quick Revision", styles)
        _bullets(story, quick_revision, styles)

    if _dicts(notes.get("practice_questions")) or _dicts(notes.get("revision_questions")) or _dicts(notes.get("hints")):
        section_number += 1
        _numbered_section(story, section_number, "Practice Questions", styles)
        _practice_question_blocks(story, notes, styles)
        next_steps = _meaningful_lines(notes.get("next_steps") or notes.get("practice_task"))
        if next_steps:
            story.append(Paragraph("Next Steps", styles["subheading"]))
            _bullets(story, next_steps, styles)

    conclusion = _clean(notes.get("conclusion"))
    if conclusion and not _is_placeholder(conclusion):
        section_number += 1
        _numbered_section(story, section_number, "Conclusion", styles)
        for line in conclusion.split("\n"):
            if line.strip():
                story.append(Paragraph(_esc(line), styles["body"]))
        source_basis = _meaningful_lines(notes.get("source_basis"))
        if source_basis:
            story.append(Paragraph("Source Basis", styles["subheading"]))
            _bullets(story, source_basis, styles)


    rec_info = notes.get("recording_info") if isinstance(notes.get("recording_info"), dict) else {}
    _section(story, "Recording & Sources", styles)
    if rec_info and rec_info.get("has_recording") is False:
        story.append(Paragraph("Status: No recording was saved for this session.", styles["body"]))
    elif rec_info:
        story.append(Paragraph(_esc(f"Status: {_clean(rec_info.get('status')) or 'Recording available'}"), styles["body"]))
    else:
        story.append(Paragraph("Status: No recording was saved for this session.", styles["body"]))

    warnings = _lines(notes.get("warnings"))
    if warnings:
        _section(story, "Notes Warnings", styles)
        _bullets(story, warnings, styles)

    def build(pdf_story: list, total_pages: int) -> bytes:
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            leftMargin=15 * mm,
            rightMargin=15 * mm,
            topMargin=28 * mm,
            bottomMargin=22 * mm,
            title=title,
            author="SkillSphere",
        )

        def on_page(canvas, document):
            if document.page > 1:
                _draw_header(canvas, document, title, bold)
            canvas.saveState()
            canvas.setFont("SkillSphere", 8)
            canvas.setFillColor(_MUTED)
            canvas.drawCentredString(
                A4[0] / 2.0,
                12 * mm,
                _clean(f"SkillSphere Live Classroom  |  Page {document.page} of {total_pages}"),
            )
            canvas.setStrokeColor(_RULE)
            canvas.line(15 * mm, 16 * mm, A4[0] - 15 * mm, 16 * mm)
            canvas.restoreState()

        doc.build(deepcopy(list(pdf_story)), onFirstPage=on_page, onLaterPages=on_page)
        return buffer.getvalue()

    def page_count(pdf_bytes: bytes) -> int:
        return len(re.findall(rb"/Type\s*/Page(?!s)", pdf_bytes))

    pdf_bytes = build(story, 0)
    total_pages = page_count(pdf_bytes)
    if total_pages != 0:
        pdf_bytes = build(story, total_pages)
    if return_page_count:
        return pdf_bytes, total_pages
    return pdf_bytes
