"""Fixed moments become repeating events (#424 part 2).

Before #424 the plan builder had its own list of "fixed moments" (``plan_builder.fixed`` in
the preferences, #249): a weekly group run, a pilates class, a training you give. Since
#424 an event is the one concept for that, so:

- ``convert`` turns every stored fixed moment into a repeating event of the right kind
  (giving a training: ``coaching_session``; every other moment: ``group_training``), with
  its workout (``session``: sport and minutes), once: the first time the plan builder or
  the events page is read after the update. Every event it makes is an ordinary event with
  its own undo; ``undo`` takes back the whole conversion at once. An event that is already
  there for the same weekday and kind (a repeating one) is not made twice: the moment is
  linked to it instead. The moment's own details that an event has no field for (the kind
  of class, the load, the time of day, whether it counts toward the week's hours and is
  there in race week, "sometimes") stay with the event in ``links.fixed_moment``, so
  nothing the athlete set is lost. The stored fixed moments are only read for this.
- ``moments`` is what the plan builder reads instead: per date of every event that carries
  a workout (or a converted moment) in a window, the moment in the shape the builder
  places (``plan_builder._place``), for that one date (``from`` and ``until``). Its load
  is the converted moment's, else the KB article ``event-kinds`` for the event's kind.

The conversion itself never changes the plan: the builder reads the events the next time it
builds, and the AI coach adjusts the plan when the athlete asks.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select, update

from vibesynergy.core.timeutil import utc_now

PREF = "fixed_events"  # the preference that says the conversion was done (and what it made)
LINK = "fixed_moment"  # ``calendar_item.links`` key: the moment an event stands for
ORIGIN = "plan"  # ``calendar_item.origin`` of an event the conversion made (#424 d1)
AUTHOR = "plan_builder"
REASON = "fixed moment became a repeating event (#424)"
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
# Vocabulary (moment kinds to event fields), no coaching values.
SESSION_SPORT = {
    "run": "run",
    "trail_run": "trail",
    "coaching": "run",
    "ride": "ride",
    "mountain_bike": "ride",
    "virtual_ride": "ride",
    "swim": "swim",
    "open_water": "swim",
    "strength": "strength",
    "core": "strength",
}
MOMENT_KIND = {"run": "run", "trail": "trail_run", "ride": "ride", "swim": "swim"}
TRAINING_KINDS = ("group_training", "coaching_session")


def event_kind(moment_kind: str) -> str:
    """The event kind of a fixed moment: giving a training, or training with others."""
    return "coaching_session" if moment_kind == "coaching" else "group_training"


def _first_date(moment: dict[str, Any], today: date) -> date:
    """The moment's first date from today on: its weekday, every other week counted from
    the week of its start date."""
    monday = today - timedelta(days=today.weekday())
    if moment["frequency"] == "biweekly":
        start = date.fromisoformat(moment["start"])
        day = start - timedelta(days=start.weekday()) + timedelta(days=moment["day"])
        while day < today:
            day += timedelta(days=14)
        return day
    day = monday + timedelta(days=moment["day"])
    return day if day >= today else day + timedelta(days=7)


def values(moment: dict[str, Any], today: date) -> dict[str, Any]:
    """The event fields of one fixed moment (``race_events.validate``)."""
    first = _first_date(moment, today)
    return {
        "name": moment["name"],
        "kind": event_kind(moment["kind"]),
        "date": first.isoformat(),
        "repeat": {
            "freq": "WEEKLY",
            "interval": 2 if moment["frequency"] == "biweekly" else 1,
            "byday": [WEEKDAYS[moment["day"]]],
        },
        "duration_min": moment["minutes"],
        "session": {
            "sport": SESSION_SPORT.get(moment["kind"], "other"),
            "duration_min": max(5, moment["minutes"]),
        },
    }


def _same(rows: list[dict[str, Any]], kind: str, weekday: int, today: date):
    """A repeating event of ``kind`` on ``weekday`` that is not over: the one to link to."""
    for r in rows:
        rule = r.get("repeat") or {}
        until = rule.get("until")
        if (
            r["kind"] == kind
            and WEEKDAYS[weekday] in (rule.get("byday") or [])
            and (until is None or date.fromisoformat(until) >= today)
        ):
            return r
    return None


def state(data_dir: Any) -> dict[str, Any] | None:
    from vibesynergy.portal import prefs

    found = prefs.load(data_dir).get(PREF)
    return found if isinstance(found, dict) else None


def _series(engine: Engine) -> list[dict[str, Any]]:
    from vibesynergy.store.schema import calendar_item

    with engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(calendar_item)
                .where(
                    calendar_item.c.deleted_at.is_(None),
                    calendar_item.c.series_id.is_(None),
                    calendar_item.c.repeat.isnot(None),
                )
                .order_by(calendar_item.c.date, calendar_item.c.id)
            ).mappings()
        ]


def convert(engine: Engine, data_dir: Any, today: date) -> dict[str, Any] | None:
    """Turn the stored fixed moments into repeating events, once. Returns what it did
    (``made`` and ``linked``: the events with their names, ``audit_ids``), or None when it
    was done before. Without fixed moments it only notes that it is done."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_builder, race_events
    from vibesynergy.store.schema import calendar_item

    if state(data_dir) is not None:
        return None
    stored = plan_builder.chosen_settings(data_dir)
    found = plan_builder.fixed_moments(stored)
    made: list[dict[str, Any]] = []
    linked: list[dict[str, Any]] = []
    audit_ids: list[int] = []
    series = _series(engine)
    for moment in found:
        kind = event_kind(moment["kind"])
        same = _same(series, kind, moment["day"], today)
        if same is not None:
            links = {**(same.get("links") or {}), LINK: moment}
            with engine.begin() as conn:
                conn.execute(
                    update(calendar_item)
                    .where(calendar_item.c.id == same["id"])
                    .values(links=links, updated_at=utc_now())
                )
            same["links"] = links
            linked.append({"id": same["id"], "name": same["name"]})
            continue
        try:
            done = race_events.add(
                engine,
                values(moment, today),
                reason=REASON,
                author=AUTHOR,
                expect="event",
                origin=ORIGIN,
            )
        except race_events.RaceError as exc:
            if exc.code == "duplicate" and exc.values.get("id"):
                linked.append({"id": exc.values["id"], "name": exc.values.get("name")})
                _link(engine, str(exc.values["id"]), moment)
                continue
            raise
        ident = done["race"]["id"]
        _link(engine, ident, moment)
        series.append({"id": ident, "kind": kind, "name": moment["name"], **done["race"]})
        made.append({"id": ident, "name": done["race"]["name"]})
        if done.get("audit_id"):
            audit_ids.append(int(done["audit_id"]))
    out = {
        "done": today.isoformat(),
        "made": made,
        "linked": linked,
        "audit_ids": audit_ids,
    }
    prefs.save(data_dir, {PREF: out})
    return out if made or linked else None


def _link(engine: Engine, ident: str, moment: dict[str, Any] | None) -> None:
    """Set (or with None take away) the fixed moment an event stands for."""
    from vibesynergy.store.schema import calendar_item

    with engine.begin() as conn:
        links = conn.execute(
            select(calendar_item.c.links).where(calendar_item.c.id == ident)
        ).scalar()
        if links is None:
            return
        links = dict(links)
        if moment is None:
            links.pop(LINK, None)
        else:
            links[LINK] = moment
        conn.execute(update(calendar_item).where(calendar_item.c.id == ident).values(links=links))


def linked(engine: Engine, idents: set[str]) -> set[str]:
    """Which of these events stand for a fixed moment of the plan form: these are a training
    of the plan without a workout of their own too."""
    from vibesynergy.store.schema import calendar_item

    if not idents:
        return set()
    with engine.connect() as conn:
        rows = conn.execute(
            select(calendar_item.c.id, calendar_item.c.links).where(
                calendar_item.c.id.in_(sorted(idents))
            )
        ).all()
    return {str(i) for i, links in rows if isinstance((links or {}).get(LINK), dict)}


def undo(engine: Engine, data_dir: Any, *, author: str) -> dict[str, Any]:
    """Take back the conversion: the events it made go (each through its own undo), the
    events it linked lose the link. The fixed moments do not come back into the plan: the
    conversion stays done (``undone``), so it does not run again."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import race_events

    found = state(data_dir)
    if not found or found.get("undone"):
        raise LookupError("there is no conversion of fixed moments to undo")
    for audit_id in found.get("audit_ids") or []:
        try:
            race_events.revert(engine, int(audit_id), reason="undone: " + REASON, author=author)
        except (LookupError, ValueError):
            continue  # changed or deleted since: that change stands
    for item in found.get("linked") or []:
        _link(engine, str(item["id"]), None)
    out = {**found, "undone": True}
    prefs.save(data_dir, {PREF: out})
    return out


# What the plan builder reads ------------------------------------------------------------


def _time(start_time: str | None) -> str:
    """The time of day of a clock time (24-hour), evening when there is none."""
    try:
        hour = int(str(start_time or "").split(":")[0])
    except ValueError:
        return "evening"
    return "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"


def _moment_kind(row: dict[str, Any]) -> str:
    if (row.get("event_kind") or row.get("kind")) == "coaching_session":
        return "coaching"
    sport = (row.get("session") or {}).get("sport") or row.get("sport")
    return MOMENT_KIND.get(str(sport or ""), "strength" if sport == "strength" else "workout")


def counts(row: dict[str, Any], series: dict[str, Any] | None = None) -> bool | None:
    """Whether the workout of an event counts toward the week's hours: the athlete's choice
    on the event, else on its ``series``, else what the converted fixed moment said, else
    what its kind does. None for an event without a workout."""
    from vibesynergy.query import plan_builder

    key = "counts_toward_hours"
    sources = [r for r in (row, series) if r]
    for source in sources:
        chosen = (source.get("session") or {}).get(key)
        if chosen is not None:
            return bool(chosen)
    for source in sources:
        saved = (source.get("links") or {}).get(LINK)
        if isinstance(saved, dict) and saved.get(key) is not None:
            return bool(saved[key])
    if not row.get("session"):
        return None
    return bool(plan_builder.FIXED_KINDS[_moment_kind(row)]["counts"])


def moments(
    engine: Engine, since: date, until: date, today: date | None = None
) -> list[dict[str, Any]]:
    """Per date from ``since`` to ``until`` of every event with a workout (or a converted
    fixed moment) that does not block its day, the moment the plan builder places
    (``plan_builder.fixed_moments`` shape, for that one date). The load of a moment of an event
    is its estimate (``event_outcome``: what its done dates measured, else the athlete's own
    setting, else the kind's), read as of ``today``."""
    from vibesynergy.query import event_kinds, plan_builder, races
    from vibesynergy.store.schema import calendar_item

    kinds = event_kinds.load(engine)
    # The converted moment of each event (a date of a series has its series' moment).
    with engine.connect() as conn:
        stored = {
            str(r["id"]): dict(r)
            for r in conn.execute(
                select(
                    calendar_item.c.id,
                    calendar_item.c.kind,
                    calendar_item.c.sport,
                    calendar_item.c.session,
                    calendar_item.c.links,
                ).where(calendar_item.c.deleted_at.is_(None))
            ).mappings()
        }
    saved_of = {
        ident: r["links"][LINK]
        for ident, r in stored.items()
        if isinstance((r["links"] or {}).get(LINK), dict)
    }
    out: list[dict[str, Any]] = []
    for r in races.event_rows(engine, since, until, today):
        effect = r.get("effect") or {}
        saved = saved_of.get(str(r["source_id"])) or saved_of.get(str(r.get("series_id")))
        session = r.get("session")
        if effect.get("blocks_day") or (session is None and saved is None):
            continue
        day = r["date"]
        name = r["title"]
        minutes = (session or {}).get("duration_min") or r["extra"].get("duration_min")
        if saved is not None:
            kind = saved.get("kind") or _moment_kind(r)
            base = {k: saved.get(k) for k in ("load", "time")}
            base["in_race_week"] = saved.get("in_race_week", False)
            frequency = "optional" if saved.get("frequency") == "optional" else "weekly"
        else:
            kind = _moment_kind(r)
            base = {
                "load": effect.get("load") or event_kinds.rule(kinds, r["event_kind"])["load"],
                "time": _time(r["extra"].get("start_time")),
                "in_race_week": True,
            }
            frequency = "weekly"
        own, series = stored.get(str(r["source_id"])), stored.get(str(r.get("series_id")))
        found = own or series
        base["counts_toward_hours"] = counts(found, series) if found else None
        row = {
            "day": day.weekday(),
            "kind": kind,
            "name": name,
            "minutes": int(min(300, max(10, int(minutes or 60)))),
            "frequency": frequency,
            "from": day.isoformat(),
            "until": day.isoformat(),
            "event_id": str(r["source_id"]),
            **{k: v for k, v in base.items() if v is not None},
        }
        try:
            out.append(plan_builder.fixed_row(row))
        except ValueError:
            continue  # an event the builder cannot place as a moment: the AI coach does
    return out
