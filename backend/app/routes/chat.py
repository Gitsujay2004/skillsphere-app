import os
import uuid
import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import (
    APIRouter, Depends, HTTPException, UploadFile, File,
    WebSocket, WebSocketDisconnect,
)
from pydantic import BaseModel

from app.models.user import User
from app.models.session import Session
from app.models.chat import Chat, Message, find_chat_by_pair
from app.models.notification import Notification
from app.core.security import get_current_user

router = APIRouter()

CHAT_UPLOADS = os.path.join(os.path.dirname(__file__), "..", "..", "uploads", "chat")
os.makedirs(CHAT_UPLOADS, exist_ok=True)


# ── helpers ───────────────────────────────────────────────────────

def _utc_iso(dt: Optional[datetime]) -> Optional[str]:
    """Serialize a naive-UTC datetime as ISO with an explicit Z suffix.

    The models store ``datetime.utcnow()`` (naive UTC). Without the ``Z``
    suffix, browsers parse the ISO string as *local* time, shifting every
    displayed timestamp by the viewer's UTC offset.
    """
    if dt is None:
        return None
    return dt.isoformat() + "Z"


def _msg_dict(m: Message) -> dict:
    return {
        "id": str(m.id),
        "sender_id": str(m.sender_id),
        "content": m.content,
        "message_type": m.message_type,
        "url": m.url,
        "read": m.read,
        "read_at": _utc_iso(m.read_at),
        "read_by": [str(r) for r in m.read_by],
        "created_at": _utc_iso(m.created_at),
    }


def _preview_text(msg_type: str, content: str) -> str:
    if msg_type == "image":
        return "📷 Image"
    if msg_type == "file":
        return f"📎 {content or 'File'}"
    if msg_type == "note":
        return "📝 Note updated"
    return content


async def _require_chat(chat_id: str, user: User) -> Chat:
    chat = await Chat.get(chat_id)
    if not chat or user.id not in chat.participants:
        raise HTTPException(status_code=404, detail="Chat not found")
    return chat


async def _require_session_participant(session_id: str, user: User) -> Session:
    session = await Session.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if user.id not in (session.teacher_id, session.learner_id):
        raise HTTPException(status_code=403, detail="Not part of this session")
    return session


def _other_participant(chat: Chat, uid) -> Optional[any]:
    """The chat participant who is not ``uid``, or None for a corrupt self-chat."""
    return next((p for p in chat.participants if str(p) != str(uid)), None)


# ── REST: list / get / create ─────────────────────────────────────

@router.get("")
async def list_chats(user: User = Depends(get_current_user)):
    uid = user.id
    chats = await Chat.find(Chat.participants == uid).sort(-Chat.last_message_at).to_list()

    results = []
    for chat in chats:
        other_id = _other_participant(chat, uid)
        if other_id is None:
            continue  # corrupt self-chat — never show it as a conversation
        other = await User.get(other_id)
        results.append({
            "id": str(chat.id),
            "session_id": str(chat.session_id) if chat.session_id else None,
            "other_user": {
                "id": str(other.id) if other else str(other_id),
                "name": other.name if other else "Unknown",
                "profile_photo": other.profile_photo if other else None,
            },
            "skill": chat.skill,
            "skills": chat.skills or ([chat.skill] if chat.skill else []),
            "last_message": _preview_text(chat.last_message_type, chat.last_message),
            "last_message_type": chat.last_message_type,
            "last_message_at": _utc_iso(chat.last_message_at),
            "unread": chat.unread_counts.get(str(uid), 0),
            "created_at": _utc_iso(chat.created_at),
        })

    return {"chats": results}


@router.get("/{chat_id}")
async def get_chat_messages(
    chat_id: str,
    limit: int = 50,
    before: Optional[str] = None,
    user: User = Depends(get_current_user),
):
    chat = await _require_chat(chat_id, user)

    query = [Message.chat_id == chat.id]
    if before:
        try:
            before_time = datetime.fromisoformat(before)
            # Ensure UTC-naive for consistent comparison with Message.created_at
            if before_time.tzinfo is not None:
                before_time = before_time.astimezone(timezone.utc).replace(tzinfo=None)
            query.append(Message.created_at < before_time)
        except ValueError:
            pass

    messages = await Message.find(*query).sort(-Message.created_at).limit(limit).to_list()
    messages.reverse()

    other_id = _other_participant(chat, user.id)
    other = await User.get(other_id) if other_id is not None else None

    session = None
    if chat.session_id:
        session = await Session.get(chat.session_id)

    return {
        "chat_id": str(chat.id),
        "session_id": str(chat.session_id) if chat.session_id else None,
        "other_user": {
            "id": str(other.id) if other else (str(other_id) if other_id is not None else ""),
            "name": other.name if other else "Unknown",
            "profile_photo": other.profile_photo if other else None,
        },
        "skill": chat.skill,
        "skills": chat.skills or ([chat.skill] if chat.skill else []),
        "session": {
            "id": str(session.id),
            "status": session.status,
            "teacher_id": str(session.teacher_id),
            "learner_id": str(session.learner_id),
            "notes": session.notes,
            "scheduled_time": session.scheduled_time.isoformat() if session.scheduled_time else None,
        } if session else None,
        "messages": [_msg_dict(m) for m in messages],
    }


@router.post("", status_code=201)
async def create_chat(body: dict, user: User = Depends(get_current_user)):
    session_id = body.get("session_id", "")
    session = await _require_session_participant(session_id, user)

    uid = user.id
    other_id = session.learner_id if uid == session.teacher_id else session.teacher_id

    if str(other_id) == str(uid):
        raise HTTPException(status_code=400, detail="Cannot create a chat with yourself")

    # One conversation per user pair — reuse it if these two already have a
    # thread (even if it was created for a different skill/session).
    existing = await find_chat_by_pair(uid, other_id)
    if existing:
        if existing.session_id != session.id:
            existing.session_id = session.id
        if session.skill and session.skill not in existing.skills:
            existing.skills.append(session.skill)
        if not existing.skill and session.skill:
            existing.skill = session.skill
        existing.updated_at = datetime.utcnow()
        await existing.save()
        return {"id": str(existing.id), "message": "Chat already exists"}

    chat = Chat(
        participants=[uid, other_id],
        session_id=session.id,
        skill=session.skill,
        skills=[session.skill] if session.skill else [],
        unread_counts={str(uid): 0, str(other_id): 0},
    )
    await chat.insert()

    return {"id": str(chat.id), "message": "Chat created"}


# ── REST: file/image upload ──────────────────────────────────────

@router.post("/{chat_id}/upload")
async def upload_chat_file(
    chat_id: str,
    file: UploadFile = File(...),
    caption: str = "",
    user: User = Depends(get_current_user),
):
    chat = await _require_chat(chat_id, user)

    if file.size and file.size > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 20MB)")

    content_type = file.content_type or ""
    is_image = content_type.startswith("image/")

    ext = os.path.splitext(file.filename or "file")[1] or (".jpg" if is_image else ".bin")
    filename = f"{uuid.uuid4().hex}{ext}"
    sub = "images" if is_image else "files"
    dest_dir = os.path.join(CHAT_UPLOADS, sub)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, filename)

    raw = await file.read()
    with open(dest, "wb") as f:
        f.write(raw)

    url = f"/api/uploads/chat/{sub}/{filename}"
    msg_type = "image" if is_image else "file"
    content = caption.strip() if caption.strip() else (file.filename or "File")

    msg = Message(
        chat_id=chat.id,
        sender_id=user.id,
        content=content,
        message_type=msg_type,
        url=url,
        read_by=[user.id],
    )
    await msg.insert()

    chat.last_message = content
    chat.last_message_type = msg_type
    chat.last_message_at = msg.created_at
    chat.last_sender_id = user.id

    other_id = _other_participant(chat, user.id)
    if other_id is not None:
        chat.unread_counts[str(other_id)] = chat.unread_counts.get(str(other_id), 0) + 1
    await chat.save()

    if other_id is not None:
        await _notify_new_message(chat, other_id, user.name)

    broadcast_payload = {
        "type": "message",
        "message": _msg_dict(msg),
    }
    broadcast_payload["message"]["sender_name"] = user.name
    await manager.broadcast(chat_id, broadcast_payload)

    return _msg_dict(msg)


# ── REST: shared notes ───────────────────────────────────────────

@router.get("/{chat_id}/notes")
async def get_notes(chat_id: str, user: User = Depends(get_current_user)):
    chat = await _require_chat(chat_id, user)
    if not chat.session_id:
        raise HTTPException(status_code=400, detail="No session linked")

    session = await Session.get(chat.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    return {"notes": session.notes, "updated_at": _utc_iso(session.updated_at)}


@router.put("/{chat_id}/notes")
async def update_notes(chat_id: str, body: dict, user: User = Depends(get_current_user)):
    chat = await _require_chat(chat_id, user)
    if not chat.session_id:
        raise HTTPException(status_code=400, detail="No session linked")

    session = await Session.get(chat.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    session.notes = body.get("notes", "")
    session.updated_at = datetime.utcnow()
    await session.save()

    msg = Message(
        chat_id=chat.id,
        sender_id=user.id,
        content="updated the shared notes",
        message_type="note",
        read_by=[user.id],
    )
    await msg.insert()

    chat.last_message = "📝 Notes updated"
    chat.last_message_type = "note"
    chat.last_message_at = msg.created_at
    chat.last_sender_id = user.id

    other_id = _other_participant(chat, user.id)
    if other_id is not None:
        chat.unread_counts[str(other_id)] = chat.unread_counts.get(str(other_id), 0) + 1
    await chat.save()

    broadcast_payload = {
        "type": "message",
        "message": _msg_dict(msg),
    }
    broadcast_payload["message"]["sender_name"] = user.name
    await manager.broadcast(chat_id, broadcast_payload)

    return {"notes": session.notes, "updated_at": _utc_iso(session.updated_at)}


# ── REST: mark read ──────────────────────────────────────────────

@router.put("/{chat_id}/read")
async def mark_read(chat_id: str, user: User = Depends(get_current_user)):
    chat = await _require_chat(chat_id, user)

    uid = str(user.id)
    chat.unread_counts[uid] = 0
    await chat.save()

    now = datetime.utcnow()
    unread_messages = await Message.find(
        Message.chat_id == chat.id,
        Message.sender_id != user.id,
    ).to_list()

    for m in unread_messages:
        if user.id not in m.read_by:
            m.read_by.append(user.id)
            m.read = True
            m.read_at = now
            await m.save()

    await manager.broadcast(str(chat.id), {
        "type": "messages_read",
        "reader_id": str(user.id),
        "chat_id": str(chat.id),
    })

    return {"status": "ok"}


# ── WebSocket connection manager ──────────────────────────────────

class ConnectionManager:
    def __init__(self):
        # chat_id -> user_id -> list of WebSocket connections for that user
        self.active: dict[str, dict[str, list[WebSocket]]] = {}

    async def connect(self, chat_id: str, user_id: str, ws: WebSocket):
        await ws.accept()
        self.active.setdefault(chat_id, {}).setdefault(user_id, []).append(ws)

    def disconnect(self, chat_id: str, user_id: str, ws: WebSocket):
        if chat_id in self.active and user_id in self.active[chat_id]:
            self.active[chat_id][user_id] = [
                c for c in self.active[chat_id][user_id] if c is not ws
            ]
            if not self.active[chat_id][user_id]:
                del self.active[chat_id][user_id]
            if chat_id in self.active and not self.active[chat_id]:
                del self.active[chat_id]

    def is_viewing(self, chat_id: str, user_id) -> bool:
        """True when ``user_id`` has at least one live socket in this chat."""
        sockets = self.active.get(chat_id, {}).get(str(user_id), [])
        return bool(sockets)

    async def broadcast(self, chat_id: str, message: dict):
        if chat_id not in self.active:
            return
        text = json.dumps(message)
        dead: list[tuple[str, WebSocket]] = []
        for user_id, sockets in list(self.active[chat_id].items()):
            for ws in sockets:
                try:
                    await ws.send_text(text)
                except Exception:
                    dead.append((user_id, ws))
        for user_id, ws in dead:
            if chat_id in self.active and user_id in self.active[chat_id]:
                self.active[chat_id][user_id] = [
                    c for c in self.active[chat_id][user_id] if c is not ws
                ]
                if not self.active[chat_id][user_id]:
                    del self.active[chat_id][user_id]
            if chat_id in self.active and not self.active[chat_id]:
                del self.active[chat_id]


manager = ConnectionManager()


async def _notify_new_message(chat: Chat, recipient_id, sender_name: str):
    """Create/refresh an unread "message" notification for the chat recipient.

    - Skips entirely when the recipient is actively viewing this chat.
    - Otherwise reuses an existing unread notification for the same conversation
      (updating its timestamp/count) so every individual message doesn't spam
      the notification bell.
    """
    chat_key = str(chat.id)

    if manager.is_viewing(chat_key, recipient_id):
        return

    now = datetime.utcnow()
    recent = await Notification.find(
        Notification.user_id == recipient_id,
        Notification.type == "message",
        Notification.read == False,
    ).sort(-Notification.created_at).limit(50).to_list()

    target = next((n for n in recent if n.data.get("chat_id") == chat_key), None)

    if target is not None:
        count = int(target.data.get("count", 1)) + 1
        target.data["count"] = count
        target.message = f"{count} new message{'s' if count > 1 else ''} from {sender_name}"
        target.created_at = now
        await target.save()
        return

    await Notification(
        user_id=recipient_id,
        type="message",
        title="New message",
        message=f"New message from {sender_name}",
        data={"chat_id": chat_key, "count": 1},
    ).insert()


@router.websocket("/ws/{chat_id}")
async def chat_ws(websocket: WebSocket, chat_id: str):
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4001, reason="Missing token")
        return

    from jose import jwt, JWTError
    from app.core.config import settings

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        user_id = payload.get("sub")
    except JWTError:
        await websocket.close(code=4001, reason="Invalid token")
        return

    if not user_id:
        await websocket.close(code=4001, reason="Invalid token")
        return

    user = await User.get(user_id)
    if not user:
        await websocket.close(code=4001, reason="User not found")
        return

    chat = await Chat.get(chat_id)
    if not chat or user.id not in chat.participants:
        await websocket.close(code=4003, reason="Not authorized")
        return

    await manager.connect(chat_id, str(user.id), websocket)

    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type", "text")
            content = data.get("content", "").strip()

            if msg_type == "text":
                if not content:
                    continue

                msg = Message(
                    chat_id=chat.id,
                    sender_id=user.id,
                    content=content,
                    message_type="text",
                    read_by=[user.id],
                )
                await msg.insert()

                chat.last_message = content
                chat.last_message_type = "text"
                chat.last_message_at = msg.created_at
                chat.last_sender_id = user.id

                other_id = _other_participant(chat, user.id)
                if other_id is not None:
                    chat.unread_counts[str(other_id)] = chat.unread_counts.get(str(other_id), 0) + 1
                await chat.save()

                if other_id is not None:
                    await _notify_new_message(chat, other_id, user.name)

                await manager.broadcast(chat_id, {
                    "type": "message",
                    "message": {
                        "id": str(msg.id),
                        "sender_id": str(user.id),
                        "sender_name": user.name,
                        "content": content,
                        "message_type": "text",
                        "url": None,
                        "read": False,
                        "read_at": None,
                        "read_by": [str(user.id)],
                        "created_at": _utc_iso(msg.created_at),
                    },
                })

            elif msg_type == "note":
                if not chat.session_id:
                    await websocket.send_json({"type": "error", "detail": "No session linked"})
                    continue

                session = await Session.get(chat.session_id)
                if not session:
                    await websocket.send_json({"type": "error", "detail": "Session not found"})
                    continue

                new_notes = data.get("notes", "")
                session.notes = new_notes
                session.updated_at = datetime.utcnow()
                await session.save()

                note_msg_content = "updated the shared notes"
                msg = Message(
                    chat_id=chat.id,
                    sender_id=user.id,
                    content=note_msg_content,
                    message_type="note",
                    read_by=[user.id],
                )
                await msg.insert()

                chat.last_message = "📝 Notes updated"
                chat.last_message_type = "note"
                chat.last_message_at = msg.created_at
                chat.last_sender_id = user.id

                other_id = _other_participant(chat, user.id)
                if other_id is not None:
                    chat.unread_counts[str(other_id)] = chat.unread_counts.get(str(other_id), 0) + 1
                await chat.save()

                await manager.broadcast(chat_id, {
                    "type": "message",
                    "message": {
                        "id": str(msg.id),
                        "sender_id": str(user.id),
                        "sender_name": user.name,
                        "content": note_msg_content,
                        "message_type": "note",
                        "url": None,
                        "read": False,
                        "read_at": None,
                        "read_by": [str(user.id)],
                        "created_at": _utc_iso(msg.created_at),
                    },
                })

                await manager.broadcast(chat_id, {
                    "type": "notes_updated",
                    "notes": new_notes,
                    "updated_by": user.name,
                    "updated_at": _utc_iso(session.updated_at),
                })

            else:
                await websocket.send_json({"type": "error", "detail": f"Unknown type: {msg_type}"})

    except WebSocketDisconnect:
        manager.disconnect(chat_id, str(user.id), websocket)
    except Exception:
        manager.disconnect(chat_id, str(user.id), websocket)
