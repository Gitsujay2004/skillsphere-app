from datetime import datetime
from typing import Optional, Literal
from beanie import Document, PydanticObjectId
from pydantic import Field


class LiveSession(Document):
    teacher_id: PydanticObjectId
    student_id: PydanticObjectId
    skill: str
    session_id: Optional[PydanticObjectId] = None  # linked Session if any

    scheduled_time: datetime
    duration_minutes: int = 60

    status: Literal["scheduled", "live", "completed", "cancelled", "expired"] = "scheduled"
    room_id: Optional[str] = None  # unique room identifier for WebSocket
    ended_at: Optional[datetime] = None  # when the session was fully ended

    # recording
    recording_status: Literal["idle", "recording"] = "idle"
    recording_file_id: Optional[str] = None  # GridFS file ID

    # classroom state
    whiteboard_data: list[dict] = Field(default_factory=list)
    transcript: list[dict] = Field(default_factory=list)
    ai_notes: Optional[str] = None

    # attendance & engagement
    attendance: list[dict] = Field(default_factory=list)
    chat_count: int = 0
    whiteboard_actions: int = 0
    engagement_score: Optional[float] = None

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "live_sessions"
        indexes = ["teacher_id", "student_id", "status", "scheduled_time", "room_id"]
