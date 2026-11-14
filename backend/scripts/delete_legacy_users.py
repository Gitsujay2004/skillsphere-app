"""One-off cleanup for users created before first/last name and phone were required.

Run from the backend directory:
    python scripts/delete_legacy_users.py
"""

import asyncio
import os
import sys
from pprint import pprint

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.database import init_db
from app.models.user import User


MISSING_REQUIRED_FIELDS = {
    "$or": [
        {"first_name": {"$exists": False}},
        {"last_name": {"$exists": False}},
        {"phone_number": {"$exists": False}},
    ]
}


async def main():
    await init_db()
    collection = User.get_motor_collection()

    legacy_users = [document async for document in collection.find(MISSING_REQUIRED_FIELDS)]
    for document in legacy_users:
        print(f"Deleting legacy user _id={document['_id']}:")
        pprint(document)

    if legacy_users:
        result = await collection.delete_many(
            {"_id": {"$in": [document["_id"] for document in legacy_users]}}
        )
        print(f"Deleted {result.deleted_count} legacy user(s).")
    else:
        print("No legacy users found.")

    remaining_invalid = await collection.count_documents(MISSING_REQUIRED_FIELDS)
    remaining_valid = await collection.count_documents({
        "first_name": {"$exists": True},
        "last_name": {"$exists": True},
        "phone_number": {"$exists": True},
    })
    print(f"Remaining users with all required fields: {remaining_valid}")
    print(f"Remaining users missing required fields: {remaining_invalid}")

    if remaining_invalid:
        raise RuntimeError("Legacy users still remain in the users collection")


if __name__ == "__main__":
    asyncio.run(main())
