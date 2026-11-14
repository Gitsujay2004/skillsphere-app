"""Find and clean up self-referencing connection records.

A "self-referencing" record is one where the same user is on both sides of a
relationship that is supposed to connect two DIFFERENT people:

  - match_requests:  from_user_id == to_user_id
  - live_sessions:   teacher_id   == student_id
  - sessions:        teacher_id   == learner_id
  - chats:           participants == [same_id, same_id]   (logged, not modified)

Such records make a user appear as their own student/teacher/match/connection.
They were created before the self-request guard existed (or via direct DB
inserts) and are invalid: there is no "other" user to learn from or teach.

Behavior:
  - Dry-run by default: logs every offending record and what WOULD change.
  - --apply : actually writes the changes.
      * match_requests are marked status="cancelled" (kept as an audit trail,
        like the user-facing cancel flow — never deleted).
      * sessions / live_sessions are marked status="cancelled".
      * chats are only reported — there is no valid "cancelled" state for a
        chat, so they are left for manual review.

Usage (from backend/):
    python -m scripts.cleanup_self_referencing_connections
    python -m scripts.cleanup_self_referencing_connections --apply
"""

import asyncio
import argparse
from datetime import datetime

from motor.motor_asyncio import AsyncIOMotorClient

from app.core.config import settings

APPLY_FLAG = False


def _self_expr(field_a: str, field_b: str) -> dict:
    """Match documents where the two id fields are the same user.

    Compares string forms so both BSON ObjectId and hex-string storage are
    caught (seed/test data sometimes stores ids as plain hex strings).
    """
    return {"$expr": {"$eq": [{"$toString": f"${field_a}"}, {"$toString": f"${field_b}"}]}}


def _chat_self_expr() -> dict:
    return {
        "$expr": {
            "$and": [
                {"$eq": [{"$size": "$participants"}, 2]},
                {
                    "$eq": [
                        {"$toString": {"$arrayElemAt": ["$participants", 0]}},
                        {"$toString": {"$arrayElemAt": ["$participants", 1]}},
                    ]
                },
            ]
        }
    }


async def _find(collection, expr: dict) -> list[dict]:
    return [doc async for doc in collection.find(expr)]


async def _log_found(kind: str, docs: list[dict]) -> None:
    if not docs:
        print(f"[{kind}] 0 self-referencing records found")
        return
    print(f"[{kind}] {len(docs)} self-referencing record(s) found:")
    for d in docs:
        ids = {k: v for k, v in d.items() if k in ("from_user_id", "to_user_id", "teacher_id", "student_id", "learner_id")}
        print(f"    _id={d['_id']}  {ids}  skill={d.get('skill')!r}  status={d.get('status')!r}")


async def cleanup_match_requests(coll) -> int:
    docs = await _find(coll, _self_expr("from_user_id", "to_user_id"))
    await _log_found("match_requests", docs)
    if not docs or not APPLY_FLAG:
        return 0
    now = datetime.utcnow()
    for d in docs:
        await coll.update_one(
            {"_id": d["_id"]},
            {"$set": {
                "status": "cancelled",
                "cancelled_by": d.get("from_user_id"),
                "cancelled_at": now,
                "cancellation_reason": "Self-referencing connection (from_user_id == to_user_id) — cleaned by script",
                "updated_at": now,
            }},
        )
    print(f"[match_requests] marked {len(docs)} record(s) as cancelled")
    return len(docs)


async def cleanup_sessions(coll) -> int:
    docs = await _find(coll, _self_expr("teacher_id", "learner_id"))
    await _log_found("sessions", docs)
    if not docs or not APPLY_FLAG:
        return 0
    now = datetime.utcnow()
    for d in docs:
        await coll.update_one(
            {"_id": d["_id"]},
            {"$set": {
                "status": "cancelled",
                "cancellation_reason": "Self-referencing session (teacher_id == learner_id) — cleaned by script",
                "updated_at": now,
            }},
        )
    print(f"[sessions] marked {len(docs)} record(s) as cancelled")
    return len(docs)


async def cleanup_live_sessions(coll) -> int:
    docs = await _find(coll, _self_expr("teacher_id", "student_id"))
    await _log_found("live_sessions", docs)
    if not docs or not APPLY_FLAG:
        return 0
    now = datetime.utcnow()
    for d in docs:
        await coll.update_one(
            {"_id": d["_id"]},
            {"$set": {"status": "cancelled", "updated_at": now}},
        )
    print(f"[live_sessions] marked {len(docs)} record(s) as cancelled")
    return len(docs)


async def report_chats(coll) -> int:
    docs = await _find(coll, _chat_self_expr())
    await _log_found("chats (self-participant)", docs)
    if docs:
        print(
            "[chats] NOT modified — no valid 'cancelled' state for chats. "
            "Review and delete manually if these are unwanted."
        )
    return len(docs)


async def main() -> None:
    client = AsyncIOMotorClient(settings.mongo_uri)
    db = client[settings.mongo_db_name]
    print(f"[DB] connected: {settings.mongo_uri}/{settings.mongo_db_name}")
    print(f"[MODE] {'APPLY — changes will be written' if APPLY_FLAG else 'DRY-RUN — no changes written'}")
    print("")

    total = 0
    total += await cleanup_match_requests(db["match_requests"])
    total += await cleanup_sessions(db["sessions"])
    total += await cleanup_live_sessions(db["live_sessions"])
    await report_chats(db["chats"])

    print("")
    if APPLY_FLAG:
        print(f"Done. {total} record(s) cancelled.")
    else:
        print("Dry run complete. Re-run with --apply to write changes.")
    client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Clean up self-referencing connection records")
    parser.add_argument("--apply", action="store_true", help="Actually write changes (default is dry-run)")
    args = parser.parse_args()
    APPLY_FLAG = args.apply
    asyncio.run(main())
