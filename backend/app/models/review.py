from datetime import datetime
from beanie import Document, PydanticObjectId
from pydantic import Field


class Review(Document):
    session_id: PydanticObjectId
    from_user_id: PydanticObjectId
    to_user_id: PydanticObjectId
    # Rating is always scoped to a specific skill - never a single global rating.
    skill: str
    rating: int = Field(ge=1, le=5)
    feedback_text: str = ""

    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "reviews"
        indexes = ["to_user_id", "skill", "session_id"]
