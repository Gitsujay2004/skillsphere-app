from datetime import datetime
from typing import Optional, Literal
from beanie import Document, PydanticObjectId
from pydantic import Field


class LiveSession(Document):
    teacher_id: PydanticObjectId
    student_id: PydanticObjectId
    skill: str
    title: Optional[str] = None
    description: Optional[str] = None
    session_id: Optional[PydanticObjectId] = None  # linked Session if any

    scheduled_time: datetime
    duration_minutes: int = 60

    status: Literal["scheduled", "live", "completed", "cancelled", "expired"] = "scheduled"
    room_id: Optional[str] = None  # unique room identifier for WebSocket
    class_started_at: Optional[datetime] = None  # reference point for capture offsets
    ended_at: Optional[datetime] = None  # when the session was fully ended

    # simple ordered activity timeline (join/leave, screen share, whiteboard, ...)
    events: list[dict] = Field(default_factory=list)

    # recording
    recording_status: Literal["idle", "recording", "partial"] = "idle"
    recording_file_id: Optional[str] = None  # GridFS file ID
    recording_duration_seconds: Optional[int] = None
    recording_shared_with_student: bool = True
    recording_has_audio: Optional[bool] = None
    recording_has_video: Optional[bool] = None
    recording_width: Optional[int] = None
    recording_height: Optional[int] = None
    recording_size_bytes: Optional[int] = None
    recording_is_partial: bool = False
    recording_upload_id: Optional[str] = None

    # screen sharing & captured snapshots
    screen_share_used: bool = False
    screen_snapshots: list[dict] = Field(default_factory=list)

    # original presentation uploaded by the teacher (preferred notes source)
    presentation_file_id: Optional[str] = None
    presentation_filename: Optional[str] = None
    presentation_kind: Optional[str] = None
    presentation_slide_count: Optional[int] = None

    # classroom state
    whiteboard_data: list[dict] = Field(default_factory=list)
    transcript: list[dict] = Field(default_factory=list)
    ai_notes: Optional[str] = None

    # automatic background notes pipeline (Phase 3)
    notes_status: Literal["not_started", "queued", "processing", "done", "failed", "not_available"] = "not_started"
    notes_stage: Optional[
        Literal[
            "preparing",
            "reading_slides",
            "comparing",
            "summarizing",
            "building_pdf",
            "transcribing",
            "ocr",
            "reading_screen",
            "reading_whiteboard",
            "rendering",
        ]
    ] = None
    notes_error: Optional[str] = None
    notes_warnings: list[str] = Field(default_factory=list)
    notes_queued_at: Optional[datetime] = None
    notes_started_at: Optional[datetime] = None
    notes_heartbeat_at: Optional[datetime] = None
    notes_finished_at: Optional[datetime] = None
    notes_sources: dict = Field(
        default_factory=lambda: {"audio": False, "screen": False, "whiteboard": False, "chat": False}
    )
    notes_json: Optional[dict] = None
    notes_pdf_gridfs_id: Optional[str] = None
    notes_page_count: Optional[int] = None
    notes_notified: bool = False
    notes_timings: dict = Field(default_factory=dict)
    notes_quality: Optional[Literal["quick", "full"]] = None
    notes_content_validation: dict = Field(default_factory=dict)
    notes_ocr_cache: dict = Field(default_factory=dict)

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
