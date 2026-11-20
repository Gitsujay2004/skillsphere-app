import hashlib
import logging
import random
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional, Literal

from app.models.user import User, EducationEntry
from app.services.matching import (
    invalidate_matches_cache,
    invalidate_matches_for_candidate,
)
from app.services.resume_analysis import current_analysis_for_user
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    get_current_user,
)
from app.core.email import send_password_reset_otp_email
from app.core.sms import send_otp_sms, mask_phone

logger = logging.getLogger("skillsphere.auth")

router = APIRouter()

OTP_EXPIRY_MINUTES = 10
OTP_RESEND_COOLDOWN_SECONDS = 60
# Step 2 → step 3 grace period: how long the token issued after a successful
# OTP check remains usable by /reset-password.
VERIFICATION_TOKEN_EXPIRY_MINUTES = 5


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


class VerifyOtpRequest(BaseModel):
    email: EmailStr
    otp: str = Field(..., min_length=6, max_length=6)


class ResendOtpRequest(BaseModel):
    email: EmailStr


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class VerifyResetOtpRequest(BaseModel):
    email: EmailStr
    otp: str = Field(..., min_length=6, max_length=6)


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    verification_token: str
    new_password: str = Field(..., min_length=8)


class ResendResetOtpRequest(BaseModel):
    email: EmailStr


class EducationEntryRequest(BaseModel):
    degree: str = ""
    institution: str = ""
    field_of_study: str = ""
    year_of_completion: Optional[int] = None


def _validate_optional_url(value, label: str) -> Optional[str]:
    """Validate a professional/social link if provided (None or empty is fine)."""
    if value is None or not str(value).strip():
        return None
    value = str(value).strip()
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"{label} must be a valid URL starting with http:// or https://")
    return value


def _generate_otp() -> str:
    """Random 6-digit numeric OTP."""
    return str(random.randint(100000, 999999))


def _generate_verification_token() -> str:
    """Opaque, high-entropy token proving the reset OTP was verified."""
    return secrets.token_urlsafe(32)


def _hash_verification_token(token: str) -> str:
    """Store only a SHA-256 digest of the verification token — the raw value
    lives only in the API response held by the frontend."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def _issue_otp(user: User) -> bool:
    """Generate a fresh account-verification OTP, store it with an expiry,
    and send it by SMS to the user's phone.

    Returns True if the SMS was actually delivered; when Twilio credentials
    are missing, send_otp_sms logs the code to the console instead (dev fallback).
    """
    if not user.phone_number:
        logger.warning(
            "[SMS] Cannot issue OTP for %s — no phone number on file",
            mask_phone(user.email),
        )
        return False
    user.phone_otp = _generate_otp()
    user.phone_otp_expires_at = datetime.utcnow() + timedelta(minutes=OTP_EXPIRY_MINUTES)
    user.phone_otp_last_sent_at = datetime.utcnow()
    await user.save()
    return await send_otp_sms(
        user.phone_number, user.phone_otp, OTP_EXPIRY_MINUTES
    )


async def _issue_reset_otp(user: User) -> bool:
    """Generate a fresh password-reset OTP, store it with an expiry, and email it.

    Mirrors _issue_otp: real SMTP delivery once configured, console-log
    fallback otherwise. Also invalidates any verification token from a
    previous round — a new OTP means the flow starts over at the OTP step.
    """
    user.password_reset_otp = _generate_otp()
    user.password_reset_expires_at = datetime.utcnow() + timedelta(
        minutes=OTP_EXPIRY_MINUTES
    )
    user.password_reset_otp_last_sent_at = datetime.utcnow()
    user.password_reset_verification_token = None
    user.password_reset_token_expires_at = None
    await user.save()
    return await send_password_reset_otp_email(
        user.first_name, user.email, user.password_reset_otp, OTP_EXPIRY_MINUTES
    )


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
    github_url: Optional[str] = None
    linkedin_url: Optional[str] = None
    portfolio_url: Optional[str] = None

    @field_validator("github_url", "linkedin_url", "portfolio_url", mode="before")
    @classmethod
    def validate_social_urls(cls, v, info):
        return _validate_optional_url(v, info.field_name)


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

    user = User(
        first_name=body.first_name.strip(),
        last_name=body.last_name.strip(),
        email=body.email,
        phone_number=body.phone_number,
        password_hash=hash_password(body.password),
        bio="",
        location="",
        experience_level="Beginner",
        availability=[],
    )
    await user.insert()

    # Generate the 6-digit OTP and send it by SMS to the user's phone.
    # Falls back to console logging when Twilio is not configured, so local
    # testing doesn't need real SMS credits.
    await _issue_otp(user)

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
            "phone_number": user.phone_number,
            "email_verified": user.email_verified,
            "profile_complete": user.profile_complete,
        },
    }


@router.post("/login")
async def login(body: LoginRequest):
    # TEMPORARY DEBUG LOGGING — remove after diagnosing login issue
    print(f"[AUTH-DEBUG] login attempt: submitted email={body.email!r}")
    user = await User.find_one(User.email == body.email)
    print(f"[AUTH-DEBUG] user found by exact email match: {user is not None}")
    if not user:
        # Case-insensitive / whitespace-trimmed fallback probe (diagnostics only)
        alt = await User.find_one(
            {"email": {"$regex": f"^{body.email.strip()}$", "$options": "i"}}
        )
        if alt is not None:
            print(
                f"[AUTH-DEBUG] CASE/VARIANT MISMATCH: no exact hit, but a document "
                f"exists with stored email={alt.email!r} "
                f"(auth_providers={alt.auth_providers})"
            )
    else:
        print(f"[AUTH-DEBUG] stored email={user.email!r}, auth_providers={user.auth_providers}")

        # Social-only accounts (no password ever set) must not fall through to
        # the generic "Invalid email or password" — point the user at the
        # provider they signed up with instead. Only returned when the account
        # actually exists, so registration status is never leaked here.
        providers = user.auth_providers or []
        if not user.password_hash or "email" not in providers:
            if "google" in providers:
                error_code, provider_label = "GOOGLE_ACCOUNT_NO_PASSWORD", "Google"
            elif "facebook" in providers:
                error_code, provider_label = "FACEBOOK_ACCOUNT_NO_PASSWORD", "Facebook"
            else:
                error_code, provider_label = "SOCIAL_ACCOUNT_NO_PASSWORD", "social login"
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={
                    "error": error_code,
                    "message": (
                        f"This email is registered via {provider_label}. Please use "
                        f"'Continue with {provider_label}' to log in, or set a "
                        f"password from your profile settings."
                    ),
                },
            )

        stored_hash = user.password_hash or ""
        # TEMPORARY: hash inspection (server-side only) — prefix reveals scheme:
        # $2b$/$2a$ = bcrypt, $argon2 = argon2, anything else is garbled/plaintext
        print(
            f"[AUTH-DEBUG] stored password_hash: len={len(stored_hash)}, "
            f"prefix={stored_hash[:10]!r}, suffix={stored_hash[-4:]!r}"
        )
        # TEMPORARY (#3): submitted password length only — never log the value itself.
        # A clean False from checkpw means non-empty; empty would raise ValueError.
        print(
            f"[AUTH-DEBUG] submitted password: len={len(body.password)}, "
            f"type={type(body.password).__name__}"
        )
        # TEMPORARY (#5): sanity-check the hashing config — generate a fresh bcrypt
        # hash of 'vimal123' with current settings and compare its prefix pattern
        # ($2b$12$...) against the stored hash's prefix, then directly test the
        # stored hash against the candidate password. Read-only diagnostics.
        fresh = hash_password("vimal123")
        print(
            f"[AUTH-DEBUG] fresh hash of 'vimal123': len={len(fresh)}, "
            f"prefix={fresh[:10]!r} | stored prefix={stored_hash[:10]!r} "
            f"(scheme+cost match: {fresh[:7] == stored_hash[:7]})"
        )
        direct = verify_password("vimal123", stored_hash)
        print(f"[AUTH-DEBUG] stored hash matches literal 'vimal123': {direct}")
        pw_ok = verify_password(body.password, stored_hash)
        print(f"[AUTH-DEBUG] password verification passed: {pw_ok}")
        if not pw_ok:
            raise HTTPException(status_code=401, detail="Invalid email or password")

    if not user:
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
            "phone_number": user.phone_number,
            "email_verified": user.email_verified,
            "profile_complete": user.profile_complete,
        },
    }


@router.post("/verify-otp")
async def verify_otp(body: VerifyOtpRequest):
    user = await User.find_one(User.email == body.email)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired verification code")

    if user.email_verified:
        return {"message": "Phone is already verified", "email_verified": True}

    if not user.phone_otp or not user.phone_otp_expires_at:
        raise HTTPException(
            status_code=400,
            detail="No active verification code. Please request a new one.",
        )

    if datetime.utcnow() > user.phone_otp_expires_at:
        raise HTTPException(
            status_code=400,
            detail="Your verification code has expired. Please request a new one.",
        )

    if body.otp.strip() != user.phone_otp:
        raise HTTPException(
            status_code=400,
            detail="Incorrect code. Check the 6-digit code sent to your phone and try again.",
        )

    user.email_verified = True
    user.phone_otp = None
    user.phone_otp_expires_at = None
    user.updated_at = datetime.utcnow()
    await user.save()

    return {"message": "Phone verified successfully", "email_verified": True}


@router.post("/resend-otp")
async def resend_otp(body: ResendOtpRequest):
    user = await User.find_one(User.email == body.email)
    if not user:
        raise HTTPException(status_code=404, detail="No account found with this email")

    if user.email_verified:
        return {"message": "Phone is already verified", "already_verified": True}

    if not user.phone_number:
        raise HTTPException(
            status_code=400,
            detail="No phone number on file. Contact support to update your account.",
        )

    if user.phone_otp_last_sent_at:
        elapsed = (datetime.utcnow() - user.phone_otp_last_sent_at).total_seconds()
        remaining = int(OTP_RESEND_COOLDOWN_SECONDS - elapsed)
        if remaining > 0:
            raise HTTPException(
                status_code=429,
                detail=f"Please wait {remaining}s before requesting a new code",
            )

    await _issue_otp(user)

    return {
        "message": f"A new verification code has been sent to {mask_phone(user.phone_number)}"
    }


@router.post("/forgot-password")
async def forgot_password(body: ForgotPasswordRequest):
    # Always return the same generic message — never reveal whether the
    # email is registered.
    generic_message = "If this email is registered, an OTP has been sent."

    user = await User.find_one(User.email == body.email)
    if user:
        # 6-digit OTP, 10-minute validity — same pattern as signup verification.
        await _issue_reset_otp(user)

    return {"message": generic_message}


@router.post("/verify-reset-otp")
async def verify_reset_otp(body: VerifyResetOtpRequest):
    """Step 2 of the password-reset wizard: check that the emailed OTP is
    valid and unexpired WITHOUT resetting anything. On success, issue a
    short-lived verification token the frontend must present to the actual
    /reset-password call, and invalidate the OTP so it cannot be reused."""
    user = await User.find_one(User.email == body.email)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired verification code")

    if not user.password_reset_otp or not user.password_reset_expires_at:
        raise HTTPException(
            status_code=400,
            detail="No active reset code. Please request a new one.",
        )

    if datetime.utcnow() > user.password_reset_expires_at:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "RESET_OTP_EXPIRED",
                "message": "Your reset code has expired. Please request a new one.",
            },
        )

    if body.otp.strip() != user.password_reset_otp:
        raise HTTPException(status_code=400, detail="Invalid OTP, please try again")

    raw_token = _generate_verification_token()
    user.password_reset_verification_token = _hash_verification_token(raw_token)
    user.password_reset_token_expires_at = datetime.utcnow() + timedelta(
        minutes=VERIFICATION_TOKEN_EXPIRY_MINUTES
    )
    # Single-use: the OTP has served its purpose.
    user.password_reset_otp = None
    user.password_reset_expires_at = None

    user.updated_at = datetime.utcnow()
    await user.save()

    return {
        "message": "OTP verified successfully",
        "verification_token": raw_token,
        "expires_in_seconds": VERIFICATION_TOKEN_EXPIRY_MINUTES * 60,
    }


@router.post("/resend-reset-otp")
async def resend_reset_otp(body: ResendResetOtpRequest):
    # Same generic treatment as /forgot-password — never reveal whether the
    # email is registered.
    generic_message = "If this email is registered, an OTP has been sent."

    user = await User.find_one(User.email == body.email)
    if not user:
        return {"message": generic_message}

    if user.password_reset_otp_last_sent_at:
        elapsed = (datetime.utcnow() - user.password_reset_otp_last_sent_at).total_seconds()
        remaining = int(OTP_RESEND_COOLDOWN_SECONDS - elapsed)
        if remaining > 0:
            raise HTTPException(
                status_code=429,
                detail=f"Please wait {remaining}s before requesting a new code",
            )

    await _issue_reset_otp(user)

    return {"message": generic_message}


@router.post("/reset-password")
async def reset_password(body: ResetPasswordRequest):
    user = await User.find_one(User.email == body.email)
    if not user:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "VERIFICATION_TOKEN_INVALID",
                "message": "Your verification has expired. Please start the reset process again.",
            },
        )

    # The short-lived token from /verify-reset-otp is what authorizes the
    # actual change — the OTP itself was already checked and invalidated.
    stored_hash = user.password_reset_verification_token
    token_expires_at = user.password_reset_token_expires_at
    if not stored_hash or not token_expires_at:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "VERIFICATION_TOKEN_INVALID",
                "message": "Your verification has expired. Please start the reset process again.",
            },
        )

    if datetime.utcnow() > token_expires_at:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "VERIFICATION_TOKEN_EXPIRED",
                "message": "Your verification session has expired. Please start the reset process again.",
            },
        )

    if _hash_verification_token(body.verification_token) != stored_hash:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "VERIFICATION_TOKEN_INVALID",
                "message": "Invalid verification token. Please start the reset process again.",
            },
        )

    user.password_hash = hash_password(body.new_password)
    # Single-use: consume the verification token.
    user.password_reset_verification_token = None
    user.password_reset_token_expires_at = None
    user.password_reset_otp = None
    user.password_reset_expires_at = None
    user.password_reset_otp_last_sent_at = None

    # The account may have been social-only until now — setting a password
    # makes email+password login available as well.
    if "email" not in (user.auth_providers or []):
        user.auth_providers.append("email")

    user.updated_at = datetime.utcnow()
    await user.save()

    return {
        "message": "Password updated successfully. You can now log in with your new password."
    }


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
        "github_url": user.github_url,
        "linkedin_url": user.linkedin_url,
        "portfolio_url": user.portfolio_url,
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
        "resume_id": user.resume_id,
        "resume_filename": user.resume_filename,
        "resume_content_hash": user.resume_content_hash,
        "resume_analysis": current_analysis_for_user(user),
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
        elif field in ("github_url", "linkedin_url", "portfolio_url"):
            # Normalize empty/whitespace-only links to None (setattr would
            # bypass the model validator and could store "").
            setattr(user, field, _validate_optional_url(value, field))
        else:
            setattr(user, field, value)

    user.updated_at = datetime.utcnow()
    invalidate_matches_cache(user)
    await user.save()
    # Experience level is part of the 30% match component for anyone who has
    # this user as a candidate.
    await invalidate_matches_for_candidate(str(user.id))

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
        "github_url": user.github_url,
        "linkedin_url": user.linkedin_url,
        "portfolio_url": user.portfolio_url,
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
    invalidate_matches_cache(user)
    await user.save()
    await invalidate_matches_for_candidate(str(user.id))

    return {
        "availability": [
            {"day": s.day, "start_time": s.start_time, "end_time": s.end_time}
            for s in user.availability
        ],
    }
