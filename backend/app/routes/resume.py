import os
import secrets
import json
import traceback
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query, status

from app.models.user import User
from app.core.security import get_current_user
from app.core.gemini import get_gemini_client

logger = logging.getLogger(__name__)

router = APIRouter()

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "uploads")
RESUME_DIR = os.path.join(UPLOAD_DIR, "resumes")
os.makedirs(RESUME_DIR, exist_ok=True)

ALLOWED_RESUME = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
MAX_RESUME = 5 * 1024 * 1024  # 5 MB


def _delete_file(url: str | None):
    if not url:
        return
    path = os.path.join(UPLOAD_DIR, url.lstrip("/api/uploads/"))
    if os.path.exists(path):
        os.remove(path)


def _extract_text_pdf(filepath: str) -> tuple[str, str | None]:
    """Extract text from PDF. Returns (text, error_or_none)."""
    try:
        import pdfplumber
        text_parts = []
        page_count = 0
        with pdfplumber.open(filepath) as pdf:
            page_count = len(pdf.pages)
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    text_parts.append(t)
        text = "\n".join(text_parts)
        if not text.strip():
            if page_count > 0:
                return "", "scanned"
            return "", "empty"
        return text, None
    except Exception as e:
        logger.error("pdfplumber extraction failed for %s: %s", filepath, e)
        traceback.print_exc()
        return "", f"PDF read error: {e}"


def _extract_text_docx(filepath: str) -> tuple[str, str | None]:
    """Extract text from DOCX. Returns (text, error_or_none)."""
    try:
        from docx import Document
        doc = Document(filepath)
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        if not text.strip():
            return "", "empty"
        return text, None
    except Exception as e:
        logger.error("python-docx extraction failed for %s: %s", filepath, e)
        traceback.print_exc()
        return "", f"DOCX read error: {e}"


def _extract_resume_text(filepath: str) -> tuple[str, str | None]:
    ext = filepath.rsplit(".", 1)[-1].lower()
    if ext == "pdf":
        return _extract_text_pdf(filepath)
    elif ext == "docx":
        return _extract_text_docx(filepath)
    elif ext == "doc":
        return "", "legacy_doc"
    return "", "unknown_format"


ANALYSIS_PROMPT = """You are a career and skills analyst. Analyze the following resume text and provide a JSON response.

Resume text:
---
{resume_text}
---

Respond with ONLY valid JSON (no markdown, no explanation) in this exact format:
{{
  "resume_skills": ["skill1", "skill2", ...],
  "skill_gaps": ["gap1", "gap2", ...],
  "recommended_skills_to_learn": [
    {{"skill": "Skill Name", "reason": "Brief reason why this skill is valuable"}},
    ...
  ],
  "summary": "A 2-3 sentence professional summary of what this resume conveys and the candidate's apparent focus area.",
  "resume_feedback": {{
    "strengths": ["Strength 1", "Strength 2", ...],
    "weaknesses": ["Weakness 1", "Weakness 2", ...],
    "formatting_suggestions": ["Suggestion 1", "Suggestion 2", ...],
    "missing_sections": ["Missing section 1", "Missing section 2", ...],
    "improvement_tips": ["Tip 1", "Tip 2", ...]
  }}
}}

Guidelines:
- resume_skills: Extract ALL technical skills, tools, frameworks, programming languages, and methodologies mentioned.
- skill_gaps: Identify 3-6 skills that are currently in high demand in the tech industry but are missing from this resume.
- recommended_skills_to_learn: Suggest 4-8 skills with brief reasons, prioritized by market relevance.
- summary: Professional, constructive tone. Focus on the candidate's strengths and potential growth areas.
- resume_feedback.strengths: 3-5 specific strengths visible in this resume (e.g. strong project descriptions, relevant certifications, clear career progression).
- resume_feedback.weaknesses: 3-5 specific weaknesses or areas that need work (e.g. vague bullet points, no quantifiable results, outdated skills emphasized).
- resume_feedback.formatting_suggestions: 3-5 actionable formatting/layout suggestions (e.g. "Use consistent date formatting", "Limit resume to 1-2 pages", "Use bullet points instead of paragraphs").
- resume_feedback.missing_sections: List any commonly expected sections that are absent (e.g. "No projects section", "No measurable achievements", "No professional summary", "No certifications section").
- resume_feedback.improvement_tips: 5-8 specific, actionable tips the user can apply to improve their resume (e.g. "Add quantifiable results to work experience bullets", "Tailor your summary to your target role", "Include links to GitHub/portfolio projects").
"""


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_resume(
    resume: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    if resume.content_type not in ALLOWED_RESUME:
        raise HTTPException(status_code=400, detail="Only PDF and DOCX files are accepted")

    ext = resume.filename.rsplit(".", 1)[-1].lower() if "." in resume.filename else "pdf"
    if ext == "doc":
        raise HTTPException(status_code=400, detail="Legacy .doc format is not supported. Please save your file as .docx and try again.")
    if ext not in ("pdf", "docx"):
        raise HTTPException(status_code=400, detail="Only PDF and DOCX files are accepted")

    filename = f"{secrets.token_urlsafe(24)}.{ext}"
    filepath = os.path.join(RESUME_DIR, filename)

    size = 0
    with open(filepath, "wb") as f:
        while chunk := await resume.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_RESUME:
                os.remove(filepath)
                raise HTTPException(status_code=400, detail="Resume exceeds 5 MB limit")
            f.write(chunk)

    _delete_file(user.resume_url)
    user.resume_url = f"/api/uploads/resumes/{filename}"
    user.resume_analysis = None
    user.resume_analysis_updated_at = None
    user.updated_at = datetime.utcnow()
    await user.save()

    return {"resume_url": user.resume_url}


@router.delete("")
async def remove_resume(user: User = Depends(get_current_user)):
    _delete_file(user.resume_url)
    user.resume_url = None
    user.resume_analysis = None
    user.resume_analysis_updated_at = None
    user.updated_at = datetime.utcnow()
    await user.save()
    return {"message": "Resume removed"}


@router.post("/analyze")
async def analyze_resume(
    force: bool = Query(False),
    user: User = Depends(get_current_user),
):
    if not user.resume_url:
        raise HTTPException(status_code=400, detail="No resume uploaded")

    if not force and user.resume_analysis and user.resume_analysis_updated_at:
        return {
            "analysis": user.resume_analysis,
            "analyzed_at": user.resume_analysis_updated_at.isoformat(),
        }

    filepath = os.path.join(UPLOAD_DIR, user.resume_url.lstrip("/api/uploads/"))
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="Resume file not found on server")

    resume_text, extract_error = _extract_resume_text(filepath)

    if not resume_text.strip():
        if extract_error == "scanned":
            raise HTTPException(
                status_code=400,
                detail="This appears to be a scanned/image-based PDF with no selectable text. "
                       "Please upload a text-based PDF or a DOCX file instead.",
            )
        elif extract_error == "legacy_doc":
            raise HTTPException(
                status_code=400,
                detail="Legacy .doc format is not supported. Please open the file in Word or "
                       "Google Docs and re-save it as .docx, then upload again.",
            )
        elif extract_error == "empty":
            raise HTTPException(
                status_code=400,
                detail="The file appears to be empty or contains no readable text. "
                       "Please check the file and try again.",
            )
        elif extract_error and extract_error.startswith(("PDF read error", "DOCX read error")):
            raise HTTPException(
                status_code=400,
                detail=f"Failed to read the resume file: {extract_error.split(': ', 1)[-1]}. "
                       "The file may be corrupted — please re-upload.",
            )
        else:
            raise HTTPException(
                status_code=400,
                detail="Could not extract text from the resume file. "
                       "Please ensure the file is not corrupted and try again.",
            )

    try:
        model = get_gemini_client()
        if not model:
            raise HTTPException(status_code=503, detail="AI analysis is currently unavailable — Gemini API key is not configured")
        response = model.generate_content(ANALYSIS_PROMPT.format(resume_text=resume_text[:15000]))
        raw = response.text.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1] if "\n" in raw else raw[3:]
            if raw.endswith("```"):
                raw = raw[:-3]
            raw = raw.strip()
        analysis = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Could not parse analysis result — please try again")
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Analysis failed — please try again later")

    user.resume_analysis = analysis
    user.resume_analysis_updated_at = datetime.utcnow()
    user.updated_at = datetime.utcnow()
    await user.save()

    return {"analysis": analysis, "analyzed_at": user.resume_analysis_updated_at.isoformat()}
