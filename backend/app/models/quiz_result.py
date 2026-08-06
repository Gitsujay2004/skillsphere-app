from datetime import datetime
from typing import Optional
from beanie import Document
from pydantic import Field


class QuizResult(Document):
    user_id: str
    skill: str
    score: int
    total: int
    questions: list[dict] = []
    answers: list[int] = []
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "quiz_results"
        indexes = ["user_id", "skill"]
