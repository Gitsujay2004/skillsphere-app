from datetime import datetime
from typing import Optional, Literal
from beanie import Document, PydanticObjectId
from pydantic import Field


class Session(Document):
    match_request_id: PydanticObjectId
    teacher_id: PydanticObjectId
    learner_id: PydanticObjectId
    skill: str

    scheduled_time: Optional[datetime] = None

    status: Literal["scheduled", "completed", "no-show", "cancelled"] = "scheduled"
    cancellation_reason: Optional[str] = None

    notes: str = ""  # shared session notes

    practice_task: Optional[str] = None
    practice_submission: Optional[str] = None  # text, file url, or link
    practice_reviewed: bool = False
    practice_feedback: Optional[str] = None

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "sessions"
        indexes = ["teacher_id", "learner_id", "match_request_id", "status"]
