"""One-off: attach a local video file as a LiveSession recording in GridFS.

Run from the backend/ directory:
    python scripts/attach_manual_recording.py

Uploads the file to the app's GridFS bucket, then updates the LiveSession
(recording_file_id, status="completed").
"""
import asyncio
import inspect
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bson import ObjectId

from app.core.database import init_db, get_gridfs_bucket
from app.models.live_session import LiveSession

VIDEO_PATH = r"D:\WhatsApp Video 2026-08-03 at 3.16.20 PM (1).mp4"
SESSION_ID = "6a5e486cd3d567d38d7ba9dd"
GRIDFS_FILENAME = "manual_upload_6a5e486cd3d567d38d7ba9dd.mp4"


async def main():
    await init_db()

    if not os.path.exists(VIDEO_PATH):
        print(f"[ERROR] Video file not found: {VIDEO_PATH}")
        return

    file_size = os.path.getsize(VIDEO_PATH)
    print(f"[1/3] Reading video file: {VIDEO_PATH} ({file_size} bytes, {file_size / (1024 * 1024):.2f} MB)")

    with open(VIDEO_PATH, "rb") as fh:
        content = fh.read()

    gridfs = get_gridfs_bucket()
    file_id = await gridfs.upload_from_stream(
        GRIDFS_FILENAME,
        content,
        metadata={"contentType": "video/mp4"},
    )
    print(f"[2/3] Uploaded to GridFS: file_id={file_id} filename={GRIDFS_FILENAME}")

    ls = await LiveSession.get(SESSION_ID)
    if not ls:
        print(f"[ERROR] LiveSession not found: {SESSION_ID}")
        return

    ls.recording_file_id = str(file_id)
    ls.status = "completed"
    ls.updated_at = datetime.utcnow()
    await ls.save()

    print(f"[3/3] Updated LiveSession {SESSION_ID}")
    print(f"       recording_file_id = {ls.recording_file_id}")
    print(f"       status            = {ls.status}")
    print(f"       uploaded size     = {file_size} bytes ({file_size / (1024 * 1024):.2f} MB)")
    print(f"       skill             = {ls.skill}")

    # verify
    check = gridfs.open_download_stream(file_id)
    if inspect.isawaitable(check):
        check = await check
    try:
        result = check.read(0)
        if inspect.isawaitable(result):
            await result
        print(f"       verified          = file readable in GridFS")
    finally:
        if check:
            try:
                closed = check.close()
                if inspect.isawaitable(closed):
                    await closed
            except Exception:
                pass


if __name__ == "__main__":
    asyncio.run(main())
