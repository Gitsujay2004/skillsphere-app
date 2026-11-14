from datetime import datetime
from typing import Optional, Literal
from beanie import Document, PydanticObjectId
from pydantic import Field


class Notification(Document):
    user_id: PydanticObjectId
    type: Literal["session_scheduled", "session_started", "session_reminder", "request_received", "request_accepted", "message", "system"]
    title: str
    message: str
    read: bool = False

    data: dict = Field(default_factory=dict)  # e.g. {"live_session_id": "...", "chat_id": "..."}

    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "notifications"
        indexes = ["user_id", "read", "created_at"]
