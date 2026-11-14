"""Shared pytest setup for the SkillSphere backend test suite.

Run from the backend directory:

    venv\\Scripts\\python.exe -m pytest -v

Requires pytest (`venv\\Scripts\\python.exe -m pip install pytest`).

All async work runs on ONE event loop: Beanie/motor clients bind to the loop
that created them, so every coroutine in the suite is executed through
`run()` below rather than a fresh `asyncio.run()` per test.
"""
import asyncio
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

LOOP = asyncio.new_event_loop()


def run(coro):
    """Execute a coroutine on the shared test event loop."""
    return LOOP.run_until_complete(coro)


@pytest.fixture(scope="session", autouse=True)
def database():
    from app.core.database import init_db

    LOOP.run_until_complete(init_db())
    yield
    try:
        LOOP.run_until_complete(LOOP.shutdown_asyncgens())
    finally:
        LOOP.close()
