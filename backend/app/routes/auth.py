import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from typing import Optional, Literal

from app.models.user import User, EducationEntry
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    get_current_user,
)

router = APIRouter()


class RegisterRequest(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=50)
    last_name: str = Field(..., min_length=1, max_length=50)
    email: EmailStr
    phone_number: str = Field(..., min_length=10, max_length=15)
    password: str = Field(..., min_length=8)
    confirm_password: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class EducationEntryRequest(BaseModel):
    degree: str = ""
    institution: str = ""
    field_of_study: str = ""
    year_of_completion: Optional[int] = None


class CompleteProfileRequest(BaseModel):
    first_name: Optional[str] = Field(None, min_length=1, max_length=50)
    last_name: Optional[str] = Field(None, min_length=1, max_length=50)
    bio: Optional[str] = None
    location: Optional[str] = None
    experience_level: Optional[Literal["Beginner", "Intermediate", "Expert"]] = None
    interests: Optional[list[str]] = None
    profile_photo: Optional[str] = None
    education_details: Optional[list[EducationEntryRequest]] = None
    timezone: Optional[str] = None
    profile_complete: Optional[bool] = None


class AvailabilityRequest(BaseModel):
    availability: list[dict]


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8)


class SettingsRequest(BaseModel):
    show_email: Optional[bool] = None
    show_location: Optional[bool] = None
    show_availability: Optional[bool] = None
    email_notifications: Optional[bool] = None
    request_notifications: Optional[bool] = None
    session_reminders: Optional[bool] = None
    theme: Optional[str] = None


def _serialize_skill(s):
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
        "created_at": s.created_at.isoformat(),
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest):
    if not body.first_name.strip() or not body.last_name.strip():
        raise HTTPException(status_code=400, detail="First name and last name are required")

    if body.password != body.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match")

    if not body.phone_number.isdigit() or not 10 <= len(body.phone_number) <= 15:
        raise HTTPException(
            status_code=400,
            detail="Phone number must contain 10 to 15 digits",
        )

    existing = await User.find_one(User.email == body.email)
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    verification_token = secrets.token_urlsafe(48)

    user = User(
        first_name=body.first_name.strip(),
        last_name=body.last_name.strip(),
        email=body.email,
        phone_number=body.phone_number,
        password_hash=hash_password(body.password),
        email_verification_token=verification_token,
        bio="",
        location="",
        experience_level="Beginner",
        availability=[],
    )
    await user.insert()

    # Mock email send — in production, send via SMTP / SendGrid / etc.
    print(f"[EMAIL] Verification email to {body.email} — token: {verification_token}")

    token = create_access_token(str(user.id))
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": str(user.id),
            "name": user.name,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
            "email_verified": user.email_verified,
            "profile_complete": user.profile_complete,
        },
    }


@router.post("/login")
async def login(body: LoginRequest):
    user = await User.find_one(User.email == body.email)
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = create_access_token(str(user.id))
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": str(user.id),
            "name": user.name,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
            "email_verified": user.email_verified,
            "profile_complete": user.profile_complete,
        },
    }


@router.get("/verify-email/{token}")
async def verify_email(token: str):
    user = await User.find_one(User.email_verification_token == token)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid verification token")

    user.email_verified = True
    user.email_verification_token = None
    user.updated_at = datetime.utcnow()
    await user.save()

    return {"message": "Email verified successfully"}


@router.get("/me")
async def get_profile(user: User = Depends(get_current_user)):
    return {
        "id": str(user.id),
        "name": user.name,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "phone_number": user.phone_number,
        "email_verified": user.email_verified,
        "profile_complete": user.profile_complete,
        "profile_photo": user.profile_photo,
        "bio": user.bio,
        "location": user.location,
        "experience_level": user.experience_level,
        "education_details": [
            {
                "degree": e.degree,
                "institution": e.institution,
                "field_of_study": e.field_of_study,
                "year_of_completion": e.year_of_completion,
            }
            for e in user.education_details
        ],
        "interests": user.interests,
        "availability": [
            {"day": s.day, "start_time": s.start_time, "end_time": s.end_time}
            for s in user.availability
        ],
        "skills_teaching": [_serialize_skill(s) for s in user.skills_teaching],
        "skills_learning": user.skills_learning,
        "resume_url": user.resume_url,
        "resume_analysis": user.resume_analysis,
        "resume_analysis_updated_at": user.resume_analysis_updated_at.isoformat() if user.resume_analysis_updated_at else None,
        "settings": {
            "show_email": user.settings.show_email,
            "show_location": user.settings.show_location,
            "show_availability": user.settings.show_availability,
            "email_notifications": user.settings.email_notifications,
            "request_notifications": user.settings.request_notifications,
            "session_reminders": user.settings.session_reminders,
            "theme": user.settings.theme,
        },
        "created_at": user.created_at.isoformat(),
    }


@router.put("/me")
async def update_profile(
    body: CompleteProfileRequest,
    user: User = Depends(get_current_user),
):
    update_data = body.model_dump(exclude_unset=True)

    for field, value in update_data.items():
        if field == "education_details" and value is not None:
            user.education_details = [
                EducationEntry(
                    degree=e.get("degree", ""),
                    institution=e.get("institution", ""),
                    field_of_study=e.get("field_of_study", ""),
                    year_of_completion=e.get("year_of_completion"),
                )
                for e in value
            ]
        elif field == "profile_complete" and value is not None:
            user.profile_complete = value
        else:
            setattr(user, field, value)

    user.updated_at = datetime.utcnow()
    await user.save()

    return {
        "id": str(user.id),
        "name": user.name,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "email_verified": user.email_verified,
        "profile_complete": user.profile_complete,
        "profile_photo": user.profile_photo,
        "bio": user.bio,
        "location": user.location,
        "experience_level": user.experience_level,
        "education_details": [
            {
                "degree": e.degree,
                "institution": e.institution,
                "field_of_study": e.field_of_study,
                "year_of_completion": e.year_of_completion,
            }
            for e in user.education_details
        ],
        "interests": user.interests,
    }


@router.put("/me/password")
async def change_password(
    body: ChangePasswordRequest,
    user: User = Depends(get_current_user),
):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    user.password_hash = hash_password(body.new_password)
    user.updated_at = datetime.utcnow()
    await user.save()

    return {"message": "Password updated successfully"}


@router.put("/me/settings")
async def update_settings(
    body: SettingsRequest,
    user: User = Depends(get_current_user),
):
    update_data = body.model_dump(exclude_unset=True)

    for field, value in update_data.items():
        if hasattr(user.settings, field):
            setattr(user.settings, field, value)

    user.updated_at = datetime.utcnow()
    await user.save()

    return {
        "settings": {
            "show_email": user.settings.show_email,
            "show_location": user.settings.show_location,
            "show_availability": user.settings.show_availability,
            "email_notifications": user.settings.email_notifications,
            "request_notifications": user.settings.request_notifications,
            "session_reminders": user.settings.session_reminders,
            "theme": user.settings.theme,
        },
    }


@router.put("/me/availability")
async def update_availability(
    body: AvailabilityRequest,
    user: User = Depends(get_current_user),
):
    from app.models.user import AvailabilitySlot

    slots = []
    for s in body.availability:
        slots.append(AvailabilitySlot(
            day=s.get("day", ""),
            start_time=s.get("start_time", ""),
            end_time=s.get("end_time", ""),
        ))

    user.availability = slots
    user.updated_at = datetime.utcnow()
    await user.save()

    return {
        "availability": [
            {"day": s.day, "start_time": s.start_time, "end_time": s.end_time}
            for s in user.availability
        ],
    }
