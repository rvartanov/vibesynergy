"""One model for calendar items, phase d1: ``race`` becomes ``calendar_item`` (#424).

The storage step of "one model for calendar items" (the maintainer's decision of 08-12-2026):

- **Rename.** Table ``race`` is now ``calendar_item``, with the same rows and ids (nothing is
  copied); its indexes follow the new name (``ix_calendar_item_date``,
  ``ix_calendar_item_series_id``).
- **Origin.** ``origin`` used to say where a row came from (``vibesynergy``, ``migrated``,
  ``import``, ``fixed_moment``, ``runsynergy``). It now says who made the item, as the
  calendar shows it: ``own`` (the athlete), ``coach`` (the AI coach), ``runsynergy`` (the
  RunSynergy sync) or ``plan`` (the plan: a fixed moment the plan builder turned into a
  repeating event). The mapping:

  - ``runsynergy`` stays ``runsynergy``;
  - ``fixed_moment`` becomes ``plan``;
  - ``vibesynergy`` becomes ``coach`` when the first stored add of the item (``audit_log``,
    action ``race.add``) was written by an AI app (author ``client:…`` or one of the older
    AI authors ``ai_coach``, ``ai``, ``claude``, ``mcp``), else ``own``;
  - ``migrated`` (moved from the Garmin and intervals.icu calendars by 0053), ``import``
    and anything else become ``own``: the athlete put them there;
  - a date of a repeating item changed on its own takes its series' origin.

  No code reads the old values any more, so they are not kept in a column of their own. A
  hand-made item that the RunSynergy sync linked to a training keeps ``own``: the sync
  tells its own items (which it may remove) from linked ones by this value; the item is
  shown as ``runsynergy`` while the link lasts (``race_events.shown_origin``).
- **The workout link.** New column ``workout_id``: the planned session (``plan_session.id``)
  that is the item's workout, or null. Until now the link was guessed on every read
  (``race_events.session_states``); this fills it once from that same guess: for every item
  that carries a workout (``session``), the planned session of the plan VibeSynergy leads
  on the item's date, of the same sport family, not taken from a template or a concept
  plan, the one with the item's name first, then by id. A date of a repeating item that
  has no row of its own keeps its link on the series row, in ``links["workouts"]`` by date,
  because giving such a date a row would freeze it against later changes to the whole
  series. A session is linked to one item at most.

Planned sessions do not get rows here (phase d2/d3). A backup is made before migrations by
``vibesynergy update`` and by ``vibesynergy db upgrade --backup`` (the container start).

Downgrade: the table and indexes get their old names back, ``workout_id`` and the
``links["workouts"]`` maps go, and the origin maps back (``plan`` to ``fixed_moment``,
``runsynergy`` stays, ``own`` and ``coach`` to ``vibesynergy``; ``migrated`` and ``import``
are not told apart any more, nothing read them).

Revision ID: 0104
Revises: 0103
"""

import json
import re
from datetime import date, timedelta

import sqlalchemy as sa
from alembic import op

revision = "0104"
down_revision = "0103"
branch_labels = None
depends_on = None

AI_AUTHORS = ("ai_coach", "ai", "claude", "mcp")
# ``plan.family`` as it was when this ran: the sport family of a planned session.
FAMILIES = (
    ("run", ("run", "trail", "treadmill")),
    ("ride", ("cycl", "bik", "ride")),
    ("swim", ("swim",)),
    ("core", ("core", "kern", "stabili")),
    ("mobility", ("mobility", "mobiliteit", "yoga", "pilates", "stretch")),
    ("strength", ("strength", "training", "fitness", "gym")),
    ("walk", ("walk", "hik")),
)
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def _json(value):
    if isinstance(value, str):
        return json.loads(value) if value else None
    return value


def _day(value) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _family(sport: str | None) -> str | None:
    text = (sport or "").lower()
    return next((name for name, words in FAMILIES if any(w in text for w in words)), None)


def _key(value: str | None) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (value or "").casefold()))


def _ai(author: str | None) -> bool:
    author = author or ""
    return author.startswith("client:") or author in AI_AUTHORS


def _series_dates(rule: dict, start: date, since: date, until: date) -> list[date]:
    """``race_series.dates`` as it was when this ran: weekly on ``byday`` every
    ``interval`` weeks from the Monday of ``start``, up to ``until``, without ``exdates``."""
    interval = int(rule.get("interval") or 1)
    days = sorted(WEEKDAYS.index(d) for d in rule.get("byday") or () if d in WEEKDAYS)
    skipped = set(rule.get("exdates") or ())
    last = until
    if rule.get("until"):
        last = min(last, date.fromisoformat(str(rule["until"])[:10]))
    first = max(since, start)
    out: list[date] = []
    if not days or first > last:
        return out
    anchor = start - timedelta(days=start.weekday())
    week = first - timedelta(days=first.weekday())
    skip = ((week - anchor).days // 7) % interval
    if skip:
        week += timedelta(weeks=interval - skip)
    while week <= last:
        for wd in days:
            day = week + timedelta(days=wd)
            if first <= day <= last and day.isoformat() not in skipped:
                out.append(day)
        week += timedelta(weeks=interval)
    return out


def _origins(conn) -> None:
    rows = conn.execute(sa.text("SELECT id, origin, series_id FROM calendar_item")).all()
    first_author: dict[str, str | None] = {}
    for target, author in conn.execute(
        sa.text(
            "SELECT target, author FROM audit_log WHERE action = 'race.add' "
            "AND target LIKE 'race:%' ORDER BY id"
        )
    ):
        first_author.setdefault(str(target)[len("race:") :], author)
    mapped: dict[str, str] = {}
    for ident, origin, _series in rows:
        if origin == "runsynergy":
            mapped[ident] = "runsynergy"
        elif origin == "fixed_moment":
            mapped[ident] = "plan"
        elif origin == "vibesynergy" and _ai(first_author.get(ident)):
            mapped[ident] = "coach"
        else:
            mapped[ident] = "own"
    for ident, _origin, series in rows:
        if series and series in mapped:
            mapped[ident] = mapped[series]
    for ident, value in mapped.items():
        conn.execute(
            sa.text("UPDATE calendar_item SET origin = :o WHERE id = :i"), {"o": value, "i": ident}
        )


def _links(conn) -> None:
    """Fill ``workout_id`` (and a series' ``links["workouts"]``) from the read-time guess."""
    lead = conn.execute(
        sa.text("SELECT id, status FROM plan ORDER BY updated_at DESC LIMIT 1")
    ).first()
    if lead is None or lead.status != "leading":
        return
    sessions: dict[date, list[dict]] = {}
    for sid, day, name, sport, workout in conn.execute(
        sa.text(
            "SELECT id, date, name, sport, workout FROM plan_session "
            "WHERE plan_id = :p AND status = 'planned'"
        ),
        {"p": lead.id},
    ):
        workout = _json(workout) or {}
        if workout.get("template") or workout.get("origin") == "concept":
            continue  # the builder's or a concept's session, not an item's
        sessions.setdefault(_day(day), []).append(
            {"id": str(sid), "name": name, "family": _family(sport) or (sport or "").lower()}
        )
    if not sessions:
        return
    items = [
        dict(r._mapping)
        for r in conn.execute(
            sa.text(
                "SELECT id, name, date, repeat, series_id, occurrence, session, links "
                "FROM calendar_item WHERE deleted_at IS NULL ORDER BY date, id"
            )
        )
    ]
    taken: set[str] = set()

    def pick(day: date, name: str, session: dict) -> str | None:
        fam = _family(session.get("sport")) or session.get("sport")
        same = [s for s in sessions.get(day, []) if s["family"] == fam and s["id"] not in taken]
        same.sort(key=lambda s: (_key(s["name"]) != _key(name), s["id"]))
        if not same:
            return None
        taken.add(same[0]["id"])
        return same[0]["id"]

    overridden: dict[str, set[date]] = {}
    for it in items:
        if it["series_id"] and it["occurrence"]:
            overridden.setdefault(str(it["series_id"]), set()).add(_day(it["occurrence"]))
    series_ids = {str(it["id"]) for it in items if _json(it["repeat"]) and not it["series_id"]}
    for it in items:
        session = _json(it["session"])
        rule = _json(it["repeat"])
        if it["series_id"] and str(it["series_id"]) not in series_ids:
            continue  # its series is gone: it is not shown
        if rule and not it["series_id"]:
            if not session:
                continue
            start = _day(it["date"])
            last = max(sessions)
            found: dict[str, str] = {}
            for day in _series_dates(rule, start, start, last):
                if day in overridden.get(str(it["id"]), set()):
                    continue  # that date has a row of its own
                hit = pick(day, it["name"], session)
                if hit:
                    found[day.isoformat()] = hit
            if found:
                links = dict(_json(it["links"]) or {})
                links["workouts"] = found
                conn.execute(
                    sa.text("UPDATE calendar_item SET links = :l WHERE id = :i"),
                    {"l": json.dumps(links), "i": it["id"]},
                )
            continue
        if not session and it["series_id"]:
            # A date changed on its own carries the series' workout unless it set its own.
            series = next((s for s in items if str(s["id"]) == str(it["series_id"])), None)
            session = _json(series["session"]) if series else None
        if not session:
            continue
        hit = pick(_day(it["date"]), it["name"], session)
        if hit:
            conn.execute(
                sa.text("UPDATE calendar_item SET workout_id = :w WHERE id = :i"),
                {"w": hit, "i": it["id"]},
            )


def upgrade() -> None:
    op.drop_index("ix_race_date", table_name="race")
    op.drop_index("ix_race_series_id", table_name="race")
    op.rename_table("race", "calendar_item")
    op.create_index("ix_calendar_item_date", "calendar_item", ["date"])
    op.create_index("ix_calendar_item_series_id", "calendar_item", ["series_id"])
    op.add_column("calendar_item", sa.Column("workout_id", sa.String(), nullable=True))
    op.create_index("ix_calendar_item_workout_id", "calendar_item", ["workout_id"])
    conn = op.get_bind()
    _origins(conn)
    _links(conn)


def downgrade() -> None:
    conn = op.get_bind()
    for ident, links in conn.execute(sa.text("SELECT id, links FROM calendar_item")).all():
        links = _json(links) or {}
        if "workouts" in links:
            links.pop("workouts")
            conn.execute(
                sa.text("UPDATE calendar_item SET links = :l WHERE id = :i"),
                {"l": json.dumps(links), "i": ident},
            )
    conn.execute(
        sa.text(
            "UPDATE calendar_item SET origin = CASE origin "
            "WHEN 'plan' THEN 'fixed_moment' WHEN 'runsynergy' THEN 'runsynergy' "
            "ELSE 'vibesynergy' END"
        )
    )
    op.drop_index("ix_calendar_item_workout_id", table_name="calendar_item")
    with op.batch_alter_table("calendar_item") as batch:
        batch.drop_column("workout_id")
    op.drop_index("ix_calendar_item_series_id", table_name="calendar_item")
    op.drop_index("ix_calendar_item_date", table_name="calendar_item")
    op.rename_table("calendar_item", "race")
    op.create_index("ix_race_date", "race", ["date"])
    op.create_index("ix_race_series_id", "race", ["series_id"])
