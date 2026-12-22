"""Read-only SQL over documented tables (the MCP ``vibesynergy_sql`` escape hatch).

Runs on a separate read-only SQLite connection with an authorizer that allows only SELECT
on the tables listed in ``TABLES`` (no writes, no ATTACH, no PRAGMA), a row limit, a time
limit, a size limit per value and one for the whole result. The dialect is SQLite's;
Parquet streams are not reachable from here.
"""

from __future__ import annotations

import itertools
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from vibesynergy import ai_view

TABLES: dict[str, str] = {
    "daily_unified": "One value per (date, metric) from the best source: subject_id, date "
    "(YYYY-MM-DD), metric, value, unit, source.",
    "daily_metric": "Every source's daily values: date, metric, source, value, unit.",
    "activity_unified": "One row per real-world activity: group_id, local_date, start_utc, "
    "sport, name, moving_s, elapsed_s, distance_m, ascent_m, avg_hr, max_hr, avg_power, "
    "norm_power, avg_speed (m/s), calories, training_load, stream_key, primary_source, "
    "sources (JSON).",
    "activity": "Per-source activities (source, source_id, …, extra JSON).",
    "activity_link": "Which per-source activity belongs to which group_id, and the rule.",
    "activity_lap": "Laps per source activity (activity_source_id, lap_index, …).",
    "activity_zone_time": "Seconds per HR/power zone per source activity.",
    "sleep_session": "Nights: source, local_date, start_utc, end_utc, duration_s, deep_s, "
    "light_s, rem_s, awake_s, score.",
    "sleep_stage": "Sleep stages: session_source_id, start_utc, end_utc, stage.",
    "body_measurement": "Timed measurements: measured_at (UTC), metric, value, unit, source.",
    "zone_set": "HR/power zones and Garmin CSS (kind css, mm/s) with valid_from dates (history).",
    "note": "Diary notes: id, start_date, end_date, activity_id, text, tags (JSON list), "
    "source, created_at.",
    "checkin": "Morning check-ins: date, sleep_quality, soreness, mood, stress, motivation "
    "(1-5; soreness and stress 1 = none), note.",
    "injury": "Injuries: id, body_part, side, kind, title, onset, status, resolved_on, notes.",
    "injury_log": "Worst pain per injury and day: injury_id, date, pain (0-10, the maximum), "
    "timing, affects_movement, note; the pattern (#328, NULL = unknown): pain_rest, "
    "pain_movement, pain_exercise, pain_exercise_sport, pain_after, pain_night, frequency, "
    "duration, character (JSON list), provoking (JSON list), course.",
}
MAX_VALUE_BYTES = 1_000_000  # one value (a string or blob SQLite builds)
MAX_RESULT_BYTES = 20_000_000  # all values of the result together, roughly
_FETCH_BATCH = 100
_TOKEN = re.compile(
    r"--[^\n]*|/\*.*?(?:\*/|\Z)|'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|`(?:[^`]|``)*`|\[[^\]]*\]"
    r"|\w+|\S",
    re.DOTALL,
)
_ALLOWED_FUNCTIONS_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION}


def run(db_path: Path, query: str, *, limit: int = 200, timeout_s: float = 10.0) -> dict[str, Any]:
    if ";" in query.strip().rstrip(";"):
        raise ValueError("one statement only")
    if _names_main(query):
        raise ValueError("name a table without its schema: activity, not main.activity")
    limit = max(1, limit)  # fetchmany(0) would return every row
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        # No single value larger than this: a query cannot build a huge string in the service.
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
        ai_view.install(conn)  # the bare table names now hide the data read from Strava's API
        conn.set_authorizer(_authorizer)
        deadline = time.monotonic() + timeout_s
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
        try:
            cursor = conn.execute(query)
        except sqlite3.DatabaseError as exc:
            raise ValueError(
                f"{exc}. Tables: {', '.join(TABLES)} (see vibesynergy_schema)"
            ) from exc
        columns = [d[0] for d in cursor.description or []]
        rows, truncated = _fetch(cursor, limit)
    finally:
        conn.close()
    return {"columns": columns, "rows": rows, "truncated": truncated}


def _fetch(cursor: sqlite3.Cursor, limit: int) -> tuple[list[list[Any]], bool]:
    """Up to ``limit`` rows, stopping early (truncated) once the values together pass
    ``MAX_RESULT_BYTES``: 5,000 rows of 1 MB each would not fit in the service."""
    rows: list[list[Any]] = []
    total = 0
    while batch := cursor.fetchmany(_FETCH_BATCH):
        for row in batch:
            if len(rows) == limit:
                return rows, True
            total += sum(_size(value) for value in row)
            if total > MAX_RESULT_BYTES:
                return rows, True
            rows.append(list(row))
    return rows, False


def _size(value: Any) -> int:
    if isinstance(value, str | bytes):
        return len(value) + 8
    return 8


def _names_main(query: str) -> bool:
    """Whether the query names the schema "main": the one way to a table behind its view. Read
    as SQLite reads it, with quotes and comments; any quoted form can be a name."""
    tokens = [t for t in _TOKEN.findall(query) if not t.startswith(("--", "/*"))]
    return any(
        name.strip("'\"`[]").casefold() == "main" and dot == "."
        for name, dot in itertools.pairwise(tokens)
    )


def _authorizer(
    action: int, arg1: str | None, arg2: str | None, db: str | None, inside: str | None
) -> int:
    if action in _ALLOWED_FUNCTIONS_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        # arg1 = table; allow documented tables and SQLite's own CTE/subquery scratch tables.
        # The views of ``ai_view`` read their own tables and no other: ``inside`` names the view,
        # but also a CTE that a query gives that name (hence ``_names_main`` too).
        if arg1 in ai_view.READS.get(inside or "", ()):
            return sqlite3.SQLITE_OK
        if arg1 and (arg1.startswith("sqlite_") or (arg1 in ai_view.VIEWS and arg1 not in TABLES)):
            return sqlite3.SQLITE_DENY
        if not db or db == "temp":
            return sqlite3.SQLITE_OK
        allowed = arg1 in TABLES and arg1 not in ai_view.VIEWS
        return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_DENY
