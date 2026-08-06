from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.models.user import User
from app.models.notification import Notification
from app.core.security import get_current_user

router = APIRouter()


class MarkReadBody(BaseModel):
    notification_id: str


# ── REST ──────────────────────────────────────────────────────────

@router.get("")
async def list_notifications(user: User = Depends(get_current_user)):
    notifs = await Notification.find(
        Notification.user_id == user.id,
    ).sort("-created_at").limit(50).to_list()

    return {
        "notifications": [
            {
                "id": str(n.id),
                "type": n.type,
                "title": n.title,
                "message": n.message,
                "read": n.read,
                "data": n.data,
                "created_at": n.created_at.isoformat(),
            }
            for n in notifs
        ]
    }


@router.get("/unread-count")
async def unread_count(user: User = Depends(get_current_user)):
    count = await Notification.find(
        Notification.user_id == user.id,
        Notification.read == False,
    ).count()

    return {"count": count}


@router.put("/read")
async def mark_read(body: MarkReadBody, user: User = Depends(get_current_user)):
    notif = await Notification.get(body.notification_id)
    if not notif or notif.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification not found")

    notif.read = True
    await notif.save()

    return {"ok": True}


@router.put("/read-all")
async def mark_all_read(user: User = Depends(get_current_user)):
    notifs = await Notification.find(
        Notification.user_id == user.id,
        Notification.read == False,
    ).to_list()

    for n in notifs:
        n.read = True
        await n.save()

    return {"ok": True, "updated": len(notifs)}
