from datetime import datetime
from typing import Literal, Optional
from beanie import Document, PydanticObjectId
from pydantic import Field


class MatchRequest(Document):
    from_user_id: PydanticObjectId
    to_user_id: PydanticObjectId
    # The skill this request is about (the skill to_user teaches, that from_user wants to learn)
    skill: str
    status: Literal["pending", "accepted", "rejected", "cancelled"] = "pending"

    # Filled when the student cancels an accepted connection. The record is
    # kept (not deleted) so there's an audit trail of the cancelled connection.
    cancelled_by: Optional[PydanticObjectId] = None
    cancelled_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "match_requests"
        indexes = ["from_user_id", "to_user_id", "skill", "status"]
