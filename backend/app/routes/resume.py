import hashlib
import os
import secrets
import traceback
import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query, status

from app.models.user import User
from app.core.security import get_current_user
from app.core.gemini import generate_with_fallback
from app.services.matching import invalidate_matches_for_candidate
from app.services import resume_analysis as resume_service

logger = logging.getLogger(__name__)

router = APIRouter()

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "uploads")
RESUME_DIR = os.path.join(UPLOAD_DIR, "resumes")
os.makedirs(RESUME_DIR, exist_ok=True)

ALLOWED_RESUME = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
MAX_RESUME = 5 * 1024 * 1024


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


def _file_hash(filepath: str) -> str:
    digest = hashlib.sha256()
    with open(filepath, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_path(resume_url: str | None) -> str:
    return os.path.join(UPLOAD_DIR, (resume_url or "").lstrip("/api/uploads/"))


def _analysis_response(analysis: dict, analyzed_at: datetime, cached: bool = False) -> dict:
    return {
        "analysis": analysis,
        "analyzed_at": analyzed_at.isoformat() if isinstance(analyzed_at, datetime) else analyzed_at,
        "cached": cached,
    }


def _raise_extraction_error(extract_error: str | None):
    if extract_error == "scanned":
        raise HTTPException(
            status_code=400,
            detail="This appears to be a scanned/image-based PDF with no selectable text. "
                   "Please upload a text-based PDF or a DOCX file instead.",
        )
    if extract_error == "legacy_doc":
        raise HTTPException(
            status_code=400,
            detail="Legacy .doc format is not supported. Please open the file in Word or "
                   "Google Docs and re-save it as .docx, then upload again.",
        )
    if extract_error == "empty":
        raise HTTPException(
            status_code=400,
            detail="The file appears to be empty or contains no readable text. "
                   "Please check the file and try again.",
        )
    if extract_error and extract_error.startswith(("PDF read error", "DOCX read error")):
        raise HTTPException(
            status_code=400,
            detail=f"Failed to read the resume file: {extract_error.split(': ', 1)[-1]}. "
                   "The file may be corrupted — please re-upload.",
        )
    raise HTTPException(
        status_code=400,
        detail="Could not extract text from the resume file. "
               "Please ensure the file is not corrupted and try again.",
    )


async def _fresh_user(user: User) -> User:
    current = await User.get(user.id)
    return current or user


async def _clear_derived_state(user: User) -> None:
    await resume_service.clear_resume_derived_caches(user)
    await invalidate_matches_for_candidate(str(user.id))


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_resume(
    resume: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    if resume.content_type not in ALLOWED_RESUME:
        raise HTTPException(status_code=400, detail="Only PDF and DOCX files are accepted")

    original_filename = resume.filename or "resume"
    ext = original_filename.rsplit(".", 1)[-1].lower() if "." in original_filename else "pdf"
    if ext == "doc":
        raise HTTPException(status_code=400, detail="Legacy .doc format is not supported. Please save your file as .docx and try again.")
    if ext not in ("pdf", "docx"):
        raise HTTPException(status_code=400, detail="Only PDF and DOCX files are accepted")

    async with resume_service.resume_lock(user.id):
        current = await _fresh_user(user)
        filename = f"{secrets.token_urlsafe(24)}.{ext}"
        filepath = os.path.join(RESUME_DIR, filename)
        digest = hashlib.sha256()
        size = 0
        with open(filepath, "wb") as f:
            while chunk := await resume.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_RESUME:
                    f.close()
                    os.remove(filepath)
                    raise HTTPException(status_code=400, detail="Resume exceeds 5 MB limit")
                digest.update(chunk)
                f.write(chunk)

        old_url = current.resume_url
        current.resume_url = f"/api/uploads/resumes/{filename}"
        current.resume_id = str(uuid.uuid4())
        current.resume_filename = original_filename
        current.resume_content_hash = digest.hexdigest()
        current.resume_analysis = None
        current.resume_analysis_updated_at = None
        current.updated_at = datetime.utcnow()
        await _clear_derived_state(current)
        await current.save()
        _delete_file(old_url)

        return {
            "resume_url": current.resume_url,
            "resume_id": current.resume_id,
            "resume_content_hash": current.resume_content_hash,
        }


@router.delete("")
async def remove_resume(user: User = Depends(get_current_user)):
    async with resume_service.resume_lock(user.id):
        current = await _fresh_user(user)
        old_url = current.resume_url
        current.resume_url = None
        current.resume_id = None
        current.resume_filename = None
        current.resume_content_hash = None
        current.resume_analysis = None
        current.resume_analysis_updated_at = None
        current.updated_at = datetime.utcnow()
        await _clear_derived_state(current)
        await current.save()
        _delete_file(old_url)
        return {"message": "Resume removed"}


@router.post("/analyze")
async def analyze_resume(
    force: bool = Query(False),
    user: User = Depends(get_current_user),
):
    async with resume_service.resume_lock(user.id):
        current = await _fresh_user(user)
        if not current.resume_url:
            raise HTTPException(status_code=400, detail="No resume uploaded")

        cached_user_analysis = resume_service.current_analysis_for_user(current)
        if (
            not force
            and cached_user_analysis
            and current.resume_analysis_updated_at
        ):
            return _analysis_response(cached_user_analysis, current.resume_analysis_updated_at, True)

        filepath = _file_path(current.resume_url)
        if not os.path.exists(filepath):
            raise HTTPException(status_code=404, detail="Resume file not found on server")

        content_hash = _file_hash(filepath)
        if current.resume_content_hash != content_hash:
            current.resume_content_hash = content_hash
            current.resume_analysis = None
            current.resume_analysis_updated_at = None
            await _clear_derived_state(current)

        resume_text, extract_error = _extract_resume_text(filepath)
        if not resume_text.strip():
            _raise_extraction_error(extract_error)

        stored_analysis = await resume_service.find_analysis_by_hash(current.id, content_hash)
        if stored_analysis and not force:
            analysis = resume_service.attach_resume_identity(
                stored_analysis.analysis,
                resume_id=stored_analysis.resume_id,
                content_hash=content_hash,
                resume_url=current.resume_url or "",
                resume_filename=current.resume_filename or "",
            )
            current.resume_id = stored_analysis.resume_id
            current.resume_content_hash = content_hash
            current.resume_analysis = analysis
            current.resume_analysis_updated_at = stored_analysis.updated_at
            current.updated_at = datetime.utcnow()
            await current.save()
            return _analysis_response(analysis, stored_analysis.updated_at, True)

        analysis = await resume_service.build_analysis(resume_text, current.resume_filename or "")
        stored = await resume_service.upsert_analysis(
            user_id=current.id,
            resume_id=current.resume_id or str(uuid.uuid4()),
            content_hash=content_hash,
            resume_filename=current.resume_filename or "",
            resume_url=current.resume_url or "",
            extracted_text=resume_text,
            analysis=analysis,
        )
        analysis = resume_service.attach_resume_identity(
            analysis,
            resume_id=stored.resume_id,
            content_hash=content_hash,
            resume_url=current.resume_url or "",
            resume_filename=current.resume_filename or "",
        )
        current.resume_id = stored.resume_id
        current.resume_content_hash = content_hash
        current.resume_analysis = analysis
        current.resume_analysis_updated_at = stored.updated_at
        current.updated_at = datetime.utcnow()
        await current.save()
        return _analysis_response(analysis, stored.updated_at, False)
