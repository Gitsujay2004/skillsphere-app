import os
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, status
from typing import Optional

from app.models.user import User, TeachingSkill, CertificateEntry
from app.core.security import get_current_user

router = APIRouter()

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "uploads")
VIDEO_DIR = os.path.join(UPLOAD_DIR, "videos")
CERT_DIR = os.path.join(UPLOAD_DIR, "certificates")

ALLOWED_VIDEO = {"video/mp4", "video/webm", "video/ogg", "video/quicktime"}
ALLOWED_CERT = {"application/pdf", "image/png", "image/jpeg", "image/webp"}
MAX_VIDEO = 50 * 1024 * 1024   # 50 MB
MAX_CERT = 10 * 1024 * 1024    # 10 MB


async def _save_upload(file: UploadFile, target_dir: str, allowed: set, max_size: int) -> str:
    if file.content_type not in allowed:
        raise HTTPException(status_code=400, detail=f"File type {file.content_type} not allowed")

    ext = file.filename.rsplit(".", 1)[-1] if "." in file.filename else "bin"
    filename = f"{secrets.token_urlsafe(24)}.{ext}"
    filepath = os.path.join(target_dir, filename)

    size = 0
    with open(filepath, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > max_size:
                os.remove(filepath)
                raise HTTPException(status_code=400, detail=f"File exceeds {max_size // (1024*1024)} MB limit")
            f.write(chunk)

    prefix = "videos" if target_dir == VIDEO_DIR else "certificates"
    return f"/api/uploads/{prefix}/{filename}"


def _delete_file(url: Optional[str]):
    if not url:
        return
    path = os.path.join(UPLOAD_DIR, url.lstrip("/api/uploads/"))
    if os.path.exists(path):
        os.remove(path)


def _serialize_skill(s: TeachingSkill) -> dict:
    return {
        "skill_name": s.skill_name,
        "demo_video_url": s.demo_video_url,
        "certificates": [
            {"url": c.url, "title": c.title, "uploaded_at": c.uploaded_at.isoformat()}
            for c in s.certificates
        ],
        "experience_certificates": [
            {"url": c.url, "title": c.title, "uploaded_at": c.uploaded_at.isoformat()}
            for c in s.experience_certificates
        ],
        "rating_avg": s.rating_avg,
        "sessions_taught": s.sessions_taught,
        "video_quality_score": s.video_quality_score,
        "created_at": s.created_at.isoformat(),
    }


@router.get("")
async def get_skills(user: User = Depends(get_current_user)):
    return {
        "skills_teaching": [_serialize_skill(s) for s in user.skills_teaching],
        "skills_learning": user.skills_learning,
    }


@router.post("/teach", status_code=status.HTTP_201_CREATED)
async def add_teaching_skill(
    skill_name: str = Form(...),
    demo_video: UploadFile = File(...),
    certificates: list[UploadFile] = File(default=[]),
    experience_certificates: list[UploadFile] = File(default=[]),
    user: User = Depends(get_current_user),
):
    if not demo_video:
        raise HTTPException(status_code=400, detail="Demo video is required")

    for s in user.skills_teaching:
        if s.skill_name.lower() == skill_name.lower():
            raise HTTPException(status_code=400, detail="Skill already exists in your teaching list")

    video_url = await _save_upload(demo_video, VIDEO_DIR, ALLOWED_VIDEO, MAX_VIDEO)

    cert_entries = []
    for f in certificates:
        if f and f.filename:
            url = await _save_upload(f, CERT_DIR, ALLOWED_CERT, MAX_CERT)
            cert_entries.append(CertificateEntry(url=url, title=f.filename))

    exp_cert_entries = []
    for f in experience_certificates:
        if f and f.filename:
            url = await _save_upload(f, CERT_DIR, ALLOWED_CERT, MAX_CERT)
            exp_cert_entries.append(CertificateEntry(url=url, title=f.filename))

    skill = TeachingSkill(
        skill_name=skill_name,
        demo_video_url=video_url,
        certificates=cert_entries,
        experience_certificates=exp_cert_entries,
    )
    user.skills_teaching.append(skill)
    user.updated_at = datetime.utcnow()
    await user.save()

    return _serialize_skill(skill)


@router.put("/teach/{skill_name}")
async def update_teaching_skill(
    skill_name: str,
    demo_video: Optional[UploadFile] = File(None),
    certificates: list[UploadFile] = File(default=[]),
    experience_certificates: list[UploadFile] = File(default=[]),
    remove_certificates: str = Form(""),
    remove_experience_certificates: str = Form(""),
    user: User = Depends(get_current_user),
):
    idx = None
    for i, s in enumerate(user.skills_teaching):
        if s.skill_name.lower() == skill_name.lower():
            idx = i
            break

    if idx is None:
        raise HTTPException(status_code=404, detail="Skill not found")

    skill = user.skills_teaching[idx]

    if demo_video and demo_video.filename:
        _delete_file(skill.demo_video_url)
        skill.demo_video_url = await _save_upload(demo_video, VIDEO_DIR, ALLOWED_VIDEO, MAX_VIDEO)

    # Remove selected certificates by index
    if remove_certificates:
        indices = sorted([int(x) for x in remove_certificates.split(",") if x.strip().isdigit()], reverse=True)
        for i in indices:
            if 0 <= i < len(skill.certificates):
                _delete_file(skill.certificates[i].url)
                skill.certificates.pop(i)

    # Remove selected experience certificates by index
    if remove_experience_certificates:
        indices = sorted([int(x) for x in remove_experience_certificates.split(",") if x.strip().isdigit()], reverse=True)
        for i in indices:
            if 0 <= i < len(skill.experience_certificates):
                _delete_file(skill.experience_certificates[i].url)
                skill.experience_certificates.pop(i)

    # Add new certificates
    for f in certificates:
        if f and f.filename:
            url = await _save_upload(f, CERT_DIR, ALLOWED_CERT, MAX_CERT)
            skill.certificates.append(CertificateEntry(url=url, title=f.filename))

    # Add new experience certificates
    for f in experience_certificates:
        if f and f.filename:
            url = await _save_upload(f, CERT_DIR, ALLOWED_CERT, MAX_CERT)
            skill.experience_certificates.append(CertificateEntry(url=url, title=f.filename))

    user.updated_at = datetime.utcnow()
    await user.save()

    return _serialize_skill(skill)


@router.delete("/teach/{skill_name}")
async def remove_teaching_skill(skill_name: str, user: User = Depends(get_current_user)):
    idx = None
    for i, s in enumerate(user.skills_teaching):
        if s.skill_name.lower() == skill_name.lower():
            idx = i
            break

    if idx is None:
        raise HTTPException(status_code=404, detail="Skill not found")

    skill = user.skills_teaching[idx]

    # Delete all associated files
    _delete_file(skill.demo_video_url)
    for c in skill.certificates:
        _delete_file(c.url)
    for c in skill.experience_certificates:
        _delete_file(c.url)

    user.skills_teaching.pop(idx)
    user.updated_at = datetime.utcnow()
    await user.save()

    return {"message": f"Skill '{skill_name}' removed"}


@router.post("/learn", status_code=status.HTTP_201_CREATED)
async def add_learning_skill(
    skill_name: str = Form(...),
    user: User = Depends(get_current_user),
):
    name = skill_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Skill name cannot be empty")

    if name.lower() in [s.lower() for s in user.skills_learning]:
        raise HTTPException(status_code=400, detail="Skill already in your learning list")

    user.skills_learning.append(name)
    user.updated_at = datetime.utcnow()
    await user.save()

    return {"skills_learning": user.skills_learning}


@router.delete("/learn/{skill_name}")
async def remove_learning_skill(skill_name: str, user: User = Depends(get_current_user)):
    original_len = len(user.skills_learning)
    user.skills_learning = [s for s in user.skills_learning if s.lower() != skill_name.lower()]

    if len(user.skills_learning) == original_len:
        raise HTTPException(status_code=404, detail="Skill not found in learning list")

    user.updated_at = datetime.utcnow()
    await user.save()

    return {"skills_learning": user.skills_learning}
