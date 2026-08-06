import json
import logging
from typing import Optional

from app.core.gemini import get_gemini_client

logger = logging.getLogger(__name__)


async def _fetch_recording_from_gridfs(recording_file_id: str) -> Optional[tuple[bytes, str]]:
    """Fetch a recording from GridFS, returning ``(data, content_type)``.

    The content type is read from the GridFS file's ``metadata["contentType"]``,
    falling back to ``audio/webm`` if it wasn't stored.

    Raises ``ValueError`` with a clear message if the recording id is missing,
    the GridFS bucket is not initialized, or the file can't be found.
    """
    if not recording_file_id:
        raise ValueError("No recording file associated with this session")

    try:
        from bson import ObjectId
        from bson.errors import InvalidId
        from gridfs.errors import NoFile
        from app.core.database import get_gridfs_bucket

        gridfs = get_gridfs_bucket()
        if gridfs is None:
            raise ValueError("GridFS bucket is not initialized")

        opened = gridfs.open_download_stream(ObjectId(recording_file_id))
        if inspect.isawaitable(opened):
            opened = await opened
        if opened is None:
            raise ValueError("Recording file not found in storage")

        try:
            data = opened.read()
            if inspect.isawaitable(data):
                data = await data
            if not data:
                raise ValueError("Recording file is empty")

            metadata = opened.metadata or {}
            content_type = metadata.get("contentType") or "audio/webm"
        finally:
            # In motor's asyncio gridfs, close() resolves to the synchronous
            # GridOut.close via a property — not an awaitable. Handle both.
            try:
                closed = opened.close()
                if inspect.isawaitable(closed):
                    await closed
            except Exception:
                logger.debug("Failed to close GridFS stream", exc_info=True)

        return data, content_type
    except (NoFile, InvalidId):
        raise ValueError("Recording file not found in storage")
    except ValueError:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch recording from GridFS: {e}")
        raise ValueError(f"Failed to fetch recording from storage: {e}") from e


async def _transcribe_audio(audio_data: bytes, mime_type: str = "audio/webm") -> Optional[dict]:
    model = get_gemini_client()
    if not model:
        return None

    try:
        import base64
        audio_b64 = base64.b64encode(audio_data).decode("utf-8")

        response = model.generate_content(
            [
                (
                    "You are a transcription expert. Transcribe this teaching session recording.\n"
                    "Identify speakers as 'Teacher' and 'Student' where possible.\n"
                    "Return ONLY a JSON object (no markdown, no explanation) in this exact format:\n"
                    "{\n"
                    '  "transcript": [\n'
                    '    {"speaker": "Teacher", "text": "...", "timestamp": "00:00"},\n'
                    '    {"speaker": "Student", "text": "...", "timestamp": "00:15"}\n'
                    "  ]\n"
                    "}"
                ),
                {"inline_data": {"mime_type": mime_type, "data": audio_b64}},
            ],
            generation_config={"temperature": 0.2, "max_output_tokens": 16384},
        )

        text = response.text.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        return json.loads(text)

    except Exception as e:
        logger.error(f"Audio transcription failed: {e}")
        return None


async def _generate_structured_notes(transcript: dict, skill: str) -> Optional[dict]:
    model = get_gemini_client()
    if not model:
        return None

    transcript_text = "\n".join(
        f"[{entry.get('timestamp', '??')}] {entry.get('speaker', 'Speaker')}: {entry.get('text', '')}"
        for entry in transcript.get("transcript", [])
    )

    prompt = (
        f"You are a helpful learning assistant creating study notes from a {skill} teaching session.\n\n"
        f"Transcript:\n{transcript_text}\n\n"
        "Analyze this transcript and create comprehensive study notes.\n"
        "Return ONLY a JSON object (no markdown, no explanation) in this exact format:\n"
        "{\n"
        f'  "summary": "A concise 2-3 sentence summary of the session about {skill}",\n'
        '  "key_points": ["point 1", "point 2", "point 3"],\n'
        '  "important_concepts": [\n'
        '    {"concept": "Concept Name", "explanation": "Brief explanation"}\n'
        "  ],\n"
        '  "code_snippets": [\n'
        '    {"description": "What this code does", "language": "python", "code": "print(\'hello\')"}\n'
        "  ],\n"
        '  "quiz_questions": [\n'
        '    {"question": "Question text?", "options": ["A", "B", "C", "D"], "correct_index": 0, "explanation": "Why this answer is correct"}\n'
        "  ],\n"
        '  "timestamped_sections": [\n'
        '    {"timestamp": "00:00", "topic": "Introduction", "summary": "Brief summary of this section"}\n'
        "  ]\n"
        "}\n\n"
        "Guidelines:\n"
        "- Include 3-5 key points\n"
        "- Include 2-4 important concepts\n"
        "- Include 1-3 code snippets if relevant code was discussed\n"
        "- Include 3-5 quiz questions with explanations\n"
        "- Include 3-6 timestamped sections covering the main topics\n"
        "- Use the actual timestamps from the transcript"
    )

    try:
        response = model.generate_content(
            prompt,
            generation_config={"temperature": 0.3, "max_output_tokens": 4096},
        )

        text = response.text.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        result = json.loads(text)

        for key in ("summary", "key_points", "important_concepts", "quiz_questions", "timestamped_sections"):
            if key not in result:
                result[key] = [] if key != "summary" else ""

        return result

    except Exception as e:
        logger.error(f"Notes generation failed: {e}")
        return None


async def generate_session_notes(ls) -> Optional[dict]:
    """Run the full notes pipeline for a LiveSession: GridFS → transcript → notes.

    Returns the structured notes dict, or None if AI generation is unavailable
    (e.g. no Gemini API key configured).
    """
    if not ls.recording_file_id:
        raise ValueError("No recording available for this session")

    data, content_type = await _fetch_recording_from_gridfs(ls.recording_file_id)
    transcript = await _transcribe_audio(data, mime_type=content_type)
    if not transcript:
        return None

    return await _generate_structured_notes(transcript, ls.skill)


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

    pdf.set_font("Helvetica", "B", 14)
    pdf.set_text_color(51, 51, 51)
    pdf.cell(0, 10, f"Skill: {_pdf_safe(skill)}", ln=True)

    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(130, 130, 130)
    from datetime import datetime
    pdf.cell(0, 6, f"Generated on {datetime.utcnow().strftime('%B %d, %Y at %I:%M %p')}", ln=True)
    pdf.ln(4)

    def section_heading(title):
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(255, 127, 80)
        pdf.cell(0, 8, title, ln=True)
        pdf.set_draw_color(255, 127, 80)
        pdf.line(10, pdf.get_y(), 200, pdf.get_y())
        pdf.ln(3)

    def body_text(text):
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(51, 51, 51)
        pdf.multi_cell(0, 5, _pdf_safe(text))
        pdf.ln(2)

    if notes.get("summary"):
        section_heading("Summary")
        body_text(notes["summary"])

    if notes.get("key_points"):
        section_heading("Key Points")
        for i, point in enumerate(notes["key_points"], 1):
            pdf.set_font("Helvetica", "", 10)
            pdf.set_text_color(51, 51, 51)
            pdf.cell(8, 5, f"{i}.")
            pdf.multi_cell(0, 5, _pdf_safe(point))
            pdf.ln(1)
        pdf.ln(2)

    if notes.get("important_concepts"):
        section_heading("Important Concepts")
        for concept in notes["important_concepts"]:
            if isinstance(concept, dict):
                pdf.set_font("Helvetica", "B", 10)
                pdf.set_text_color(51, 51, 51)
                pdf.cell(0, 5, _pdf_safe(concept.get("concept", "")), ln=True)
                pdf.set_font("Helvetica", "", 10)
                pdf.set_text_color(100, 100, 100)
                pdf.set_x(18)
                pdf.multi_cell(0, 5, _pdf_safe(concept.get("explanation", "")))
                pdf.ln(2)
            else:
                body_text(str(concept))

    if notes.get("code_snippets"):
        section_heading("Code Snippets")
        for snippet in notes["code_snippets"]:
            if isinstance(snippet, dict):
                pdf.set_font("Helvetica", "B", 10)
                pdf.set_text_color(51, 51, 51)
                pdf.cell(0, 5, _pdf_safe(snippet.get("description", "")), ln=True)
                pdf.set_font("Courier", "", 9)
                pdf.set_fill_color(245, 245, 245)
                pdf.set_text_color(51, 51, 51)
                pdf.set_x(14)
                pdf.multi_cell(0, 5, _pdf_safe(snippet.get("code", "")), fill=True)
                pdf.ln(3)

    if notes.get("quiz_questions"):
        section_heading("Quiz Questions")
        for i, q in enumerate(notes["quiz_questions"], 1):
            if isinstance(q, dict):
                pdf.set_font("Helvetica", "B", 10)
                pdf.set_text_color(51, 51, 51)
                pdf.multi_cell(0, 5, f"Q{i}. {_pdf_safe(q.get('question', ''))}")
                pdf.ln(1)
                for j, opt in enumerate(q.get("options", [])):
                    pdf.set_font("Helvetica", "", 10)
                    pdf.set_x(18)
                    pdf.cell(0, 5, f"  {chr(65 + j)}. {_pdf_safe(opt)}", ln=True)
                correct = q.get("correct_index", 0)
                if isinstance(correct, int) and 0 <= correct < len(q.get("options", [])):
                    pdf.set_font("Helvetica", "I", 9)
                    pdf.set_text_color(34, 197, 94)
                    pdf.set_x(18)
                    pdf.cell(0, 5, f"Correct answer: {chr(65 + correct)}", ln=True)
                if q.get("explanation"):
                    pdf.set_font("Helvetica", "I", 9)
                    pdf.set_text_color(100, 100, 100)
                    pdf.set_x(18)
                    pdf.multi_cell(0, 5, f"Explanation: {_pdf_safe(q['explanation'])}")
                pdf.ln(3)

    if notes.get("transcript"):
        pdf.add_page()
        section_heading("Transcript")
        for entry in notes["transcript"]:
            if isinstance(entry, dict):
                ts = entry.get("timestamp", "")
                speaker = entry.get("speaker", "Speaker")
                text = entry.get("text", "")
                pdf.set_font("Helvetica", "B", 9)
                pdf.set_text_color(130, 130, 130)
                pdf.cell(0, 5, f"[{_pdf_safe(ts)}] {_pdf_safe(speaker)}:", ln=True)
                pdf.set_font("Helvetica", "", 9)
                pdf.set_text_color(51, 51, 51)
                pdf.set_x(14)
                pdf.multi_cell(0, 5, _pdf_safe(text))
                pdf.ln(1)

    return bytes(pdf.output())
