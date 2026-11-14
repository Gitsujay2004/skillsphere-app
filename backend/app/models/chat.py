from datetime import datetime
from typing import Optional, Literal
from beanie import Document, PydanticObjectId
from pydantic import Field


class Chat(Document):
    participants: list[PydanticObjectId]
    session_id: Optional[PydanticObjectId] = None
    skill: str = ""
    # All skills connecting this pair of users (one thread per user pair,
    # regardless of how many match/connection records exist between them).
    skills: list[str] = []

    last_message: str = ""
    last_message_type: str = "text"
    last_message_at: Optional[datetime] = None
    last_sender_id: Optional[PydanticObjectId] = None

    unread_counts: dict[str, int] = {}

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "chats"
        indexes = ["participants", "session_id", "last_message_at"]


async def find_chat_by_pair(
    a: PydanticObjectId,
    b: PydanticObjectId,
) -> Optional["Chat"]:
    """Find the single conversation shared by users ``a`` and ``b``.

    Conversations are keyed by the unique pair of user ids (not by skill or
    session), so any number of accepted matches between the same two people
    must resolve to one shared thread.
    """
    chats = await Chat.find(
        {"participants": {"$all": [a, b], "$size": 2}}
    ).sort(+Chat.created_at).to_list()
    return chats[0] if chats else None


class Message(Document):
    chat_id: PydanticObjectId
    sender_id: PydanticObjectId
    content: str
    message_type: Literal["text", "image", "file", "note"] = "text"
    url: Optional[str] = None

    read: bool = False
    read_at: Optional[datetime] = None
    read_by: list[PydanticObjectId] = []

    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Settings:
        name = "messages"
        indexes = ["chat_id", "created_at", "sender_id"]
