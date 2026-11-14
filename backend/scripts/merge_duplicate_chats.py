"""One-off: merge duplicate chat threads so each pair of users has ONE thread.

Context: a new Chat was historically created per Session (which is created per
accepted MatchRequest — one per skill). Two users connected via both "python"
and "Gen AI" therefore ended up with two separate conversations, which is
confusing (the same person appears twice in the Messages list).

This script:
  1. Groups all chats by their sorted pair of participant ids.
  2. For every pair with more than one chat, picks a canonical chat (the one
     with the most messages; ties broken by earliest creation).
  3. Repoints every Message of the redundant chats to the canonical chat.
  4. Merges the skill labels and sums unread counts on the canonical chat.
  5. Rewrites "message" notifications that referenced a deleted chat so their
     deep links point at the surviving thread.
  6. Deletes the redundant chat documents.

Run from the backend/ directory with the venv python:
    venv/Scripts/python.exe scripts/merge_duplicate_chats.py
"""
import asyncio
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.database import init_db
from app.models.chat import Chat, Message
from app.models.notification import Notification


def _pair_key(participants):
    return tuple(sorted(str(p) for p in participants))


async def main():
    await init_db()

    chats = await Chat.find({}).to_list()
    print(f"Total chats: {len(chats)}")

    by_pair = defaultdict(list)
    for ch in chats:
        if len(ch.participants) == 2:
            by_pair[_pair_key(ch.participants)].append(ch)

    groups = {k: v for k, v in by_pair.items() if len(v) > 1}
    print(f"Pairs with duplicate threads: {len(groups)}\n")

    total_deleted = 0
    total_moved = 0

    for pair, dup_chats in sorted(groups.items()):
        counts = {}
        for ch in dup_chats:
            counts[str(ch.id)] = await Message.find(Message.chat_id == ch.id).count()

        # canonical = most messages; tie-break by earliest created_at
        canonical = max(
            dup_chats,
            key=lambda ch: (
                counts[str(ch.id)],
                -ch.created_at.timestamp() if ch.created_at else 0,
            ),
        )
        canon_id = canonical.id
        redundant = [ch for ch in dup_chats if ch.id != canon_id]
        red_ids = [ch.id for ch in redundant]

        # 1) move messages into the canonical thread
        moved = 0
        for rid in red_ids:
            res = await Message.find(Message.chat_id == rid).update(
                {"$set": {"chat_id": canon_id}}
            )
            moved += res.modified_count
        total_moved += moved

        # 2) merge skill labels
        skills = []
        for ch in dup_chats:
            for s in (ch.skills or []) + ([ch.skill] if ch.skill else []):
                if s and s not in skills:
                    skills.append(s)

        # 3) recompute the preview fields from the merged message history
        last = await Message.find(Message.chat_id == canon_id).sort(-Message.created_at).first_or_none()
        last_message = ""
        last_message_type = "text"
        last_message_at = None
        last_sender_id = None
        if last:
            last_message = last.content
            last_message_type = last.message_type
            last_message_at = last.created_at
            last_sender_id = last.sender_id

        # 4) prefer the session_id from the most recently active chat
        session_id = max(
            dup_chats,
            key=lambda ch: ch.last_message_at if ch.last_message_at is not None else ch.created_at,
        ).session_id

        # 5) unread counts: sum per user across the merged threads
        unread = {}
        for ch in dup_chats:
            for uid, n in (ch.unread_counts or {}).items():
                unread[uid] = unread.get(uid, 0) + int(n)

        canonical.skill = skills[0] if skills else ""
        canonical.skills = skills
        canonical.session_id = session_id
        canonical.last_message = last_message
        canonical.last_message_type = last_message_type
        canonical.last_message_at = last_message_at
        canonical.last_sender_id = last_sender_id
        canonical.unread_counts = unread
        canonical.updated_at = last_message_at or canonical.created_at
        await canonical.save()

        # 6) rewrite message notifications that deep-link to deleted chats
        for rid in red_ids:
            rid_str, canon_str = str(rid), str(canon_id)
            await Notification.find(
                Notification.type == "message",
                {"data.chat_id": {"$in": [rid_str, rid]}},
            ).update({"$set": {"data.chat_id": canon_str}})

        # 7) delete the redundant chats
        await Chat.find({"_id": {"$in": red_ids}}).delete()
        total_deleted += len(red_ids)

        print(f"  {pair[0][:8]} <-> {pair[1][:8]}: kept {canon_id} ({counts[str(canon_id)]} msgs), merged {len(red_ids)} chat(s), moved {moved} message(s), skills={skills}")

    print(f"\nDone. Deleted {total_deleted} duplicate chat(s), repointed {total_moved} message(s).")


if __name__ == "__main__":
    asyncio.run(main())
