from datetime import datetime
from typing import Optional, Literal
from urllib.parse import urlparse
from beanie import Document
from pydantic import BaseModel, Field, field_validator


def _validate_social_url(v):
    """Normalize a social/professional link: empty/None becomes None, otherwise
    it must be a valid http(s) URL."""
    if v is None or not str(v).strip():
        return None
    value = str(v).strip()
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("must be a valid URL starting with http:// or https://")
    return value


class AvailabilitySlot(BaseModel):
    day: str  # e.g. "Monday"
    start_time: str  # e.g. "18:00"
    end_time: str  # e.g. "20:00"


class CertificateEntry(BaseModel):
    url: str
    title: str = ""
    uploaded_at: datetime = Field(default_factory=datetime.utcnow)


class EducationEntry(BaseModel):
    degree: str = ""
    institution: str = ""
    field_of_study: str = ""
    year_of_completion: Optional[int] = None


class TeachingSkill(BaseModel):
    """One entry per skill the user teaches.
    Demo video is OPTIONAL — it is an enhancement for AI matching, never a
    requirement. When it is missing (or its Gemini analysis fails) matching
    falls back to a neutral 5.0/10 video score.
    """
    skill_name: str
    demo_video_url: Optional[str] = None  # optional — recommended for better AI matching
    certificates: list[CertificateEntry] = []
    experience_certificates: list[CertificateEntry] = []
    rating_avg: Optional[float] = Field(default=None, ge=0, le=5)
    sessions_taught: int = 0
    video_quality_score: Optional[float] = Field(default=None, ge=0, le=10)  # cached Gemini score
    created_at: datetime = Field(default_factory=datetime.utcnow)


class UserSettings(BaseModel):
    show_email: bool = False
    show_location: bool = True
    show_availability: bool = True
    email_notifications: bool = True
    request_notifications: bool = True
    session_reminders: bool = True
    theme: Literal["light", "dark", "system"] = "light"


class User(Document):
    first_name: str
    last_name: str
    email: str
    phone_number: str = ""
    password_hash: str = ""

    # How this account can be authenticated, e.g. ["email"], ["google"],
    # ["email", "facebook"]. Prevents duplicate accounts for the same email
    # and lets the UI show how the user originally signed up.
    auth_providers: list[str] = ["email"]

    # Account-verification flag. Verification now happens via a phone/SMS OTP,
    # but the field keeps its original name because routing guards and OAuth
    # account creation already key off `email_verified`.
    email_verified: bool = False

    # Phone (SMS) OTP verification — a 6-digit code with an expiry timestamp,
    # plus the time it was last sent (used to enforce the resend cooldown).
    phone_otp: Optional[str] = None
    phone_otp_expires_at: Optional[datetime] = None
    phone_otp_last_sent_at: Optional[datetime] = None

    # Password reset — a 6-digit OTP with an expiry timestamp, plus the time
    # it was last sent (used to enforce the resend cooldown).
    password_reset_otp: Optional[str] = None
    password_reset_expires_at: Optional[datetime] = None
    password_reset_otp_last_sent_at: Optional[datetime] = None

    # Password reset step 2 — after the OTP is verified we issue a short-lived
    # verification token that authorizes the actual password change. Only its
    # SHA-256 hash is stored (never the raw value), plus its own expiry.
    password_reset_verification_token: Optional[str] = None
    password_reset_token_expires_at: Optional[datetime] = None

    profile_photo: Optional[str] = None
    bio: str = ""
    location: str = ""
    experience_level: Literal["Beginner", "Intermediate", "Expert"] = "Beginner"
    education_details: list[EducationEntry] = []
    interests: list[str] = []

    # Professional / social links (all optional; validated as URLs when set)
    github_url: Optional[str] = None
    linkedin_url: Optional[str] = None
    portfolio_url: Optional[str] = None

    timezone: str = ""
    availability: list[AvailabilitySlot] = []

    profile_complete: bool = False

    # NOTE: no credit/wallet/payment field exists on purpose - barter model only.
    skills_teaching: list[TeachingSkill] = []
    skills_learning: list[str] = []

    resume_url: Optional[str] = None
    resume_id: Optional[str] = None
    resume_filename: Optional[str] = None
    resume_content_hash: Optional[str] = None
    resume_analysis: Optional[dict] = None
    resume_analysis_updated_at: Optional[datetime] = None

    settings: UserSettings = Field(default_factory=UserSettings)

    cached_recommendations: Optional[dict] = None
    recommendations_updated_at: Optional[datetime] = None

    cached_matches: Optional[list] = None
    cached_matches_updated_at: Optional[datetime] = None
    cached_matches_signature: Optional[str] = None
    # Hash of every input that can change a match score (requester skills +
    # candidate set + candidate rating/experience/video inputs). A cached match
    # list is served only while this hash still matches.
    cached_matches_inputs_hash: Optional[str] = None

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "users"
        indexes = ["email"]

    @property
    def name(self) -> str:
        """Compatibility display name for existing callers."""
        return f"{self.first_name} {self.last_name}".strip()

    @field_validator("bio", mode="before")
    @classmethod
    def coerce_bio(cls, v):
        return v if v is not None else ""

    @field_validator("location", mode="before")
    @classmethod
    def coerce_location(cls, v):
        return v if v is not None else ""

    @field_validator("experience_level", mode="before")
    @classmethod
    def normalize_experience_level(cls, v):
        if isinstance(v, str):
            normalized = v.strip().capitalize()
            if normalized in ("Beginner", "Intermediate", "Expert"):
                return normalized
        return v

    @field_validator("availability", mode="before")
    @classmethod
    def coerce_availability(cls, v):
        return v if v is not None else []

    @field_validator("github_url", "linkedin_url", "portfolio_url", mode="before")
    @classmethod
    def validate_social_urls(cls, v):
        return _validate_social_url(v)
