"""
One-off script to inspect and remove corrupt/stale documents from the
"users" collection that don't match the current User schema.

Usage:
    cd backend
    python scripts/cleanup_corrupt_users.py            # dry-run (default)
    python scripts/cleanup_corrupt_users.py --delete    # actually delete
    python scripts/cleanup_corrupt_users.py --fix       # attempt repair in-place
"""

import asyncio
import argparse
import os
import sys

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "skillsphere")

REQUIRED_FIELDS = ["name", "email", "password_hash"]
VALID_EXPERIENCE_LEVELS = {"Beginner", "Intermediate", "Expert"}


def is_corrupt(doc: dict) -> list[str]:
    """Return a list of reasons why a document is corrupt."""
    reasons = []
    for field in REQUIRED_FIELDS:
        if not doc.get(field):
            reasons.append(f"missing required field '{field}'")

    bio = doc.get("bio")
    if bio is not None and not isinstance(bio, str):
        reasons.append(f"'bio' is {type(bio).__name__}, expected str")

    location = doc.get("location")
    if location is not None and not isinstance(location, str):
        reasons.append(f"'location' is {type(location).__name__}, expected str")

    el = doc.get("experience_level")
    if el is not None and el not in VALID_EXPERIENCE_LEVELS:
        reasons.append(f"'experience_level' is {el!r}, not in {VALID_EXPERIENCE_LEVELS}")

    avail = doc.get("availability")
    if avail is not None and not isinstance(avail, list):
        reasons.append(f"'availability' is {type(avail).__name__}, expected list")

    return reasons


def repair(doc: dict) -> dict:
    """Best-effort in-place repair of a corrupt document."""
    if not doc.get("name"):
        doc["name"] = ""
    if not doc.get("email"):
        doc["email"] = ""
    if not doc.get("password_hash"):
        doc["password_hash"] = ""

    if doc.get("bio") is None:
        doc["bio"] = ""
    if doc.get("location") is None:
        doc["location"] = ""

    el = doc.get("experience_level")
    if isinstance(el, str):
        normalized = el.strip().capitalize()
        if normalized in VALID_EXPERIENCE_LEVELS:
            doc["experience_level"] = normalized
        else:
            doc["experience_level"] = "Beginner"
    elif el not in VALID_EXPERIENCE_LEVELS:
        doc["experience_level"] = "Beginner"

    if doc.get("availability") is None:
        doc["availability"] = []

    return doc


async def main():
    parser = argparse.ArgumentParser(description="Clean up corrupt users collection")
    parser.add_argument("--delete", action="store_true", help="Delete corrupt documents")
    parser.add_argument("--fix", action="store_true", help="Attempt to repair corrupt documents in-place")
    args = parser.parse_args()

    if args.fix:
        args.delete = True

    client = AsyncIOMotorClient(MONGO_URI)
    db = client[MONGO_DB_NAME]
    collection = db["users"]

    total = await collection.count_documents({})
    print(f"Total documents in 'users': {total}")

    corrupt_docs = []
    async for doc in collection.find({}):
        reasons = is_corrupt(doc)
        if reasons:
            corrupt_docs.append((doc, reasons))

    if not corrupt_docs:
        print("\nNo corrupt documents found. Collection is clean.")
        return

    print(f"\nFound {len(corrupt_docs)} corrupt document(s):\n")
    for doc, reasons in corrupt_docs:
        print(f"  _id={doc.get('_id')}, email={doc.get('email', '<missing>')}")
        for r in reasons:
            print(f"    - {r}")
        print()

    if not args.delete:
        print("Dry run — no changes made. Re-run with --delete to remove, or --fix to repair.")
        return

    if args.fix:
        for doc, _ in corrupt_docs:
            repaired = repair(dict(doc))
            await collection.replace_one({"_id": doc["_id"]}, repaired)
        print(f"Repaired {len(corrupt_docs)} document(s) in-place.")
    else:
        ids = [doc["_id"] for doc, _ in corrupt_docs]
        result = await collection.delete_many({"_id": {"$in": ids}})
        print(f"Deleted {result.deleted_count} corrupt document(s).")

    remaining = await collection.count_documents({})
    print(f"Documents remaining in 'users': {remaining}")
    client.close()


if __name__ == "__main__":
    asyncio.run(main())
