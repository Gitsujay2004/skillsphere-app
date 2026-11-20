"""
One-off diagnostic: inspect the stored user document(s) for a given email.

Usage:
    cd backend
    python scripts/diagnose_login.py <email>
    python scripts/diagnose_login.py <email> <candidate-password>
"""

import asyncio
import os
import sys

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "skillsphere")


async def main():
    target = sys.argv[1] if len(sys.argv) > 1 else None
    candidate_pw = sys.argv[2] if len(sys.argv) > 2 else None
    if not target:
        print("Usage: python scripts/diagnose_login.py <email> [candidate-password]")
        return

    client = AsyncIOMotorClient(MONGO_URI)
    db = client[MONGO_DB_NAME]
    users = db["users"]

    print(f"Exact-match query : {target!r}")
    exact = await users.find_one({"email": target})
    print(f"  -> found        : {exact is not None}\n")

    print("Case-insensitive query (same text):")
    async for doc in users.find(
        {"email": {"$regex": f"^{target}$", "$options": "i"}}
    ):
        describe(doc)
        if candidate_pw is not None:
            test_password(doc, candidate_pw)

    print("\nSubstring query (any email containing it):")
    count = 0
    async for doc in users.find({"email": {"$regex": target.split("@")[0], "$options": "i"}}):
        describe(doc)
        count += 1
    if count == 0:
        print("  -> none")

    client.close()


def test_password(doc: dict, candidate: str):
    """Directly bcrypt-check a candidate password against the stored hash."""
    import bcrypt

    pw = doc.get("password_hash")
    print(f"\n  [PASSWORD TEST] candidate={candidate!r} (len={len(candidate)})")
    if not pw:
        print("  -> no stored hash to test against")
        return
    try:
        ok = bcrypt.checkpw(candidate.encode("utf-8"), pw.encode("utf-8"))
        print(f"  -> MATCH: {ok}")
        if not ok:
            # Common variant probes
            for label, variant in [
                ("stripped", candidate.strip()),
                ("lowercased", candidate.lower()),
                ("with trailing space", candidate + " "),
            ]:
                v_ok = bcrypt.checkpw(variant.encode("utf-8"), pw.encode("utf-8"))
                print(f"  -> variant {label!r}: MATCH={v_ok}")
    except ValueError as exc:
        print(f"  -> checkpw RAISED (hash is malformed/not-bcrypt): {exc}")


def describe(doc: dict):
    pw = doc.get("password_hash")
    print(f"\n  _id            : {doc.get('_id')}")
    print(f"  email          : {doc.get('email')!r}")
    print(f"  first_name     : {doc.get('first_name')!r}")
    print(f"  last_name      : {doc.get('last_name')!r}")
    print(f"  password_hash  : {'<EMPTY STRING>' if pw == '' else '<NULL>' if pw is None else f'set, prefix={pw[:7]!r}... (bcrypt=$2b/$2a), len={len(pw)}'}")
    print(f"  auth_providers : {doc.get('auth_providers', '<FIELD MISSING — pre-auth_providers schema>')}")
    print(f"  email_verified : {doc.get('email_verified')}")
    print(f"  created_at     : {doc.get('created_at')}")
    print(f"  updated_at     : {doc.get('updated_at')}")


if __name__ == "__main__":
    asyncio.run(main())
