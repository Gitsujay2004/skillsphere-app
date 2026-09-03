import logging
from datetime import timedelta
from typing import Optional

from app.core.gemini import get_gemini_client

logger = logging.getLogger(__name__)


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
    (skill, scheduled time, duration) plus the participant names. The PDF layer
    always has this, so a download can never be blocked on AI availability.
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

    return {
        "title": f"{ls.skill} — Session Notes",
        "date": date,
        "time": time,
        "duration": f"{duration_minutes} minute{'s' if duration_minutes != 1 else ''}",
        "teacher": teacher_name,
        "student": student_name,
    }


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
    """Generate the simplified notes for a LiveSession.

    No recording/video is used. The description is built from whatever was
    actually logged during the live session (attendance, chat, whiteboard).
    Only when the session has no real recorded content is a short 2-line,
    skill-specific description requested from Gemini. Always returns a dict,
    so notes are always saved and the PDF always has content.
    """
    notes = await basic_session_notes(ls, tz_offset_minutes)

    summary = await real_session_summary(ls)
    if summary:
        notes["description"] = summary
    else:
        description = await _generate_description(ls.skill)
        if description:
            notes["description"] = description

    return notes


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
}


def _pdf_safe(value) -> str:
    """Coerce a value to a str that fpdf2 core fonts (latin-1) can render.

    Non-string values become "" (None) or their str() form. Common Unicode
    punctuation (em/en dashes, curly quotes, ellipsis) is first mapped to a
    plain ASCII equivalent, then any character still outside the latin-1 range
    (emoji, arrows, CJK, etc.) is replaced so PDF generation never crashes on
    Unicode content from Gemini.
    """
    if value is None:
        return ""
    s = value if isinstance(value, str) else str(value)
    for char, replacement in _UNICODE_TO_ASCII.items():
        s = s.replace(char, replacement)
    return s.encode("latin-1", errors="replace").decode("latin-1")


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


def generate_notes_pdf(notes: dict, skill: str) -> bytes:
    from fpdf import FPDF

    class SkillSpherePDF(FPDF):
        def header(self):
            self.set_fill_color(255, 127, 80)
            self.rect(0, 0, 210, 30, "F")
            self.set_font("Helvetica", "B", 18)
            self.set_text_color(255, 255, 255)
            self.set_y(6)
            self.cell(0, 10, "SkillSphere Session Notes", align="C")
            self.ln(12)

        def footer(self):
            self.set_y(-15)
            self.set_font("Helvetica", "I", 8)
            self.set_text_color(150, 150, 150)
            self.cell(0, 10, f"Page {self.page_no()}/{{nb}}", align="C")

    pdf = SkillSpherePDF()
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_page()

    title = notes.get("title") or f"{skill} — Session Notes"

    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(51, 51, 51)
    pdf.multi_cell(0, 9, _pdf_safe(title))
    pdf.ln(4)

    def detail_row(label, value):
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(255, 127, 80)
        pdf.cell(30, 6, _pdf_safe(label))
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(51, 51, 51)
        pdf.multi_cell(0, 6, _pdf_safe(value))
        pdf.ln(1)

    detail_row("Date", notes.get("date") or "")

    session_time = notes.get("time") or ""
    duration = notes.get("duration") or ""
    if session_time and duration:
        session_detail = f"{session_time} — Duration: {duration}"
    else:
        session_detail = session_time or duration
    detail_row("Time", session_detail)

    detail_row("Teacher", notes.get("teacher") or "")
    detail_row("Student", notes.get("student") or "")

    pdf.ln(3)

    description = notes.get("description") or ""
    if description:
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(51, 51, 51)
        pdf.multi_cell(0, 5, _pdf_safe(_strip_template_leadin(description)))

    return bytes(pdf.output())
