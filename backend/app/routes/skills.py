import os
import re
import secrets
from datetime import datetime
from difflib import SequenceMatcher

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query, status
from typing import Optional

from app.models.user import User, TeachingSkill, CertificateEntry
from app.models.match_request import MatchRequest
from app.models.live_session import LiveSession
from app.models.session import Session
from app.models.notification import Notification
from app.core.security import get_current_user
from app.services.skill_progress import (
    ensure_progress,
    find_progress,
    remove_progress,
    acquire_progress,
    list_progress_dicts,
    _progress_dict,
)
from app.services.matching import (
    invalidate_matches_cache,
    invalidate_matches_for_candidate,
)
from app.services.progress import invalidate_recommendations_cache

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


_SKILL_STOPWORDS = {
    "a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with",
}


def _skills_match(a: str, b: str) -> bool:
    """Tolerant case-insensitive match between two skill-name strings.

    Handles casing, whitespace/punctuation variants (e.g. "GenAI" vs "Gen AI",
    "Node.js" vs "NodeJS"), short skills ("AI", "Go", "C++", "JS"), shorthand
    subsets ("java" vs "java programing"), and common abbreviations sharing a
    root token ("Web Dev" vs "Web Development"), while keeping distinct skills
    ("Java" vs "JavaScript", "C" vs "C++") separate.
    """
    na = " ".join((a or "").strip().lower().split())
    nb = " ".join((b or "").strip().lower().split())
    if not na or not nb:
        return False
    if na == nb:
        return True

    ca = re.sub(r"[^a-z0-9+#]", "", na)
    cb = re.sub(r"[^a-z0-9+#]", "", nb)
    if ca and ca == cb:
        return True

    def _tokens(s: str) -> set[str]:
        parts = [
            w.rstrip(".") if len(w) > 1 and w.endswith(".") else w
            for w in re.split(r"[\s/,&()\-_]+", s)
        ]
        return {
            w for w in parts
            if w and w not in _SKILL_STOPWORDS and (len(w) >= 2 or w in {"c", "r"})
        }

    ta = _tokens(na)
    tb = _tokens(nb)
    if not ta or not tb:
        return False

    # Subset match handles shorthand vs full name, e.g. "ai" vs "gen ai" or "java" vs "java programing".
    if ta <= tb or tb <= ta:
        return True

    shared = ta & tb
    if shared:
        if SequenceMatcher(None, na, nb).ratio() >= 0.7:
            return True
        smaller, larger = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
        if all(
            t in larger or any(len(t) >= 3 and lt.startswith(t) for lt in larger)
            for t in smaller
        ):
            return True
        return False

    return bool(ca and cb and SequenceMatcher(None, ca, cb).ratio() >= 0.82)


async def _connected_skill_names(user_id) -> list[str]:
    """Skill names this user has actually started learning.

    A skill counts as started when the user has an outgoing accepted match
    request (``from_user_id == user_id`` — they asked a teacher to teach them
    that skill and the teacher accepted) or a completed live session for that
    skill where they were the student.
    """
    connected: list[str] = []

    accepted = await MatchRequest.find(
        MatchRequest.from_user_id == user_id,
        MatchRequest.status == "accepted",
    ).to_list()
    for req in accepted:
        if str(req.from_user_id) == str(req.to_user_id):
            continue
        skill = (req.skill or "").strip()
        if skill:
            connected.append(skill)

    completed = await LiveSession.find(
        LiveSession.student_id == user_id,
        LiveSession.status == "completed",
    ).to_list()
    for ls in completed:
        if str(ls.teacher_id) == str(ls.student_id):
            continue
        skill = (ls.skill or "").strip()
        if skill:
            connected.append(skill)

    return connected


async def _learning_connections(user, accepted_requests: list[MatchRequest]) -> list[dict]:
    """Active teacher connections for each entry in the user's learning list.

    Keys each connection by the learning-list skill name (not the request's
    spelling) so the frontend can look up the teacher without re-implementing
    the fuzzy ``_skills_match`` logic.
    """
    connections = []
    for name in user.skills_learning:
        for req in accepted_requests:
            if str(req.from_user_id) == str(req.to_user_id):
                continue
            if not _skills_match(name, req.skill or ""):
                continue
            teacher = await User.get(req.to_user_id)
            connections.append({
                "skill": name,
                "request_skill": req.skill,
                "teacher_id": str(req.to_user_id),
                "teacher_name": teacher.name if teacher else "Unknown",
                "match_request_id": str(req.id),
            })
    return connections


@router.get("")
async def get_skills(user: User = Depends(get_current_user)):
    accepted = await MatchRequest.find(
        MatchRequest.from_user_id == user.id,
        MatchRequest.status == "accepted",
    ).to_list()

    connected = await _connected_skill_names(user.id)
    started_names = [
        s
        for s in user.skills_learning
        if any(_skills_match(s, c) for c in connected)
    ]

    return {
        "skills_teaching": [_serialize_skill(s) for s in user.skills_teaching],
        "skills_learning": user.skills_learning,
        "skill_progress": await list_progress_dicts(user.id),
        "learning_started_skills": started_names,
        "learning_connections": await _learning_connections(user, accepted),
    }


@router.post("/teach", status_code=status.HTTP_201_CREATED)
async def add_teaching_skill(
    skill_name: str = Form(...),
    demo_video: Optional[UploadFile] = File(None),
    certificates: list[UploadFile] = File(default=[]),
    experience_certificates: list[UploadFile] = File(default=[]),
    user: User = Depends(get_current_user),
):
    # Demo video is OPTIONAL — it only improves AI matching when present.
    for s in user.skills_teaching:
        if s.skill_name.lower() == skill_name.lower():
            raise HTTPException(status_code=400, detail="Skill already exists in your teaching list")

    video_url = None
    if demo_video and demo_video.filename:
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
    invalidate_matches_cache(user)
    await user.save()
    await invalidate_matches_for_candidate(str(user.id))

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
        # A new video must be re-analysed; never keep the previous video's score.
        skill.video_quality_score = None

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
    invalidate_matches_cache(user)
    await user.save()
    await invalidate_matches_for_candidate(str(user.id))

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
    invalidate_matches_cache(user)
    await user.save()
    await invalidate_matches_for_candidate(str(user.id))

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
    invalidate_matches_cache(user)
    invalidate_recommendations_cache(user)
    await user.save()
    await invalidate_matches_for_candidate(str(user.id))

    await ensure_progress(user.id, name)

    return {
        "skills_learning": user.skills_learning,
        "skill_progress": await list_progress_dicts(user.id),
    }


@router.delete("/learn")
async def remove_learning_skill(
    skill_name: str = Query(...),
    user: User = Depends(get_current_user),
):
    original_len = len(user.skills_learning)
    user.skills_learning = [s for s in user.skills_learning if s.lower() != skill_name.lower()]

    if len(user.skills_learning) == original_len:
        raise HTTPException(status_code=404, detail="Skill not found in learning list")

    user.updated_at = datetime.utcnow()
    invalidate_matches_cache(user)
    invalidate_recommendations_cache(user)
    await user.save()
    await invalidate_matches_for_candidate(str(user.id))

    await remove_progress(user.id, skill_name)

    return {
        "skills_learning": user.skills_learning,
        "skill_progress": await list_progress_dicts(user.id),
    }


@router.post("/learn/cancel")
async def cancel_learning_skill(
    body: dict,
    user: User = Depends(get_current_user),
):
    """Cancel an in-progress learning skill with its active teacher connection.

    Marks every accepted outgoing match request for this skill as ``cancelled``
    (kept as a record, not deleted) with the student's reason, removes the skill
    from the learning list and active progress, cancels any scheduled linked
    sessions, and notifies the affected teacher(s) with the reason.
    """
    skill_name = (body.get("skill_name") or "").strip()
    if not skill_name:
        raise HTTPException(status_code=400, detail="Skill name is required")

    reason = (body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="A reason is required to cancel this skill")

    accepted = await MatchRequest.find(
        MatchRequest.from_user_id == user.id,
        MatchRequest.status == "accepted",
    ).to_list()
    matches = [
        r for r in accepted
        if str(r.from_user_id) != str(r.to_user_id) and _skills_match(skill_name, r.skill or "")
    ]

    if not matches:
        raise HTTPException(
            status_code=404,
            detail="No active teacher connection found for this skill",
        )

    now = datetime.utcnow()
    teachers = set()
    for req in matches:
        req.status = "cancelled"
        req.cancelled_by = user.id
        req.cancelled_at = now
        req.cancellation_reason = reason
        req.updated_at = now
        await req.save()

        teachers.add(str(req.to_user_id))

        # Cancel any scheduled sessions still linked to this connection
        linked = await Session.find(
            Session.match_request_id == req.id,
            Session.status == "scheduled",
        ).to_list()
        for session in linked:
            session.status = "cancelled"
            session.cancellation_reason = f"Student cancelled the connection — {reason}"
            session.updated_at = now
            await session.save()

    # Remove the skill from the active learning list
    user.skills_learning = [s for s in user.skills_learning if s.lower() != skill_name.lower()]
    user.updated_at = now
    invalidate_matches_cache(user)
    invalidate_recommendations_cache(user)
    await user.save()
    await invalidate_matches_for_candidate(str(user.id))

    # Remove only the in-progress progress entry (acquired skills stay acquired)
    progress = await find_progress(user.id, skill_name)
    if progress is not None and progress.status != "completed":
        await progress.delete()

    # Notify each teacher so they have context for the cancellation
    display_skill = matches[0].skill
    for teacher_id in teachers:
        await Notification(
            user_id=teacher_id,
            type="system",
            title="Connection cancelled",
            message=f"{user.name} cancelled learning {display_skill} — Reason: {reason}",
            data={
                "skill": display_skill,
                "reason": reason,
                "cancelled_by": str(user.id),
                "match_request_id": str(matches[0].id),
            },
        ).insert()

    return {
        "skills_learning": user.skills_learning,
        "skill_progress": await list_progress_dicts(user.id),
    }


@router.post("/learn/{skill_name}/acquire")
async def acquire_learning_skill(skill_name: str, user: User = Depends(get_current_user)):
    """Mark a learning skill as fully acquired.

    Sets the SkillProgress record to ``completed`` and removes the skill from
    the user's active learning list (so it stops counting toward matches and
    the Dashboard's "Learning" stat).
    """
    in_learning_list = any(s.lower() == skill_name.lower() for s in user.skills_learning)
    existing = await find_progress(user.id, skill_name)
    if existing is None and not in_learning_list:
        raise HTTPException(status_code=404, detail="Skill not found in learning list")

    progress = await acquire_progress(user.id, skill_name)

    user.skills_learning = [s for s in user.skills_learning if s.lower() != skill_name.lower()]
    user.updated_at = datetime.utcnow()
    invalidate_matches_cache(user)
    invalidate_recommendations_cache(user)
    await user.save()
    await invalidate_matches_for_candidate(str(user.id))

    return {
        "skills_learning": user.skills_learning,
        "skill_progress": await list_progress_dicts(user.id),
        "acquired_skill": _progress_dict(progress),
    }
