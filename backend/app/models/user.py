from datetime import datetime
from typing import Optional, Literal
from beanie import Document
from pydantic import BaseModel, Field, field_validator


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
    Demo video is mandatory (enforced at the route/validation layer,
    not the schema, so drafts can be saved before the upload finishes).
    """
    skill_name: str
    demo_video_url: Optional[str] = None  # required before skill can go "live"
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

    email_verified: bool = False
    email_verification_token: Optional[str] = None

    profile_photo: Optional[str] = None
    bio: str = ""
    location: str = ""
    experience_level: Literal["Beginner", "Intermediate", "Expert"] = "Beginner"
    education_details: list[EducationEntry] = []
    interests: list[str] = []
    timezone: str = ""
    availability: list[AvailabilitySlot] = []

    profile_complete: bool = False

    # NOTE: no credit/wallet/payment field exists on purpose - barter model only.
    skills_teaching: list[TeachingSkill] = []
    skills_learning: list[str] = []

    resume_url: Optional[str] = None
    resume_analysis: Optional[dict] = None
    resume_analysis_updated_at: Optional[datetime] = None

    settings: UserSettings = Field(default_factory=UserSettings)

    cached_recommendations: Optional[dict] = None
    recommendations_updated_at: Optional[datetime] = None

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
