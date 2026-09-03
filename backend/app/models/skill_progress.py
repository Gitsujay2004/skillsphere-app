from datetime import datetime
from typing import Literal, Optional
from beanie import Document, PydanticObjectId
from pydantic import Field


class SkillProgress(Document):
    """Per-skill learning progress for a user.

    One document per (user_id, skill). ``skill_key`` is the lowercased
    name used for lookups; ``skill_name`` keeps the user's original casing.
    """
    user_id: PydanticObjectId
    skill_name: str
    skill_key: str
    status: Literal["in_progress", "completed"] = "in_progress"
    sessions_completed_for_this_skill: int = 0
    started_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None

    class Settings:
        name = "skill_progress"
        indexes = ["user_id"]
