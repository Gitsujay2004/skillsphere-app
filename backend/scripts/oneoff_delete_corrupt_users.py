"""One-off: delete users missing required fields (name or password_hash)."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from motor.motor_asyncio import AsyncIOMotorClient
from app.core.config import settings


async def main():
    client = AsyncIOMotorClient(settings.mongo_uri)
    db = client[settings.mongo_db_name]
    collection = db["users"]

    # Find documents missing "name" or "password_hash"
    query = {
        "$or": [
            {"name": {"$exists": False}},
            {"name": None},
            {"name": ""},
            {"password_hash": {"$exists": False}},
            {"password_hash": None},
            {"password_hash": ""},
        ]
    }

    total_before = await collection.count_documents({})
    print(f"Total documents in 'users' before cleanup: {total_before}")

    corrupt = []
    async for doc in collection.find(query):
        doc_id = doc.get("_id")
        print(f"  Corrupt doc _id={doc_id}  email={doc.get('email', '<none>')}")
        corrupt.append(doc_id)

    if not corrupt:
        print("\nNo corrupt documents found.")
        return

    print(f"\nDeleting {len(corrupt)} corrupt document(s)...")
    result = await collection.delete_many({"_id": {"$in": corrupt}})
    print(f"Deleted {result.deleted_count} document(s).")

    total_after = await collection.count_documents({})
    print(f"Total documents in 'users' after cleanup: {total_after}")

    # Verify: check for any remaining bad docs
    remaining_bad = []
    async for doc in collection.find(query):
        remaining_bad.append(doc["_id"])
    if remaining_bad:
        print(f"\nWARNING: {len(remaining_bad)} corrupt doc(s) still remain: {remaining_bad}")
    else:
        print("\nVerified: no documents missing required fields remain.")

    client.close()


if __name__ == "__main__":
    asyncio.run(main())
