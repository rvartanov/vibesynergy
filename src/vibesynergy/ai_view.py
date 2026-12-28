"""What an AI sees: the archive without the data read from Strava's API.

Strava's API policy does not allow data read from its API in the context of an AI model. So
the AI coach and the MCP server never work with the runtime itself but with ``runtime(rt)``:
the same runtime with an engine whose connections hide those rows. The portal, publishing and
sync keep the full runtime. The athlete's own Strava account export (source
``strava_export``) is not API data and stays visible.

How it works. Every connection of the AI engine gets temporary views (``VIEWS``) with the
names of the tables that hold Strava data. SQLite looks up a bare table name in the temporary
schema first, so each query, present or future, reads the view without knowing about it. A
view cannot be written to: the target of an INSERT, UPDATE or DELETE is therefore sent to the
real table (``main.<table>``) before it runs. ``activity_unified`` is a merge of all copies of
a workout: for one with a copy from Strava's API the view gives the row of
``activity_unified_ai``, which ``derive.unify`` builds next to it from the other copies. A
workout that is only on Strava has no such row and does not exist for an AI.

``coach_runner.runner`` refuses to make a model client for a runtime that is not this view, so
a new AI task that forgets it fails instead of sending the data.

Code that talks to Strava for the athlete (publishing, the text sync) needs the real rows:
it takes ``full(rt)`` or ``full_engine(engine)``.
"""

from __future__ import annotations

import functools
import logging
import re
import sqlite3
import threading
from collections.abc import Callable
from typing import Any

from sqlalchemy import JSON, Engine, bindparam, event, text

from vibesynergy.store.schema import activity_unified

log = logging.getLogger(__name__)

HIDDEN = "strava"  # the source id of the API; the account export is "strava_export"

_FROM_API = "sources LIKE '%\"strava:%'"  # a JSON list: ["garmin:1", "strava:2"]

# By name: the order of the columns differs between databases (some were added later).
_MERGED = ", ".join(c.name for c in activity_unified.columns)

# Workouts of which an AI does not see the recording itself.
_OTHER_STREAM = f"""SELECT u.group_id FROM main.activity_unified u
    LEFT JOIN main.activity_unified_ai a ON a.group_id = u.group_id
    WHERE u.{_FROM_API} AND (a.group_id IS NULL OR u.stream_key IS NOT a.stream_key)"""

# Workouts of which Strava's copy filled a gap that the training load is computed from.
_LOAD_INPUTS = (
    "sport", "elapsed_s", "moving_s", "avg_hr", "avg_power", "norm_power", "avg_speed",
    "stream_key", "local_date",
)  # fmt: skip
_OTHER_LOAD = f"""SELECT u.group_id FROM main.activity_unified u
    LEFT JOIN main.activity_unified_ai a ON a.group_id = u.group_id
    WHERE u.{_FROM_API} AND (a.group_id IS NULL
        OR {" OR ".join(f"u.{c} IS NOT a.{c}" for c in _LOAD_INPUTS)})"""

# Per table what an AI sees of it. No helper views: the SQL tool cannot tell one from a CTE.
VIEWS: dict[str, str] = {
    "raw_item": "SELECT * FROM main.raw_item WHERE source <> 'strava'",
    "activity": "SELECT * FROM main.activity WHERE source <> 'strava'",
    "activity_lap": "SELECT * FROM main.activity_lap WHERE source <> 'strava'",
    "activity_zone_time": "SELECT * FROM main.activity_zone_time WHERE source <> 'strava'",
    "activity_unified": f"SELECT {_MERGED} FROM main.activity_unified "
    f"WHERE NOT {_FROM_API} UNION ALL SELECT {_MERGED} FROM main.activity_unified_ai",
    # A Strava id still leads to its workout (stored references use it), if there is one left.
    "activity_link": "SELECT * FROM main.activity_link WHERE group_id IN "
    "(SELECT group_id FROM temp.activity_unified)",
    # Computed from the workout: only when nothing of Strava's went into it.
    "activity_load": f"SELECT * FROM main.activity_load WHERE group_id NOT IN ({_OTHER_LOAD})",
    "activity_zone_own": "SELECT * FROM main.activity_zone_own WHERE group_id NOT IN "
    f"({_OTHER_STREAM})",
    "daily_metric": "SELECT * FROM main.daily_metric WHERE source <> 'strava'",
    "daily_unified": "SELECT * FROM main.daily_unified WHERE source <> 'strava'",
    # The diary import makes one note per Strava activity (source_ref), from the API's
    # description or the export's. Without the API's copy, or when both say the same, the
    # text is the export's.
    "note": """
        SELECT * FROM main.note n WHERE n.source <> 'strava'
        OR NOT EXISTS (SELECT 1 FROM main.activity a
            WHERE a.source = 'strava' AND a.source_id = n.source_ref
              AND json_extract(a.extra, '$.description') IS NOT NULL)
           AND EXISTS (SELECT 1 FROM main.activity e
            WHERE e.source = 'strava_export' AND e.source_id = n.source_ref
              AND coalesce(json_extract(e.extra, '$.description'),
                json_extract(e.extra, '$.private_note')) IS NOT NULL)
        OR EXISTS (SELECT 1 FROM main.activity a
            JOIN main.activity e ON e.source = 'strava_export' AND e.source_id = a.source_id
            WHERE a.source = 'strava' AND a.source_id = n.source_ref
              AND json_extract(a.extra, '$.description') = json_extract(e.extra, '$.description'))
    """,
    # The text before a change can be Strava's too: it stays only when it is a visible one.
    # A restored version of a Strava text is that text again.
    "workout_text": """
        SELECT w.id, w.group_id, w.field, w.text,
            CASE WHEN w.old_text = '' OR EXISTS (SELECT 1 FROM main.workout_text v
                WHERE v.source <> 'strava' AND v.kind <> 'restore' AND v.group_id = w.group_id
                  AND v.field = w.field AND v.text = w.old_text)
            THEN w.old_text END AS old_text,
            w.source, w.kind, w.author, w.restored_from, w.at
        FROM main.workout_text w WHERE w.source <> 'strava'
        AND NOT EXISTS (SELECT 1 FROM main.workout_text s
            WHERE s.id = w.restored_from AND s.source = 'strava')
    """,
    "gear_change": "SELECT * FROM main.gear_change WHERE source <> 'strava'",
    # Photos read from Strava; the row does not say whether the API or the export had it.
    "media_item": "SELECT * FROM main.media_item WHERE source <> 'strava'",
    "activity_latency": "SELECT * FROM main.activity_latency WHERE source <> 'strava'",
}

# The tables each view reads, for the authorizer of the SQL tool (``query.sql``).
READS: dict[str, frozenset[str]] = {
    name: frozenset(re.findall(r"\b(?:main|temp)\.(\w+)", query)) for name, query in VIEWS.items()
}

_WRITE = re.compile(
    r"^(\s*(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)\s+)"
    r'"?(' + "|".join(VIEWS) + r')"?(?=[\s(])',
    re.IGNORECASE,
)

# Attributes of an engine.
_AI, _FULL = "vibesynergy_ai_engine", "vibesynergy_full_engine"
_LOAD = "vibesynergy_load_from"
_LOCK = threading.Lock()


def install(conn: sqlite3.Connection) -> None:
    """Make the views on one SQLite connection."""
    for name, query in VIEWS.items():
        conn.execute(f'CREATE TEMP VIEW IF NOT EXISTS "{name}" AS {query}')


def engine(source: Any) -> Any:
    """The AI's engine for ``source``. The AI's engine itself, and anything that is not an
    engine (an open snapshot, None), comes back as it is."""
    if not isinstance(source, Engine):
        return source
    with _LOCK:
        if hasattr(source, _FULL):
            return source
        found = getattr(source, _AI, None)
        if found is None:
            found = _open(source)
            setattr(found, _FULL, source)
            setattr(source, _AI, found)
        return found


def _open(source: Engine) -> Engine:
    from pathlib import Path

    from vibesynergy.query import gear_cache
    from vibesynergy.store import db

    found = db.create_db_engine(Path(str(source.url.database)))
    event.listen(found, "connect", lambda dbapi_conn, _record: install(dbapi_conn))

    @event.listens_for(found, "before_cursor_execute", retval=True)
    def _to_the_table(_conn, _cursor, statement, parameters, _context, _many):
        return _WRITE.sub(r"\1main.\2", statement), parameters

    gear_cache.watch(source)
    gear_cache.watch(found)
    return found


def dispose(source: Engine) -> None:
    """Close the AI's connections, if any were opened."""
    if (found := getattr(source, _AI, None)) is not None:
        found.dispose()


def full_engine(source: Any) -> Any:
    """The engine with everything in it, for code that talks to Strava for the athlete."""
    return getattr(source, _FULL, source) if isinstance(source, Engine) else source


def sees_raw(source: Engine, origin: str) -> bool:
    """Whether a reader with this engine sees the archived items of ``origin``: the view of
    ``raw_item`` above, for counts that were made over the full engine."""
    return full_engine(source) is source or origin != HIDDEN


def copies(source: Any, groups: list[str]) -> dict[str, list[str]]:
    """Every copy (``source:source_id``) of these workouts, the hidden ones too: what the
    athlete entered in VibeSynergy (effort, gear) can be stored under any of them. ``source``
    is an engine or an open snapshot."""
    query = (
        text("SELECT group_id, sources FROM main.activity_unified WHERE group_id IN :groups")
        .bindparams(bindparam("groups", expanding=True))
        .columns(sources=JSON)
    )
    with source.connect() as conn:
        rows = conn.execute(query, {"groups": groups}).all()
    return {group: list(sources) for group, sources in rows}


def same_load(source: Any, groups: list[str]) -> set[str]:
    """The workouts of which the training load is the same for an AI as for the athlete: what
    an AI's read computes for the others is not stored, since the portal reads that table."""
    if full_engine(source) is source:
        return set(groups)
    with source.connect() as conn:
        other = set(conn.execute(text(_OTHER_LOAD)).scalars())
    return set(groups) - other


def load_from(source: Any) -> tuple[dict[str, Any] | None, Any]:
    """For an AI's engine, or a snapshot read over it, the athlete's settings and the streams:
    a load it may not read as stored is computed anew, from the same as the portal's. Without
    an AI: ``(None, None)``."""
    own = source if isinstance(source, Engine) else getattr(source, "conn", None)
    return getattr(getattr(own, "engine", None), _LOAD, (None, None))


def fill(rt: Any) -> bool:
    """Right after the migration that added ``activity_unified_ai``: build it now instead of
    after the next sync, so an AI does not miss workouts until then. A failure is logged; the
    next sync builds it."""
    whole = full(rt)
    try:
        with whole.engine.connect() as conn:
            waiting = conn.scalar(
                text(
                    f"SELECT EXISTS (SELECT 1 FROM activity_unified WHERE {_FROM_API} "
                    "AND json_array_length(sources) > 1) "
                    "AND EXISTS (SELECT 1 FROM activity WHERE source = 'strava') "
                    "AND NOT EXISTS (SELECT 1 FROM activity_unified_ai)"
                )
            )
        if waiting:
            from vibesynergy.query import best_source

            best_source.rebuild(whole.engine, whole.settings)
    except Exception:
        log.exception("building the workouts for the AI coach failed; the next sync does it")
        return False
    return bool(waiting)


class AiRuntime:
    """``Runtime`` with the AI's engine and raw store; all the rest is the full runtime's,
    so sync, jobs and the rebuild after a write see every row."""

    def __init__(self, whole: Any) -> None:
        from vibesynergy.store.raw import RawStore

        self.full = whole
        self.engine = engine(whole.engine)
        athlete = getattr(getattr(whole, "settings", None), "athlete", None)
        setattr(self.engine, _LOAD, (athlete, getattr(whole, "parquet", None)))
        raw = getattr(whole, "raw", None)
        self.raw = RawStore(self.engine, raw.blobs) if isinstance(raw, RawStore) else raw

    def __getattr__(self, name: str) -> Any:
        return getattr(self.__dict__["full"], name)


def runtime(rt: Any) -> Any:
    """The runtime an AI works with. One without a database (the tool list) stays as it is."""
    if isinstance(rt, AiRuntime) or not isinstance(getattr(rt, "engine", None), Engine):
        return rt
    return AiRuntime(rt)


def full(rt: Any) -> Any:
    return rt.full if isinstance(rt, AiRuntime) else rt


def is_ai(rt: Any) -> bool:
    """Whether ``rt`` may be the source of a model's context."""
    return isinstance(rt, AiRuntime) or not isinstance(getattr(rt, "engine", None), Engine)


def only[**P, T](fn: Callable[P, T]) -> Callable[P, T]:
    """For a function that takes a runtime or engine first and gathers what an AI reads, or
    compares it with what one read: it always works on the AI's view."""

    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        first: Any = args[0]
        seen = engine(first) if isinstance(first, Engine) else runtime(first)
        return fn(seen, *args[1:], **kwargs)  # type: ignore[arg-type]

    return wrapper
