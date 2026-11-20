"""Pytest suite for delete_sessions_by_date maintenance script."""

from __future__ import annotations

import argparse
import datetime
from pathlib import Path
import tempfile
import uuid

import pytest
from bson import ObjectId

from app.models.live_session import LiveSession
from app.models.notification import Notification
from app.models.review import Review
from app.models.user import TeachingSkill, User
from scripts.delete_sessions_by_date import (
    compute_utc_range_for_date,
    fetch_related_data_counts,
    parse_and_validate_date,
    run_maintenance,
)
from tests.conftest import run


class _MockGridOut:
    def __init__(self, data: bytes, metadata: dict, filename: str):
        self._data = data
        self._pos = 0
        self.length = len(data)
        self.metadata = metadata
        self.filename = filename

    async def read(self, n: int = -1) -> bytes:
        if self._pos >= self.length:
            return b""
        if n is None or n < 0:
            chunk = self._data[self._pos:]
            self._pos = self.length
            return chunk
        chunk = self._data[self._pos : self._pos + n]
        self._pos += len(chunk)
        return chunk

    def close(self):
        return None


class _MockGridFS:
    def __init__(self):
        self.files: dict[ObjectId, tuple[bytes, dict, str]] = {}

    async def upload_from_stream(self, filename: str, source, metadata: dict | None = None) -> ObjectId:
        oid = ObjectId()
        raw = source if isinstance(source, (bytes, bytearray)) else bytes(source)
        self.files[oid] = (bytes(raw), dict(metadata or {}), filename)
        return oid

    async def open_download_stream(self, file_id: ObjectId) -> _MockGridOut:
        raw, meta, filename = self.files[file_id]
        return _MockGridOut(raw, meta, filename)

    def find(self, query: dict):
        docs = []
        for oid, (data, meta, filename) in self.files.items():
            match = True
            for k, v in query.items():
                if k.startswith("metadata."):
                    sub_k = k[len("metadata.") :]
                    if isinstance(v, dict) and "$in" in v:
                        if meta.get(sub_k) not in v["$in"]:
                            match = False
                            break
                    elif meta.get(sub_k) != v:
                        match = False
                        break
            if match:
                docs.append({"_id": oid, "length": len(data), "metadata": dict(meta), "filename": filename})

        class _Cursor:
            def __init__(self, items):
                self._items = items

            async def to_list(self, length=None):
                return list(self._items)

        return _Cursor(docs)

    async def delete(self, file_id: ObjectId):
        self.files.pop(file_id, None)


async def _create_user(name: str) -> User:
    user = User(
        first_name=name,
        last_name="TestUser",
        email=f"del_{name.lower()}_{uuid.uuid4().hex[:8]}@test.com",
        skills_teaching=[TeachingSkill(skill_name="Python")],
    )
    await user.insert()
    return user


async def _create_live_session(
    teacher: User,
    learner: User,
    scheduled_time: datetime.datetime,
    status: str = "scheduled",
    **extra,
) -> LiveSession:
    ls = LiveSession(
        teacher_id=teacher.id,
        student_id=learner.id,
        skill="Python",
        title="Python Session",
        scheduled_time=scheduled_time,
        status=status,
        room_id=f"room_{uuid.uuid4().hex[:8]}",
        **extra,
    )
    await ls.insert()
    return ls


# -----------------------------------------------------------------------------
# 1. Date range conversion & IST boundary tests
# -----------------------------------------------------------------------------
def test_date_range_conversion_ist_boundaries():
    """Verify conversion of 2026-11-17 IST into UTC range [start, end) and test boundary instants."""
    utc_start, utc_end, tz = compute_utc_range_for_date("2026-11-17", "Asia/Kolkata")

    # In UTC: 2026-11-16 18:30:00Z to 2026-11-17 18:30:00Z
    assert utc_start == datetime.datetime(2026, 11, 16, 18, 30, 0, tzinfo=datetime.timezone.utc)
    assert utc_end == datetime.datetime(2026, 11, 17, 18, 30, 0, tzinfo=datetime.timezone.utc)

    start_naive = utc_start.replace(tzinfo=None)
    end_naive = utc_end.replace(tzinfo=None)

    def is_in_range(dt_str: str) -> bool:
        # e.g. "2026-11-16T18:29:59Z"
        dt = datetime.datetime.fromisoformat(dt_str.replace("Z", "+00:00")).replace(tzinfo=None)
        return start_naive <= dt < end_naive

    # Exact boundary checks required by prompt:
    # 2026-11-16T18:29:59Z excluded
    assert is_in_range("2026-11-16T18:29:59Z") is False
    # 2026-11-16T18:30:00Z included
    assert is_in_range("2026-11-16T18:30:00Z") is True
    # 2026-11-17T18:29:59Z included
    assert is_in_range("2026-11-17T18:29:59Z") is True
    # 2026-11-17T18:30:00Z excluded
    assert is_in_range("2026-11-17T18:30:00Z") is False


def test_date_parser_rejects_invalid_inputs():
    with pytest.raises(ValueError):
        parse_and_validate_date("all")
    with pytest.raises(ValueError):
        parse_and_validate_date("2026-11-*")
    with pytest.raises(ValueError):
        parse_and_validate_date("2026-11-17T00:00:00")
    with pytest.raises(ValueError):
        parse_and_validate_date("invalid-date")


# -----------------------------------------------------------------------------
# 2. Dry run makes no changes
# -----------------------------------------------------------------------------
def test_dry_run_makes_no_changes():
    async def _test():
        teacher = await _create_user("DryT")
        learner = await _create_user("DryL")
        dt = datetime.datetime(2026, 11, 16, 20, 0, 0)  # within 2026-11-17 IST
        session = await _create_live_session(teacher, learner, dt, status="completed")

        args = argparse.Namespace(
            date="2026-11-17",
            tz="Asia/Kolkata",
            status=None,
            confirm=False,  # DRY RUN
            soft=False,
            include_related=True,
            include_reviews=False,
            force_live=False,
            max_delete=None,
            yes=True,
            archive_dir=None,
        )

        code = await run_maintenance(args)
        assert code == 0

        # Verify session still exists in database
        check = await LiveSession.get(session.id)
        assert check is not None
        assert check.status == "completed"

    run(_test())


# -----------------------------------------------------------------------------
# 3. Live status skipped by default unless --force-live
# -----------------------------------------------------------------------------
def test_live_status_skipped_by_default():
    async def _test():
        teacher = await _create_user("LiveT")
        learner = await _create_user("LiveL")
        dt = datetime.datetime(2026, 11, 16, 21, 0, 0)

        live_sess = await _create_live_session(teacher, learner, dt, status="live")
        sched_sess = await _create_live_session(teacher, learner, dt, status="scheduled")

        with tempfile.TemporaryDirectory() as tmp_archive:
            args = argparse.Namespace(
                date="2026-11-17",
                tz="Asia/Kolkata",
                status=None,
                confirm=True,
                soft=False,
                include_related=False,
                include_reviews=False,
                force_live=False,  # live protected
                max_delete=None,
                yes=True,
                archive_dir=tmp_archive,
            )

            code = await run_maintenance(args)
            assert code == 0

            # Live session MUST be preserved
            check_live = await LiveSession.get(live_sess.id)
            assert check_live is not None
            assert check_live.status == "live"

            # Scheduled session deleted
            check_sched = await LiveSession.get(sched_sess.id)
            assert check_sched is None

    run(_test())


# -----------------------------------------------------------------------------
# 4. Max delete safety guard
# -----------------------------------------------------------------------------
def test_max_delete_safety_guard(monkeypatch):
    async def _test():
        teacher = await _create_user("CapT")
        learner = await _create_user("CapL")
        dt = datetime.datetime(2026, 11, 16, 22, 0, 0)
        await _create_live_session(teacher, learner, dt, status="completed")

        class MockCursor:
            async def to_list(self, length=None):
                docs = []
                for i in range(55):
                    docs.append({
                        "_id": ObjectId(),
                        "teacher_id": teacher.id,
                        "student_id": learner.id,
                        "skill": f"Python {i}",
                        "scheduled_time": dt,
                        "status": "completed",
                    })
                return docs

        real_coll = LiveSession.get_motor_collection()

        class MockColl:
            def find(self, *args, **kwargs):
                return MockCursor()

            def __getattr__(self, name):
                return getattr(real_coll, name)

        monkeypatch.setattr(LiveSession, "get_motor_collection", classmethod(lambda cls: MockColl()))

        args = argparse.Namespace(
            date="2026-11-17",
            tz="Asia/Kolkata",
            status=None,
            confirm=True,
            soft=False,
            include_related=False,
            include_reviews=False,
            force_live=False,
            max_delete=None,  # Not provided when > 50
            yes=True,
            archive_dir=None,
        )

        code = await run_maintenance(args)
        assert code == 1  # Aborted by safety guard

    run(_test())


# -----------------------------------------------------------------------------
# 5. Archive written before deletion
# -----------------------------------------------------------------------------
def test_archive_written_before_deletion():
    async def _test():
        teacher = await _create_user("ArchT")
        learner = await _create_user("ArchL")
        dt = datetime.datetime(2026, 11, 16, 23, 0, 0)
        session = await _create_live_session(teacher, learner, dt, status="scheduled")

        with tempfile.TemporaryDirectory() as tmp_archive:
            args = argparse.Namespace(
                date="2026-11-17",
                tz="Asia/Kolkata",
                status=None,
                confirm=True,
                soft=False,
                include_related=False,
                include_reviews=False,
                force_live=False,
                max_delete=None,
                yes=True,
                archive_dir=tmp_archive,
            )

            code = await run_maintenance(args)
            assert code == 0

            # Verify archive file exists in tmp_archive and contains session.id
            archive_files = list(Path(tmp_archive).glob("live_sessions_2026-11-17_*.json"))
            assert len(archive_files) == 1
            content = archive_files[0].read_text(encoding="utf-8")
            assert str(session.id) in content

            # Verify session was deleted
            check = await LiveSession.get(session.id)
            assert check is None

    run(_test())


# -----------------------------------------------------------------------------
# 6. Related cleanup limited strictly to matched IDs
# -----------------------------------------------------------------------------
def test_related_cleanup_limited_to_matched_ids(monkeypatch):
    async def _test():
        teacher = await _create_user("RelT")
        learner = await _create_user("RelL")

        # Session A: on 2026-11-17 IST
        dt_a = datetime.datetime(2026, 11, 17, 2, 0, 0)
        session_a = await _create_live_session(teacher, learner, dt_a, status="completed")

        # Session B: on 2026-11-18 IST (different date!)
        dt_b = datetime.datetime(2026, 11, 18, 2, 0, 0)
        session_b = await _create_live_session(teacher, learner, dt_b, status="completed")

        mock_gridfs = _MockGridFS()
        monkeypatch.setattr("scripts.delete_sessions_by_date.get_gridfs_bucket", lambda: mock_gridfs)

        # Upload files for Session A
        fid_rec_a = await mock_gridfs.upload_from_stream(
            "rec_a.webm", b"REC_A", metadata={"session_id": str(session_a.id), "kind": "recording"}
        )
        session_a.recording_file_id = str(fid_rec_a)
        await session_a.save()

        # Upload files for Session B
        fid_rec_b = await mock_gridfs.upload_from_stream(
            "rec_b.webm", b"REC_B", metadata={"session_id": str(session_b.id), "kind": "recording"}
        )
        session_b.recording_file_id = str(fid_rec_b)
        await session_b.save()

        # Notifications for A and B
        notif_a = Notification(
            user_id=learner.id,
            type="session_scheduled",
            title="Session A",
            message="Test A",
            data={"live_session_id": str(session_a.id)},
        )
        await notif_a.insert()

        notif_b = Notification(
            user_id=learner.id,
            type="session_scheduled",
            title="Session B",
            message="Test B",
            data={"live_session_id": str(session_b.id)},
        )
        await notif_b.insert()

        with tempfile.TemporaryDirectory() as tmp_archive:
            args = argparse.Namespace(
                date="2026-11-17",
                tz="Asia/Kolkata",
                status=None,
                confirm=True,
                soft=False,
                include_related=True,
                include_reviews=False,
                force_live=False,
                max_delete=None,
                yes=True,
                archive_dir=tmp_archive,
            )

            code = await run_maintenance(args)
            assert code == 0

            # Session A & its related data MUST be deleted
            assert await LiveSession.get(session_a.id) is None
            assert fid_rec_a not in mock_gridfs.files
            assert await Notification.get(notif_a.id) is None

            # Session B & its related data MUST be 100% UNTOUCHED
            check_b = await LiveSession.get(session_b.id)
            assert check_b is not None
            assert fid_rec_b in mock_gridfs.files
            assert await Notification.get(notif_b.id) is not None

    run(_test())


# -----------------------------------------------------------------------------
# 7. Soft cancel mode
# -----------------------------------------------------------------------------
def test_soft_cancel_mode():
    async def _test():
        teacher = await _create_user("SoftT")
        learner = await _create_user("SoftL")
        dt = datetime.datetime(2026, 11, 17, 3, 0, 0)
        session = await _create_live_session(teacher, learner, dt, status="scheduled")

        with tempfile.TemporaryDirectory() as tmp_archive:
            args = argparse.Namespace(
                date="2026-11-17",
                tz="Asia/Kolkata",
                status=None,
                confirm=True,
                soft=True,  # Soft cancel
                include_related=False,
                include_reviews=False,
                force_live=False,
                max_delete=None,
                yes=True,
                archive_dir=tmp_archive,
            )

            code = await run_maintenance(args)
            assert code == 0

            refreshed = await LiveSession.get(session.id)
            assert refreshed is not None
            assert refreshed.status == "cancelled"

    run(_test())
