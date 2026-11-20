from datetime import datetime
from typing import Optional
from beanie import Document
from pydantic import Field


class QuizCache(Document):
    user_id: str
    skill: str
    experience_level: str
    resume_content_hash: Optional[str] = None
    questions: list[dict] = []
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "quiz_caches"
        indexes = ["user_id", "skill", "resume_content_hash"]
