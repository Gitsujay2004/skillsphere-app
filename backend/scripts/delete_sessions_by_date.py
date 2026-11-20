#!/usr/bin/env python3
"""One-off maintenance script to delete or cancel LiveSession records for ONE specific calendar date.

Target date default timezone is Asia/Kolkata (IST).
The local calendar day is converted to a strict half-open UTC interval [utc_start, utc_end).
For example, for 2026-11-17 IST:
    Local: [2026-11-17 00:00:00, 2026-11-18 00:00:00) IST (+05:30)
    UTC:   [2026-11-16T18:30:00Z, 2026-11-17T18:30:00Z)

Safety guarantees:
1. DRY RUN by default: lists matched records and related data without modifying anything.
2. Only --confirm performs changes.
3. Sessions with status "live" are skipped by default unless --force-live is passed.
4. If matched count exceeds 50, --max-delete N is required.
5. Interactive prompt requires typing the target date (or pass --yes for non-interactive runs).
6. Full JSON archive written with bson.json_util before deletion.
7. Deletes strictly by exact matched _id list (never a broad query at delete time).
8. Assert every record's scheduled_time is strictly within [utc_start, utc_end).
9. Idempotent and resumable.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Optional

from bson import ObjectId, json_util

# Ensure backend root is on sys.path
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import get_gridfs_bucket, init_db
from app.models.live_session import LiveSession
from app.models.notification import Notification
from app.models.review import Review
from app.models.user import User
from app.services.rating import recalculate_skill_rating

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("delete_sessions_by_date")

ALLOWED_STATUSES = {"scheduled", "live", "completed", "cancelled", "expired"}


def parse_and_validate_date(date_str: str) -> datetime.date:
    """Validate and parse a strict YYYY-MM-DD date string."""
    cleaned = str(date_str or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        raise ValueError(
            f"Invalid date format '{date_str}'. Expected exact YYYY-MM-DD (e.g. 2026-11-17). "
            "Wildcards, ranges, and 'all' are strictly prohibited."
        )
    try:
        return datetime.date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid calendar date '{date_str}': {exc}") from exc


def resolve_timezone(tz_name: str) -> datetime.tzinfo:
    """Resolve an IANA timezone name or return a safe fixed offset for common aliases."""
    cleaned = str(tz_name or "").strip()
    try:
        import zoneinfo

        return zoneinfo.ZoneInfo(cleaned)
    except Exception:
        if cleaned in ("Asia/Kolkata", "Asia/Calcutta", "IST"):
            return datetime.timezone(datetime.timedelta(hours=5, minutes=30), name="IST")
        elif cleaned in ("UTC", "Etc/UTC", "Z"):
            return datetime.timezone.utc
        raise ValueError(
            f"Could not resolve timezone '{tz_name}'. Ensure tzdata is installed or specify a valid IANA timezone."
        )


def compute_utc_range_for_date(
    date_str: str, tz_name: str = "Asia/Kolkata"
) -> tuple[datetime.datetime, datetime.datetime, datetime.tzinfo]:
    """Compute the half-open UTC interval [start, end) for a given calendar date in a timezone."""
    target_date = parse_and_validate_date(date_str)
    tz = resolve_timezone(tz_name)

    local_start = datetime.datetime.combine(target_date, datetime.time.min, tzinfo=tz)
    local_end = datetime.datetime.combine(target_date + datetime.timedelta(days=1), datetime.time.min, tzinfo=tz)

    utc_start = local_start.astimezone(datetime.timezone.utc)
    utc_end = local_end.astimezone(datetime.timezone.utc)

    return utc_start, utc_end, tz


def verify_schema() -> str:
    """Verify that the LiveSession model contains the expected scheduled start time field."""
    field_name = "scheduled_time"
    if not hasattr(LiveSession, field_name):
        raise RuntimeError(
            f"Schema Error: LiveSession model does not have the expected '{field_name}' field. "
            "Refusing to proceed with maintenance."
        )
    return field_name


async def fetch_related_data_counts(
    matched_ids: list[ObjectId],
    sessions: list[LiveSession],
    bucket=None,
) -> dict[str, Any]:
    """Inspect and count all related data tied to the matched session IDs."""
    if not matched_ids:
        return {
            "recordings": 0,
            "chunks": 0,
            "notes_pdfs": 0,
            "snapshots": 0,
            "notifications": 0,
            "reviews": 0,
            "gridfs_file_ids": [],
            "notification_ids": [],
            "review_ids": [],
            "affected_teachers": set(),
        }

    id_strs = [str(sid) for sid in matched_ids]

    # 1. GridFS files
    gridfs_file_ids: set[ObjectId] = set()
    recording_count = 0
    chunk_count = 0
    snapshot_count = 0
    notes_pdf_count = 0

    if bucket is None:
        bucket = get_gridfs_bucket()

    find_fn = getattr(bucket, "find", None)
    if callable(find_fn):
        cursor = find_fn({"metadata.session_id": {"$in": id_strs}})
        files = cursor.to_list(length=None) if hasattr(cursor, "to_list") else cursor
        import inspect as _inspect

        if _inspect.isawaitable(files):
            files = await files
        for f in files or []:
            fid = f.get("_id")
            if fid:
                gridfs_file_ids.add(fid)
                kind = (f.get("metadata") or {}).get("kind")
                if kind == "recording":
                    recording_count += 1
                elif kind == "recording_chunk":
                    chunk_count += 1
                elif kind == "snapshot":
                    snapshot_count += 1

    # Also inspect fields on LiveSession instances directly
    for s in sessions:
        if s.recording_file_id:
            try:
                fid = ObjectId(s.recording_file_id)
                if fid not in gridfs_file_ids:
                    gridfs_file_ids.add(fid)
                    recording_count += 1
            except Exception:
                pass
        if s.notes_pdf_gridfs_id:
            try:
                fid = ObjectId(s.notes_pdf_gridfs_id)
                gridfs_file_ids.add(fid)
                notes_pdf_count += 1
            except Exception:
                pass
        for snap in s.screen_snapshots or []:
            fid_str = snap.get("file_id")
            if fid_str:
                try:
                    fid = ObjectId(fid_str)
                    if fid not in gridfs_file_ids:
                        gridfs_file_ids.add(fid)
                        snapshot_count += 1
                except Exception:
                    pass

    # 2. Notifications
    notif_col = Notification.get_motor_collection()
    notif_query = {
        "$or": [
            {"data.live_session_id": {"$in": id_strs}},
            {"data.session_id": {"$in": id_strs}},
        ]
    }
    notif_docs = await notif_col.find(notif_query, {"_id": 1}).to_list(length=None)
    notification_ids = [doc["_id"] for doc in (notif_docs or []) if "_id" in doc]

    # 3. Reviews
    review_col = Review.get_motor_collection()
    rev_docs = await review_col.find({"session_id": {"$in": matched_ids}}).to_list(length=None)
    review_ids = [doc["_id"] for doc in (rev_docs or []) if "_id" in doc]
    affected_teachers = {
        (str(doc.get("to_user_id")), str(doc.get("skill")))
        for doc in (rev_docs or [])
        if doc.get("to_user_id") and doc.get("skill")
    }

    return {
        "recordings": recording_count,
        "chunks": chunk_count,
        "notes_pdfs": notes_pdf_count,
        "snapshots": snapshot_count,
        "notifications": len(notification_ids),
        "reviews": len(review_ids),
        "gridfs_file_ids": list(gridfs_file_ids),
        "notification_ids": notification_ids,
        "review_ids": review_ids,
        "affected_teachers": affected_teachers,
    }


def format_table(
    sessions: list[LiveSession],
    user_map: dict[str, str],
    tz: datetime.tzinfo,
) -> str:
    """Format matched sessions into a clean aligned text table."""
    headers = [
        "Session ID",
        "Skill / Title",
        "Teacher",
        "Learner",
        "Scheduled (UTC)",
        "Scheduled (Local)",
        "Status",
        "Rec",
        "PDF",
        "Snaps",
    ]
    rows = []
    for s in sessions:
        t_name = user_map.get(str(s.teacher_id), str(s.teacher_id)[:10])
        l_name = user_map.get(str(s.student_id), str(s.student_id)[:10])
        title = s.title or s.skill or "Untitled"
        if len(title) > 24:
            title = title[:21] + "..."

        utc_dt = s.scheduled_time
        if utc_dt.tzinfo is not None:
            utc_dt = utc_dt.astimezone(datetime.timezone.utc)
        utc_str = utc_dt.strftime("%Y-%m-%d %H:%M:%S")

        local_dt = utc_dt.replace(tzinfo=datetime.timezone.utc).astimezone(tz)
        local_str = local_dt.strftime("%Y-%m-%d %H:%M:%S")

        rec_flag = "Yes" if s.recording_file_id else "No"
        pdf_flag = "Yes" if s.notes_pdf_gridfs_id else "No"
        snap_count = str(len(s.screen_snapshots or []))

        rows.append([
            str(s.id),
            title,
            t_name[:16],
            l_name[:16],
            utc_str,
            local_str,
            s.status,
            rec_flag,
            pdf_flag,
            snap_count,
        ])

    col_widths = [len(h) for h in headers]
    for row in rows:
        for i, val in enumerate(row):
            col_widths[i] = max(col_widths[i], len(val))

    def make_line(items):
        return " | ".join(items[i].ljust(col_widths[i]) for i in range(len(items)))

    separator = "-+-".join("-" * w for w in col_widths)

    out = [make_line(headers), separator]
    for row in rows:
        out.append(make_line(row))
    return "\n".join(out)


async def run_maintenance(args: argparse.Namespace) -> int:
    """Execute dry-run or confirmed deletion."""
    await init_db()
    scheduled_field = verify_schema()

    # 1. Parse date and compute UTC range
    try:
        utc_start, utc_end, tz = compute_utc_range_for_date(args.date, args.tz)
    except Exception as exc:
        logger.error("Date/Timezone error: %s", exc)
        return 1

    utc_start_naive = utc_start.replace(tzinfo=None)
    utc_end_naive = utc_end.replace(tzinfo=None)

    tz_label = getattr(tz, "key", str(tz))

    print("\n" + "=" * 90)
    print("SKILLSPHERE LIVE SESSION MAINTENANCE BY DATE")
    print("=" * 90)
    print(f"Target Date:        {args.date}")
    print(f"Timezone:           {tz_label}")
    print(f"Local Window:       {args.date} 00:00:00 to {args.date} 23:59:59.999999")
    print(f"Computed UTC Range: [{utc_start.isoformat()} <= {scheduled_field} < {utc_end.isoformat()})")
    print(f"Mode:               {'CONFIRMED EXECUTION' if args.confirm else 'DRY RUN (No changes will be made)'}")
    print(f"Action:             {'Soft cancel (status=cancelled)' if args.soft else 'Hard delete'}")
    print(f"Include Related:    {'YES' if args.include_related else 'NO (LiveSession records only)'}")
    print(f"Include Reviews:    {'YES (and recalculate rating)' if args.include_reviews else 'NO (Reviews preserved)'}")
    print("=" * 90 + "\n")

    # 2. Query matching sessions
    base_query: dict[str, Any] = {
        scheduled_field: {
            "$gte": utc_start_naive,
            "$lt": utc_end_naive,
        }
    }

    status_filter = None
    if args.status:
        statuses = [s.strip().lower() for s in args.status.split(",") if s.strip()]
        for s in statuses:
            if s not in ALLOWED_STATUSES:
                logger.error("Invalid status '%s'. Allowed statuses: %s", s, ", ".join(sorted(ALLOWED_STATUSES)))
                return 1
        status_filter = statuses
        base_query["status"] = {"$in": statuses}

    collection = LiveSession.get_motor_collection()
    raw_cursor = collection.find(base_query)
    raw_docs = await raw_cursor.to_list(length=None)

    all_found_sessions = [LiveSession(**doc) for doc in (raw_docs or [])]

    # Partition into matched vs skipped live sessions
    matched_sessions: list[LiveSession] = []
    skipped_live_sessions: list[LiveSession] = []

    for s in all_found_sessions:
        if s.status == "live" and not args.force_live:
            skipped_live_sessions.append(s)
        else:
            matched_sessions.append(s)

    matched_ids = [s.id for s in matched_sessions]

    # Safety assertion: assert EVERY matched session is strictly in range
    for s in matched_sessions:
        st = getattr(s, scheduled_field)
        if st.tzinfo is not None:
            st = st.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        assert utc_start_naive <= st < utc_end_naive, (
            f"FATAL SAFETY VIOLATION: Session {s.id} {scheduled_field}={st} is outside the range "
            f"[{utc_start_naive}, {utc_end_naive})! Aborting immediately."
        )

    # Resolve user names for friendly table
    user_ids = set()
    for s in all_found_sessions:
        if s.teacher_id:
            user_ids.add(s.teacher_id)
        if s.student_id:
            user_ids.add(s.student_id)

    user_map: dict[str, str] = {}
    if user_ids:
        users = await User.find({"_id": {"$in": list(user_ids)}}).to_list()
        for u in users:
            user_map[str(u.id)] = u.name

    # Related data counts
    bucket = get_gridfs_bucket()
    related = await fetch_related_data_counts(matched_ids, matched_sessions, bucket=bucket)

    # 3. Print Preview Table
    if matched_sessions:
        print("MATCHED SESSIONS:")
        print(format_table(matched_sessions, user_map, tz))
        print()
    else:
        print("No sessions matched the criteria for this calendar day.\n")

    if skipped_live_sessions:
        print("SKIPPED LIVE SESSIONS (Protected by default; pass --force-live to include):")
        print(format_table(skipped_live_sessions, user_map, tz))
        print()

    # Print Summary Counts
    status_counts: dict[str, int] = {}
    for s in matched_sessions:
        status_counts[s.status] = status_counts.get(s.status, 0) + 1

    print("-" * 50)
    print("TOTALS SUMMARY:")
    print(f"  Matched Sessions to {'Cancel' if args.soft else 'Delete'}: {len(matched_sessions)}")
    for st, c in sorted(status_counts.items()):
        print(f"    - Status '{st}': {c}")
    print(f"  Skipped 'live' Sessions:            {len(skipped_live_sessions)}")

    print("\nRELATED DATA (Affected if --include-related is set):")
    print(f"  GridFS Recording Files:             {related['recordings']}")
    print(f"  GridFS Recording Chunks:            {related['chunks']}")
    print(f"  GridFS Notes PDFs:                  {related['notes_pdfs']}")
    print(f"  GridFS Snapshot Images:             {related['snapshots']}")
    print(f"  Notification Documents:             {related['notifications']}")
    print(f"  Reviews Flagged (Protected):        {related['reviews']}")
    if related["reviews"] > 0:
        print("    [!] Safety Notice: Reviews directly affect teacher rating averages.")
        if args.include_reviews:
            print("        --include-reviews passed: Reviews will be deleted and ratings recomputed.")
        else:
            print("        Reviews will be PRESERVED. Pass --include-reviews only if rating recalculation is desired.")
    print("-" * 50 + "\n")

    # If DRY RUN, print next steps and exit
    if not args.confirm:
        print(">>> DRY RUN COMPLETE: 0 documents were modified or deleted. <<<")
        print("\nNEXT STEP: To perform the actual deletion, run with --confirm:")
        cmd_parts = ["python", "scripts/delete_sessions_by_date.py", f"--date {args.date}"]
        if args.tz != "Asia/Kolkata":
            cmd_parts.append(f"--tz {args.tz}")
        if args.status:
            cmd_parts.append(f"--status {args.status}")
        if args.include_related:
            cmd_parts.append("--include-related")
        if args.include_reviews:
            cmd_parts.append("--include-reviews")
        if args.force_live:
            cmd_parts.append("--force-live")
        if args.soft:
            cmd_parts.append("--soft")
        if len(matched_sessions) > 50:
            cmd_parts.append(f"--max-delete {len(matched_sessions)}")
        cmd_parts.append("--confirm")
        print("  " + " ".join(cmd_parts) + "\n")
        return 0

    # 4. Confirmation Safety Checks
    if len(matched_sessions) == 0:
        logger.info("Nothing to delete. Exiting.")
        return 0

    if len(matched_sessions) > 50:
        if args.max_delete is None or args.max_delete < len(matched_sessions):
            logger.error(
                "SAFETY GUARD TRIGGERED: Matched %d sessions, which exceeds the 50-session cap. "
                "You must explicitly provide --max-delete %d (or higher) to execute.",
                len(matched_sessions),
                len(matched_sessions),
            )
            return 1

    # Interactive confirmation prompt
    if not args.yes:
        print(f"WARNING: You are about to permanently {'cancel' if args.soft else 'delete'} {len(matched_sessions)} session(s).")
        prompt_val = input(f"Type the exact target date '{args.date}' to proceed: ").strip()
        if prompt_val != args.date:
            logger.warning("Confirmation aborted. Input '%s' did not match '%s'. No changes made.", prompt_val, args.date)
            return 1

    # 5. Archive before delete
    archive_dir = Path(args.archive_dir or (BACKEND_DIR / "scripts" / "_archive"))
    try:
        archive_dir.mkdir(parents=True, exist_ok=True)
        ts_now = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        archive_path = archive_dir / f"live_sessions_{args.date}_{ts_now}.json"

        # Fetch full raw BSON docs of matched sessions
        raw_matched_docs = [doc for doc in (raw_docs or []) if doc["_id"] in matched_ids]

        archive_content = {
            "metadata": {
                "date": args.date,
                "timezone": tz_label,
                "utc_range": [utc_start.isoformat(), utc_end.isoformat()],
                "archived_at": datetime.datetime.utcnow().isoformat() + "Z",
                "matched_count": len(raw_matched_docs),
                "is_soft": args.soft,
                "include_related": args.include_related,
            },
            "sessions": raw_matched_docs,
        }

        with open(archive_path, "w", encoding="utf-8") as af:
            af.write(json_util.dumps(archive_content, indent=2))

        if not archive_path.exists() or archive_path.stat().st_size == 0:
            raise RuntimeError(f"Archive verification failed: {archive_path} is empty or unwritten.")
        logger.info("Backup archive successfully written to: %s (%d bytes)", archive_path, archive_path.stat().st_size)
    except Exception as exc:
        logger.critical("ARCHIVE FAILED: %s. Aborting deletion to prevent unrecoverable data loss.", exc)
        return 1

    # 6. Execution: Soft Cancel or Hard Delete
    if args.soft:
        logger.info("Executing soft cancellation on %d session(s)...", len(matched_ids))
        res = await collection.update_many(
            {"_id": {"$in": matched_ids}},
            {"$set": {"status": "cancelled", "updated_at": datetime.datetime.utcnow()}},
        )
        logger.info("Updated %d LiveSession document(s) to status='cancelled'.", res.modified_count)
    else:
        logger.info("Executing deletion of %d LiveSession document(s)...", len(matched_ids))
        res = await collection.delete_many({"_id": {"$in": matched_ids}})
        logger.info("Deleted %d LiveSession document(s) from collection.", res.deleted_count)

    # 7. Related Data Cleanup
    deleted_related_counts = {
        "gridfs_files": 0,
        "notifications": 0,
        "reviews": 0,
    }

    if args.include_related and not args.soft:
        logger.info("Cleaning up related items for %d session(s)...", len(matched_ids))

        # Delete GridFS files
        delete_fn = getattr(bucket, "delete", None)
        if callable(delete_fn):
            for fid in related["gridfs_file_ids"]:
                try:
                    del_res = delete_fn(fid)
                    import inspect as _inspect

                    if _inspect.isawaitable(del_res):
                        await del_res
                    deleted_related_counts["gridfs_files"] += 1
                except Exception as exc:
                    logger.warning("Could not delete GridFS file %s: %s", fid, exc)

        # Delete Notifications
        if related["notification_ids"]:
            notif_col = Notification.get_motor_collection()
            n_res = await notif_col.delete_many({"_id": {"$in": related["notification_ids"]}})
            deleted_related_counts["notifications"] = n_res.deleted_count

        # Delete Reviews & Recalculate Ratings (only if explicit --include-reviews passed)
        if args.include_reviews and related["review_ids"]:
            rev_col = Review.get_motor_collection()
            r_res = await rev_col.delete_many({"_id": {"$in": related["review_ids"]}})
            deleted_related_counts["reviews"] = r_res.deleted_count
            logger.info("Deleted %d review(s). Recalculating teacher skill rating(s)...", r_res.deleted_count)
            for teacher_id_str, skill_name in related["affected_teachers"]:
                try:
                    new_avg = await recalculate_skill_rating(ObjectId(teacher_id_str), skill_name)
                    logger.info(
                        "Teacher %s rating for skill '%s' recomputed: new avg = %s",
                        teacher_id_str,
                        skill_name,
                        new_avg,
                    )
                except Exception as exc:
                    logger.warning("Failed to recalculate rating for teacher %s / %s: %s", teacher_id_str, skill_name, exc)

    # 8. Final Report
    print("\n" + "=" * 90)
    print("FINAL MAINTENANCE REPORT")
    print("=" * 90)
    print(f"Action:                 {'Cancelled' if args.soft else 'Deleted'}")
    print(f"Sessions Processed:     {len(matched_ids)}")
    if args.include_related and not args.soft:
        print(f"GridFS Files Removed:   {deleted_related_counts['gridfs_files']}")
        print(f"Notifications Removed:  {deleted_related_counts['notifications']}")
        print(f"Reviews Removed:        {deleted_related_counts['reviews']}")
    print(f"Skipped Live Sessions:  {len(skipped_live_sessions)}")
    print(f"Archive Backup File:    {archive_path}")
    print("=" * 90 + "\n")

    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Safe maintenance script to delete or cancel LiveSession records for a single calendar date."
    )
    parser.add_argument(
        "--date",
        required=True,
        help="Target calendar date in YYYY-MM-DD format (required, e.g. 2026-11-17).",
    )
    parser.add_argument(
        "--tz",
        default="Asia/Kolkata",
        help="Timezone for the calendar day boundary (default: Asia/Kolkata).",
    )
    parser.add_argument(
        "--status",
        default=None,
        help="Optional comma-separated status filter (e.g. scheduled,completed).",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Execute the modification. Without this flag, the script performs a DRY RUN only.",
    )
    parser.add_argument(
        "--soft",
        action="store_true",
        help="Admin-safe cancel mode: sets status='cancelled' instead of permanently deleting.",
    )
    parser.add_argument(
        "--include-related",
        action="store_true",
        help="Also remove GridFS files, chunks, snapshots, and notifications tied only to these sessions.",
    )
    parser.add_argument(
        "--include-reviews",
        action="store_true",
        help="Also delete reviews tied to these sessions and recalculate affected teacher skill ratings.",
    )
    parser.add_argument(
        "--force-live",
        action="store_true",
        help="Allow deleting sessions with status='live' (skipped by default).",
    )
    parser.add_argument(
        "--max-delete",
        type=int,
        default=None,
        help="Required safety cap override if matched count exceeds 50.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip interactive confirmation prompt (useful for scripted automation).",
    )
    parser.add_argument(
        "--archive-dir",
        default=None,
        help="Directory to save JSON archive backup (default: backend/scripts/_archive).",
    )
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    code = asyncio.run(run_maintenance(args))
    sys.exit(code)


if __name__ == "__main__":
    main()
