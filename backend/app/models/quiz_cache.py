from datetime import datetime
from beanie import Document
from pydantic import Field


class QuizCache(Document):
    user_id: str
    skill: str
    experience_level: str
    questions: list[dict] = []
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "quiz_caches"
        indexes = ["user_id", "skill"]
