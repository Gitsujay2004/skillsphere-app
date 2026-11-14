"""Diagnose why "No accepted match request found for this skill between you and this student"
fires on the schedule-session endpoint.

Prints the EXACT raw match_requests documents that connect two named users so the
endpoint's filter can be compared against real data (field directions, id types,
skill spelling/whitespace, status).

Usage (from backend/):
    python -m scripts.diagnose_schedule_connection "sujay" "santhosh" "python"

This is read-only — it never writes to the database.
"""

import asyncio
import sys
from bson import ObjectId

from motor.motor_asyncio import AsyncIOMotorClient

from app.core.config import settings

SCHEDULE_ENDPOINT_QUERY = """\
# The filter the endpoint runs today (live_sessions.py schedule_live_session →
# match.py find_accepted_connection). It matches ids in BOTH ObjectId and hex-string
# form (so a record like the ones below, whether _kind() = ObjectId or string, hits),
# then fuzzy-matches the skill:

collection = MatchRequest.get_motor_collection()
docs = collection.find({
    "status": "accepted",
    "to_user_id":  {"$in": [teacher_oid, teacher_id]},
    "from_user_id": {"$in": [learner_oid, learner_id]},
})
match_req = next((d for d in docs if _skills_match(skill, d.get("skill") or "")), None)
"""


def _kind(v):
    if isinstance(v, ObjectId):
        return "ObjectId"
    if isinstance(v, str):
        return "string"
    return type(v).__name__


async def main() -> None:
    if len(sys.argv) < 4:
        print(__doc__)
        return

    teacher_name, student_name, skill = sys.argv[1], sys.argv[2], sys.argv[3]

    client = AsyncIOMotorClient(settings.mongo_uri)
    db = client[settings.mongo_db_name]
    users_coll = db["users"]
    reqs_coll = db["match_requests"]

    print(f"[DB] connected: {settings.mongo_uri}/{settings.mongo_db_name}")
    print("=" * 92)

    # ── 1. Resolve REAL user ids from the users collection (never guessed) ──
    teacher_docs = [u async for u in users_coll.find({"name": {"$regex": teacher_name, "$options": "i"}})]
    student_docs = [u async for u in users_coll.find({"name": {"$regex": student_name, "$options": "i"}})]

    print(f"Users matching name /{teacher_name}/i:")
    for u in teacher_docs:
        print(f"    _id={u['_id']}  email={u.get('email')!r}  name={u.get('name')!r}  "
              f"skills_teaching={[s.get('skill_name') for s in u.get('skills_teaching', [])]}  "
              f"skills_learning={u.get('skills_learning')!r}")
    print(f"Users matching name /{student_name}/i:")
    for u in student_docs:
        print(f"    _id={u['_id']}  email={u.get('email')!r}  name={u.get('name')!r}  "
              f"skills_teaching={[s.get('skill_name') for s in u.get('skills_teaching', [])]}  "
              f"skills_learning={u.get('skills_learning')!r}")
    if not teacher_docs or not student_docs:
        print("!!! Could not resolve one of the users. Aborting.")
        client.close()
        return

    # Use the FIRST match for each (print all above so the right one can be chosen).
    t = teacher_docs[0]["_id"]
    s = student_docs[0]["_id"]
    t_str = str(t)
    s_str = str(s)
    print("=" * 92)

    # ── 2. Every match_request where BOTH ids appear together (either side) ──
    pair_query = {
        "$or": [
            {"from_user_id": {"$in": [t, t_str]}, "to_user_id": {"$in": [s, s_str]}},
            {"from_user_id": {"$in": [s, s_str]}, "to_user_id": {"$in": [t, t_str]}},
        ]
    }
    pair_docs = [d async for d in reqs_coll.find(pair_query)]
    print(f"match_requests where teacher id {t} and student id {s} appear together (any orientation): "
          f"{len(pair_docs)} doc(s)")
    for d in sorted(pair_docs, key=lambda x: str(x.get("created_at", ""))):
        print("    ----------------")
        print(f"    _id               = {d['_id']}")
        print(f"    from_user_id      = {d.get('from_user_id')!r}   [{_kind(d.get('from_user_id'))}]")
        print(f"    to_user_id        = {d.get('to_user_id')!r}   [{_kind(d.get('to_user_id'))}]")
        print(f"    skill (repr)      = {d.get('skill')!r}")
        print(f"    status            = {d.get('status')!r}")
        print(f"    created_at        = {d.get('created_at')!r}")
        print(f"    updated_at        = {d.get('updated_at')!r}")
        print(f"    cancelled_at      = {d.get('cancelled_at')!r}")
        print(f"    cancelled_by      = {d.get('cancelled_by')!r}   [{_kind(d.get('cancelled_by')) if d.get('cancelled_by') is not None else 'None'}]")
        print(f"    cancellation_reason = {d.get('cancellation_reason')!r}")

    # ── 3. Any request mentioning EITHER user with a skill matching /python/i ──
    skill_like = {"$regex": skill, "$options": "i"}
    either_query = {
        "$and": [
            {
                "$or": [
                    {"from_user_id": {"$in": [t, t_str, s, s_str]}},
                    {"to_user_id": {"$in": [t, t_str, s, s_str]}},
                ]
            },
            {"skill": skill_like},
        ]
    }
    like_docs = [d async for d in reqs_coll.find(either_query)]
    print("=" * 92)
    print(f"match_requests mentioning either user with skill ~ /{skill}/i: {len(like_docs)} doc(s)")
    for d in like_docs:
        print(f"    _id={d['_id']}  from={d.get('from_user_id')!r}[{_kind(d.get('from_user_id'))}]  "
              f"to={d.get('to_user_id')!r}[{_kind(d.get('to_user_id'))}]  skill={d.get('skill')!r}  status={d.get('status')!r}")

    # ── 4. Any session / live_session linking the pair (context) ──
    for coll_name, a, b in (("sessions", "teacher_id", "learner_id"), ("live_sessions", "teacher_id", "student_id")):
        coll = db[coll_name]
        docs = [d async for d in coll.find({
            "$or": [
                {a: {"$in": [t, t_str]}, b: {"$in": [s, s_str]}},
                {a: {"$in": [s, s_str]}, b: {"$in": [t, t_str]}},
            ]
        })]
        print("=" * 92)
        print(f"{coll_name} linking the pair: {len(docs)} doc(s)")
        for d in docs:
            print(f"    _id={d['_id']}  {a}={d.get(a)!r}[{_kind(d.get(a))}]  {b}={d.get(b)!r}[{_kind(d.get(b))}]  "
                  f"skill={d.get('skill')!r}  status={d.get('status')!r}")

    print("=" * 92)
    print()
    print(SCHEDULE_ENDPOINT_QUERY)
    print("Compare: does a doc in section 2 have from=student/to=teacher + status='accepted' +")
    print("skill string matching (case/space-insensitively) what the teacher sends as body.skill?")
    client.close()


if __name__ == "__main__":
    asyncio.run(main())
