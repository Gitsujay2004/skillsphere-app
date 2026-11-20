from datetime import datetime

from beanie import Document
from pydantic import Field


class ResumeAnalysis(Document):
    user_id: str
    resume_id: str
    resume_content_hash: str
    resume_filename: str = ""
    resume_url: str = ""
    extracted_text_ref: str = ""
    extracted_text: str = ""
    resume_skills: list[str] = Field(default_factory=list)
    skill_categories: dict[str, str] = Field(default_factory=dict)
    evidence_snippets: dict[str, str] = Field(default_factory=dict)
    analysis: dict = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "resume_analyses"
        indexes = ["user_id", "resume_id", "resume_content_hash"]
