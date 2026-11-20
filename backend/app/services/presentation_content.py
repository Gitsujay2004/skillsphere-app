"""Extract educational content from presentations uploaded to a live session.

Screen snapshots are useful, but they can miss slides when a teacher scrolls
quickly or when a slide is only visible for a few seconds.  When the original
PPTX/PDF is available we use it as the primary, ordered source of content.
"""

from __future__ import annotations

import io
import logging
from typing import Any

logger = logging.getLogger(__name__)

PPTX_EXTENSIONS = {".pptx"}
PDF_EXTENSIONS = {".pdf"}
MAX_PRESENTATION_BYTES = 25 * 1024 * 1024
MAX_SLIDES = 400
MAX_TEXT_CHARS_PER_SLIDE = 12000


class PresentationExtractionError(ValueError):
    """Raised when a presentation cannot be read or has no usable text."""


def presentation_kind(filename: str) -> str:
    name = (filename or "").strip().lower()
    if name.endswith(".pptx"):
        return "pptx"
    if name.endswith(".pdf"):
        return "pdf"
    if name.endswith(".ppt"):
        raise PresentationExtractionError(
            "Legacy .ppt files are not supported. Please upload .pptx or .pdf."
        )
    raise PresentationExtractionError("Only .pptx and .pdf presentations are supported.")


def _clean_lines(values: Any) -> list[str]:
    lines: list[str] = []
    if not isinstance(values, (list, tuple)):
        return lines
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        if lines and lines[-1] == text:
            continue
        lines.append(text[:2000])
    return lines


def _table_to_lines(table: Any) -> list[str]:
    if not isinstance(table, list):
        return []
    lines: list[str] = []
    for row in table:
        if isinstance(row, (list, tuple)):
            lines.append(" | ".join(str(cell or "").strip() for cell in row))
        elif str(row or "").strip():
            lines.append(str(row).strip())
    return lines


def _shape_texts(shape: Any) -> tuple[list[str], list[list[list[str]]]]:
    """Return (paragraphs, tables) from a python-pptx shape, recursively."""
    paragraphs: list[str] = []
    tables: list[list[list[str]]] = []

    if getattr(shape, "shape_type", None) == 6 and hasattr(shape, "shapes"):
        for child in shape.shapes:
            child_paras, child_tables = _shape_texts(child)
            paragraphs.extend(child_paras)
            tables.extend(child_tables)
        return paragraphs, tables

    if getattr(shape, "has_table", False):
        try:
            for row in shape.table.rows:
                tables.append([
                    str(cell.text or "").strip()
                    for cell in row.cells
                ])
        except Exception as exc:
            logger.debug("[presentation] could not read table: %s", exc)
        return paragraphs, tables

    if not getattr(shape, "has_text_frame", False):
        return paragraphs, tables

    for paragraph in shape.text_frame.paragraphs:
        text = "".join(run.text or "" for run in paragraph.runs).strip()
        if not text and getattr(paragraph, "text", None):
            text = str(paragraph.text).strip()
        if text:
            paragraphs.append(text)
    return paragraphs, tables


def _extract_pptx(data: bytes) -> dict:
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise PresentationExtractionError(
            "python-pptx is not installed on the server; PPTX extraction is unavailable."
        ) from exc

    try:
        deck = Presentation(io.BytesIO(data))
    except Exception as exc:
        raise PresentationExtractionError(f"Could not open PPTX presentation: {exc}") from exc

    slides: list[dict] = []
    warnings: list[str] = []
    for index, slide in enumerate(deck.slides, start=1):
        if index > MAX_SLIDES:
            warnings.append(f"Only the first {MAX_SLIDES} slides were extracted.")
            break

        title = ""
        title_shape = getattr(slide, "shapes", None) and getattr(slide.shapes, "title", None)
        if title_shape is not None:
            try:
                title = str(title_shape.text or "").strip()
            except Exception:
                title = ""

        ordered_shapes = []
        for shape in getattr(slide, "shapes", []) or []:
            try:
                top = int(getattr(shape, "top", 0) or 0)
                left = int(getattr(shape, "left", 0) or 0)
            except Exception:
                top = left = 0
            ordered_shapes.append((top, left, shape))
        ordered_shapes.sort(key=lambda item: (item[0], item[1]))

        paragraphs: list[str] = []
        tables: list[list[list[str]]] = []
        for _, _, shape in ordered_shapes:
            shape_paras, shape_tables = _shape_texts(shape)
            for text in shape_paras:
                if title and text == title:
                    continue
                paragraphs.append(text)
            tables.extend(shape_tables)

        if not title and paragraphs:
            title = paragraphs[0]
            paragraphs = paragraphs[1:]

        speaker_notes = ""
        try:
            if slide.has_notes_slide:
                speaker_notes = str(slide.notes_slide.notes_text_frame.text or "").strip()
        except Exception:
            speaker_notes = ""

        table_lines = [line for table in tables for line in _table_to_lines(table)]
        body = "\n".join([title] + paragraphs + table_lines)[:MAX_TEXT_CHARS_PER_SLIDE]

        slides.append({
            "slide_number": index,
            "title": title,
            "bullets": _clean_lines(paragraphs),
            "tables": tables,
            "speaker_notes": speaker_notes[:MAX_TEXT_CHARS_PER_SLIDE],
            "text": body,
        })

    return {"kind": "pptx", "slide_count": len(slides), "slides": slides, "warnings": warnings}


def _extract_pdf(data: bytes) -> dict:
    try:
        import fitz
    except ImportError as exc:
        raise PresentationExtractionError(
            "PyMuPDF is not installed on the server; PDF extraction is unavailable."
        ) from exc

    try:
        document = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PresentationExtractionError(f"Could not open PDF presentation: {exc}") from exc

    slides: list[dict] = []
    warnings: list[str] = []
    try:
        for index in range(document.page_count):
            if index + 1 > MAX_SLIDES:
                warnings.append(f"Only the first {MAX_SLIDES} pages were extracted.")
                break
            page = document.load_page(index)
            raw_text = page.get_text("text") or ""
            lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
            title = lines[0][:300] if lines else f"Page {index + 1}"
            slides.append({
                "slide_number": index + 1,
                "title": title,
                "bullets": _clean_lines(lines[1:] if len(lines) > 1 else lines),
                "tables": [],
                "speaker_notes": "",
                "text": raw_text[:MAX_TEXT_CHARS_PER_SLIDE],
            })
    finally:
        try:
            document.close()
        except Exception:
            pass

    return {"kind": "pdf", "slide_count": len(slides), "slides": slides, "warnings": warnings}


def extract_presentation_content(filename: str, data: bytes) -> dict:
    """Extract ordered slides/pages from a PPTX or PDF presentation.

    Returns a dict with ``kind``, ``slide_count``, ``slides`` and ``warnings``.
    Raises :class:`PresentationExtractionError` for invalid/empty input.
    """
    if not data:
        raise PresentationExtractionError("The uploaded presentation is empty.")
    if len(data) > MAX_PRESENTATION_BYTES:
        raise PresentationExtractionError(
            f"Presentation exceeds the {MAX_PRESENTATION_BYTES // (1024 * 1024)} MB limit."
        )

    kind = presentation_kind(filename)
    result = _extract_pptx(data) if kind == "pptx" else _extract_pdf(data)
    result["filename"] = (filename or "").split("/")[-1].split("\\")[-1][:200]

    has_text = any(
        slide.get("text") or slide.get("bullets") or slide.get("tables")
        for slide in result["slides"]
    )
    if not has_text:
        raise PresentationExtractionError(
            "No readable text was found in the presentation. "
            "Slides saved only as images will be read from screen snapshots instead."
        )
    return result


def _is_code_like(text: str) -> bool:
    value = str(text or "").strip()
    if not value:
        return False
    if value.startswith(("def ", "class ", "import ", "from ", "return ", "#", "//")):
        return True
    if "=" in value and ("(" in value or "[" in value or "{" in value):
        return True
    return value.endswith("()")


def presentation_to_timeline_items(extraction: dict) -> list[dict]:
    """Convert extracted slides into the notes pipeline's timeline shape."""
    items: list[dict] = []
    for slide in extraction.get("slides") or []:
        if not isinstance(slide, dict):
            continue
        number = slide.get("slide_number")
        title = str(slide.get("title") or "").strip() or f"Slide {number}"
        bullets = _clean_lines(slide.get("bullets"))
        tables = slide.get("tables") or []
        table_lines = [line for table in tables for line in _table_to_lines(table)]
        notes = _clean_lines([slide.get("speaker_notes")]) if slide.get("speaker_notes") else []
        all_lines = bullets + table_lines + notes
        code_lines = [line for line in all_lines if _is_code_like(line)]
        text_lines = [line for line in all_lines if not _is_code_like(line)]
        items.append({
            "t_ms": 0,
            "source": "presentation",
            "text": "\n".join([title] + text_lines + code_lines),
            "title": f"Slide {number}: {title}",
            "slide_number": number,
            "bullets": text_lines,
            "code": code_lines,
            "formulas": [],
            "diagram": "",
            "handwriting": "",
        })
    return items


def presentation_to_slide_notes(extraction: dict) -> list[dict]:
    """Convert extracted slides into the PDF renderer's ``slide_notes`` shape."""
    notes: list[dict] = []
    for slide in extraction.get("slides") or []:
        if not isinstance(slide, dict):
            continue
        number = slide.get("slide_number")
        title = str(slide.get("title") or "").strip() or f"Slide {number}"
        bullets = _clean_lines(slide.get("bullets"))
        for table in slide.get("tables") or []:
            bullets.extend(_table_to_lines(table))
        code_lines = [line for line in bullets if _is_code_like(line)]
        text_lines = [line for line in bullets if not _is_code_like(line)]
        notes.append({
            "slide_number": number,
            "title": f"Slide {number}: {title}",
            "timestamp": "",
            "notes": text_lines,
            "bullets": text_lines,
            "code": code_lines,
        })
    return notes
