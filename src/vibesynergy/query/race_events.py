"""Races and events: add, change, delete and undo, for the MCP and the portal (#91).

VibeSynergy is the only source of races and of the other events that matter to the plan
(a training camp, a challenge, a group training, a training you give, a time you are not
available such as a holiday). They live in the ``calendar_item`` table (``kind`` says
which; it was ``race`` until #424 phase d1); intervals.icu gets a copy (``race_mirror``) and
a change made there never comes back. Garmin is read only: its events are matched, never
written.

Every write path goes through ``validate`` (one check for the MCP and the portal) and the
dedupe: a race or event that is already in VibeSynergy on that day with that name and sport
is refused, and a Garmin or intervals.icu event with the same date, name and sport becomes a
linked copy instead of a second race (``links``). Every write needs a reason and stores a
before and after snapshot on ``audit_log`` (``ACTOR``), so ``revert`` can undo it; a delete
keeps the row (``deleted_at``). Who may write without the athlete's yes is decided before
this module (``plan_proposals.gate``): the athlete's own request writes at once, the AI
coach's own initiative becomes a proposal.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, insert, select, update

from vibesynergy.core.timeutil import user_today, utc_now
from vibesynergy.query import item_sports, race_series, races
from vibesynergy.store.schema import (
    audit_log,
    calendar_item,
    coach_decision_log,
    icu_event,
    planned_item,
)

RACE = races.RACE
# The kinds of an event that is no race (the maintainer's model of 07-12-2026): a training camp,
# a ``tocht`` (a challenge: no race, but a real effort), a group training you train at, a
# coaching session you give, a time you are not available (its name says why), a workout
# of your own (its load is its workout's, #424 phase b) and other (a note).
# What each does to the plan is coaching content: the KB article ``event-kinds``
# (``event_kinds``). An existing row keeps its kind.
EVENT_KINDS = (
    "workout",
    "camp",
    "tocht",
    "group_training",
    "coaching_session",
    "unavailable",
    "other",
)
# Kinds that went, and the kind they are now: a holiday is a time you are not available
# (the maintainer's rule of 07-12-2026, migration 0099).
OLD_KINDS = {"holiday": "unavailable"}
KINDS = (RACE, *EVENT_KINDS)
# The sport of an item or race (#424 sport addendum, ``item_sports``).
SPORTS = item_sports.SPORTS
PRIORITIES = races.PRIORITIES
FIELDS = (
    "name",
    "date",
    "end_date",
    "kind",
    "sport",
    "distance_m",
    "priority",
    "start_time",
    "location",
    "url",
    "goal_time",
    "notes",
    "repeat",
    "duration_min",
    "session",
    "format",
    "legs",
    "elevation_m",
    "water",
    "load",
)
# Whether an event's workout counts toward the week's hours, a field of its ``session``: the
# athlete's own choice; without it ``fixed_events.counts`` decides.
COUNTS = "counts_toward_hours"
ACTOR = "race"  # audit_log.actor of the revertable snapshots
ICU_CATEGORIES = ("RACE_A", "RACE_B", "RACE_C", "NOTE")  # what an intervals.icu copy can be
# Which dates of a repeating event a change or delete is for (#424): only this date, this
# date and the ones after it, or every date.
SCOPES = ("one", "following", "all")
# Who made an item (#424 phase d1, the maintainer's decision of 08-12-2026): the plan, the
# athlete, the RunSynergy sync or the AI coach. The calendar shows it as an icon.
ORIGINS = ("plan", "own", "runsynergy", "coach")
# Authors of the AI coach from before every app had its own ``client:<id>``.
AI_AUTHORS = ("ai_coach", "ai", "claude", "mcp")
# The sports of a workout that goes with an event (#424): every item sport, and it is always
# the item's own sport (``validate``).
SESSION_SPORTS = item_sports.SPORTS

# Input limits: field sizes, not coaching values.
_TEXT_MAX = {"name": 200, "location": 200, "url": 500, "notes": 2000}
_MAX_SPAN_DAYS = 366
_MAX_DISTANCE_M = 1_000_000.0
_MAX_MINUTES = 24 * 60
_MAX_ELEVATION_M = 20_000.0
_MAX_LEGS = 20
_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_DURATION = re.compile(r"^(\d{1,3}):([0-5]\d):([0-5]\d)$")
_URL = re.compile(r"^https?://\S+$", re.IGNORECASE)


class RaceError(ValueError):
    """Nothing was changed. The message says what to fix, for a person or a model; ``code``
    names the problem for the portal (``duplicate``, ``changed_since``), with ``values``."""

    def __init__(self, message: str, code: str | None = None, **values: Any) -> None:
        super().__init__(message)
        self.code = code
        self.values = values


# Validation (one function for every write path) ---------------------------------------


def _text(values: dict[str, Any], key: str) -> str | None:
    value = values.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise RaceError(f"{key} must be text")
    value = value.strip()
    if len(value) > _TEXT_MAX.get(key, 200):
        raise RaceError(f"{key} is longer than {_TEXT_MAX.get(key, 200)} characters")
    return value or None


def _day(value: Any, key: str) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise RaceError(f"{key}: dates look like 2027-04-11, got {value!r}") from exc


def _distance(values: dict[str, Any]) -> float | None:
    if values.get("distance_km") not in (None, ""):
        raw, factor = values["distance_km"], 1000.0
    else:
        raw, factor = values.get("distance_m"), 1.0
    if raw is None or raw == "":
        return None
    try:
        metres = float(str(raw).replace(",", ".")) * factor
    except ValueError as exc:
        raise RaceError(f"distance must be a number, got {raw!r}") from exc
    if not 0 < metres <= _MAX_DISTANCE_M:
        raise RaceError("distance must be more than 0 and at most 1000 km")
    return round(metres, 1)


def validate(values: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, Any]:
    """The checked row for a new race or event (``current`` None) or a change to one.

    ``values`` holds what is set: a missing key (or None) keeps the current value, an empty
    string clears it. ``distance_km`` may stand in for ``distance_m``. Raises ``RaceError``
    with a message that says what to fix."""
    given = {k: v for k, v in values.items() if v is not None}
    merged: dict[str, Any] = {k: (current or {}).get(k) for k in FIELDS}
    for key, value in given.items():
        if key in FIELDS:
            merged[key] = value
    rule = given.get("repeat")
    before = (current or {}).get("repeat")
    if isinstance(rule, dict) and rule and isinstance(before, dict) and before:
        # A rule that names only some parts (a new end, the days from a form) changes those
        # parts of the rule there is; the dates skipped before stay unless it names them.
        merged["repeat"] = {**before, **rule}
    elif current is not None and isinstance(rule, dict) and not rule.get("byday"):
        # A change never turns a single event into a repeating one by accident (#424): an
        # event only starts to repeat when the change names its days.
        merged["repeat"] = None
    workout, had = given.get("session"), (current or {}).get("session")
    if isinstance(workout, dict) and workout and isinstance(had, dict) and COUNTS in had:
        # Whether it counts toward the week's hours stays until the change names it.
        merged["session"] = {COUNTS: had[COUNTS], **workout}
    if "distance_km" in given or "distance_m" in given:
        merged["distance_m"] = _distance(given)
    else:
        merged["distance_m"] = _distance({"distance_m": merged.get("distance_m")})
    row: dict[str, Any] = {}
    kind = str(merged.get("kind") or RACE).strip().lower()
    kind = OLD_KINDS.get(kind, kind)
    if kind not in KINDS:
        raise RaceError(f"kind must be one of {', '.join(KINDS)}")
    row["kind"] = kind
    name = _text(merged, "name")
    if not name:
        raise RaceError("a name is required")
    row["name"] = name
    day = _day(merged.get("date"), "date")
    if day is None:
        raise RaceError("a date is required")
    row["date"] = day
    end = _day(merged.get("end_date"), "end_date")
    if end is not None:
        if end < day:
            raise RaceError("the end date is before the date")
        if (end - day).days > _MAX_SPAN_DAYS:
            raise RaceError("an event lasts at most a year")
        if end == day:
            end = None
    row["end_date"] = end
    sport = merged.get("sport")
    sport = str(sport).strip().lower() if sport not in (None, "") else None
    old_format = item_sports.OLD_SPORTS.get(sport or "")
    if old_format is not None:
        sport = "multisport"  # a triathlon or duathlon is a multisport format (#424)
    if sport is not None and sport not in SPORTS:
        raise RaceError(f"sport must be one of {', '.join(SPORTS)}")
    if kind == RACE and sport is not None and sport not in item_sports.RACE_SPORTS:
        raise RaceError(f"a race is one of {', '.join(item_sports.RACE_SPORTS)}")
    # A race needs a sport. An older race stored without one (adopted from a calendar) can
    # still be changed otherwise, its priority say, without choosing a sport first (#229).
    legacy = current is not None and (current.get("kind") or RACE) == RACE and "sport" not in given
    if kind == RACE and sport is None and not legacy:
        raise RaceError("a race needs a sport")
    row["sport"] = sport
    row["distance_m"] = merged["distance_m"]
    priority = merged.get("priority")
    priority = str(priority).strip().upper() if priority not in (None, "") else None
    if priority is not None and priority not in PRIORITIES:
        raise RaceError("priority must be A, B or C (or empty)")
    if kind != RACE:
        if priority is not None and given.get("priority") not in (None, ""):
            raise RaceError("only a race has a priority")
        priority = None  # an event that was a race leaves its letter behind
    row["priority"] = priority
    start = _text(merged, "start_time")
    if start:
        m = _TIME.match(start)
        if not m:
            raise RaceError("the start time looks like 09:30 (24-hour clock)")
        start = f"{int(m.group(1)):02d}:{m.group(2)}"
    row["start_time"] = start
    row["location"] = _text(merged, "location")
    url = _text(merged, "url")
    if url and not _URL.match(url):
        raise RaceError("the link must start with https:// or http://")
    row["url"] = url
    goal = _text(merged, "goal_time")
    if goal:
        m = _DURATION.match(goal)
        if not m:
            raise RaceError("the goal time looks like 3:30:00 (hours:minutes:seconds)")
        goal = f"{int(m.group(1))}:{m.group(2)}:{m.group(3)}"
    if goal and kind != RACE:
        raise RaceError("only a race has a goal time")
    row["goal_time"] = goal
    row["notes"] = _text(merged, "notes")
    row["duration_min"] = _minutes(merged.get("duration_min"), "duration_min")
    row["session"] = _session(merged.get("session"))
    if kind == RACE and row["session"]:
        raise RaceError("a race is its own session: only an event carries a workout")
    _sport_fields(row, merged, given, kind, old_format)
    row["load"] = _load(merged.get("load"), kind)
    try:
        row["repeat"] = race_series.check(merged.get("repeat"), day)
    except race_series.RepeatError as exc:
        raise RaceError(str(exc)) from exc
    if row["repeat"]:
        if kind == RACE:
            raise RaceError("a race does not repeat: add each race on its own date")
        if end is not None:
            raise RaceError("a repeating event lasts one day: leave the last day empty")
    return row


def _load(value: Any, kind: str) -> str | None:
    """The athlete's own load estimate: only a kind that counts as load of its own has one."""
    from vibesynergy.query import event_outcome

    text = str(value).strip().lower() if value not in (None, "") else None
    if text is None or kind not in event_outcome.LOAD_KINDS:
        return None
    if text not in event_outcome.LOADS:
        raise RaceError(f"load must be one of {', '.join(event_outcome.LOADS)} (or empty)")
    return text


def _sport_fields(
    row: dict[str, Any],
    merged: dict[str, Any],
    given: dict[str, Any],
    kind: str,
    old_format: str | None,
) -> None:
    """The sport and what depends on it (#424 sport addendum), on ``row``:

    - only a workout, group training, training given or race has a sport; any other kind
      keeps neither sport nor workout (a hidden field is dropped on save);
    - the item's sport is its workout's sport: a workout without an item sport sets it, a
      different one is refused (``sport_mismatch``) when either is changed;
    - a multisport race has a ``format`` and ``legs`` (an event only legs, a brick); its
      distance is the sum of its legs; another sport has neither;
    - ``elevation_m`` only on a race, ``water`` only on a swim race."""
    sport, session = row["sport"], row["session"]
    if not item_sports.has_sport(kind):
        row.update(sport=None, session=None, format=None, legs=None, elevation_m=None, water=None)
        return
    if session and sport is None:
        sport = row["sport"] = session["sport"]
    if session and session["sport"] != sport and ("sport" in given or "session" in given):
        raise RaceError(
            f"the workout is a {session['sport']} workout and the item is {sport}: an item and "
            "its workout always have the same sport. Change the workout with it, or remove it "
            "({} as session)",
            "sport_mismatch",
            sport=sport,
            workout_sport=session["sport"],
        )
    race_ = kind == RACE
    fmt = merged.get("format")
    fmt = str(fmt).strip().lower() if fmt not in (None, "") else None
    if old_format is not None and "format" not in given:
        fmt = old_format
    legs = _legs(merged.get("legs"))
    if sport == "multisport":
        if race_:
            fmt = fmt or "other"
            if fmt not in item_sports.FORMATS:
                raise RaceError(f"format must be one of {', '.join(item_sports.FORMATS)}")
        else:
            fmt = None
        if legs is not None and race_:
            total = sum(leg["distance_m"] or 0 for leg in legs)
            row["distance_m"] = round(total, 1) if total else None
    else:
        fmt, legs = None, None
    row["format"], row["legs"] = fmt, legs
    elevation = merged.get("elevation_m")
    if elevation in (None, "") or not race_:
        row["elevation_m"] = None
    else:
        try:
            metres = float(str(elevation).replace(",", "."))
        except ValueError as exc:
            raise RaceError(f"elevation_m must be a number, got {elevation!r}") from exc
        if not 0 <= metres <= _MAX_ELEVATION_M:
            raise RaceError("elevation_m is 0 to 20000 metres")
        row["elevation_m"] = round(metres)
    water = merged.get("water")
    water = str(water).strip().lower() if water not in (None, "") else None
    if water is not None and water not in item_sports.WATERS:
        raise RaceError(f"water must be one of {', '.join(item_sports.WATERS)}")
    row["water"] = water if race_ and sport == "swim" else None


def _legs(value: Any) -> list[dict[str, Any]] | None:
    """The legs of a multisport race or brick, as stored: at least two, each ``sport`` (a
    leg sport), ``distance_m`` (none for a transition) and an optional ``goal_time``."""
    if value in (None, "", [], {}):
        return None
    if not isinstance(value, list):
        raise RaceError("legs is a list like [{'sport': 'swim', 'distance_m': 1500}, ...]")
    if not 2 <= len(value) <= _MAX_LEGS:
        raise RaceError(f"a multisport race has 2 to {_MAX_LEGS} legs")
    out = []
    for n, leg in enumerate(value, 1):
        if not isinstance(leg, dict):
            raise RaceError(f"leg {n} is an object with sport and distance_m")
        sport = str(leg.get("sport") or "").strip().lower()
        if sport not in item_sports.LEG_SPORTS:
            raise RaceError(f"leg {n}: sport is one of {', '.join(item_sports.LEG_SPORTS)}")
        metres = None
        if sport != "transition" and leg.get("distance_m") not in (None, ""):
            try:
                metres = float(str(leg["distance_m"]).replace(",", "."))
            except ValueError as exc:
                raise RaceError(f"leg {n}: distance_m must be a number") from exc
            if not 0 < metres <= _MAX_DISTANCE_M:
                raise RaceError(f"leg {n}: the distance is more than 0 and at most 1000 km")
            metres = round(metres, 1)
        goal = str(leg.get("goal_time") or "").strip() or None
        if goal:
            m = _DURATION.match(goal)
            if not m:
                raise RaceError(f"leg {n}: the goal time looks like 0:30:00")
            goal = f"{int(m.group(1))}:{m.group(2)}:{m.group(3)}"
        out.append({"sport": sport, "distance_m": metres, "goal_time": goal})
    return out


def _minutes(value: Any, key: str, low: int = 1) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise RaceError(f"{key} is a whole number of minutes")
    try:
        minutes = int(str(value).strip())
    except ValueError as exc:
        raise RaceError(f"{key} is a whole number of minutes") from exc
    if not low <= minutes <= _MAX_MINUTES:
        raise RaceError(f"{key} is {low} to {_MAX_MINUTES} minutes")
    return minutes


def _session(value: Any) -> dict[str, Any] | None:
    """The workout that goes with an event, as stored: ``{"sport", "duration_min"}``, and
    ``counts_toward_hours`` when the athlete chose it. It starts empty (only these); the
    workout itself is a plan session on that day."""
    if value in (None, "", {}, False):
        return None
    if not isinstance(value, dict):
        raise RaceError("session is an object like {'sport': 'run', 'duration_min': 60}")
    sport = str(value.get("sport") or "").strip().lower()
    if sport not in SESSION_SPORTS:
        raise RaceError(f"the workout's sport must be one of {', '.join(SESSION_SPORTS)}")
    minutes = _minutes(value.get("duration_min"), "session.duration_min", low=5)
    if minutes is None:
        raise RaceError("the workout needs its minutes (session.duration_min)")
    out: dict[str, Any] = {"sport": sport, "duration_min": minutes}
    chosen = value.get(COUNTS)
    if chosen is not None:
        if not isinstance(chosen, bool):
            raise RaceError("session.counts_toward_hours is true or false")
        out[COUNTS] = chosen
    return out


# Dedupe -------------------------------------------------------------------------------


def _key(value: str | None) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (value or "").casefold()))


def _same_sport(mine: str | None, theirs: str | None) -> bool:
    """A copy's sport is guessed from its name; one it cannot tell ("other") still matches."""
    return mine is None or theirs in (None, "other") or mine == theirs


def _duplicate(conn: Any, row: dict[str, Any], exclude: str | None) -> dict[str, Any] | None:
    """A race or event VibeSynergy already has: same date, name and sport, and the same
    start time when both have one (two trainings of one kind on a day at other times are
    two items)."""
    series, _ = race_series.split_id(exclude or "")
    for other in conn.execute(
        select(calendar_item).where(
            calendar_item.c.date == row["date"], calendar_item.c.deleted_at.is_(None)
        )
    ).mappings():
        if other["id"] == exclude or (exclude and series in (other["id"], other["series_id"])):
            continue  # itself, or its own series and the dates of it changed on their own
        if _key(other["name"]) == _key(row["name"]) and (other["sport"] or None) == row["sport"]:
            mine, theirs = row.get("start_time"), other.get("start_time")
            if mine and theirs and mine != theirs:
                continue
            return dict(other)
    return None


def _twice(same: dict[str, Any], then: str) -> RaceError:
    day = same["date"].isoformat()
    return RaceError(
        f"{same['name']} on {day} is already in VibeSynergy (id {same['id']}): {then}",
        "duplicate",
        name=same["name"],
        date=day,
        id=same["id"],
    )


def _linked(conn: Any, exclude: str | None) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for ident, links in conn.execute(select(calendar_item.c.id, calendar_item.c.links)):
        if ident == exclude:
            continue
        for target, ref in (links or {}).items():
            if target in ("garmin", "intervals") and ref is not None:
                out.add((target, str(ref)))
    return out


def _own_copy(conn: Any, event_id: str) -> bool:
    from vibesynergy.query.race_mirror import PREFIX

    ext = conn.execute(select(icu_event.c.external_id).where(icu_event.c.id == event_id)).scalar()
    return bool(ext and str(ext).startswith(PREFIX))


def copies(conn: Any, row: dict[str, Any], exclude: str | None = None) -> dict[str, str]:
    """The Garmin and intervals.icu events that are this race or event (same date, name and
    sport) and no other race's copy yet: they become its linked copies, never a second race.
    Garmin is only read."""
    taken = _linked(conn, exclude)
    found: dict[str, str] = {}
    for g in conn.execute(
        select(planned_item.c.source_id, planned_item.c.title, planned_item.c.sport).where(
            planned_item.c.source == "garmin",
            planned_item.c.kind == "event",
            planned_item.c.date == row["date"],
        )
    ):
        if (
            ("garmin", str(g.source_id)) not in taken
            and _key(g.title) == _key(row["name"])
            and _same_sport(item_sports.plan_family(row), races.guess_sport(g.title, g.sport))
        ):
            found["garmin"] = str(g.source_id)
            break
    for e in conn.execute(
        select(icu_event.c.id, icu_event.c.name, icu_event.c.type, icu_event.c.description).where(
            icu_event.c.date == row["date"], icu_event.c.category.in_(ICU_CATEGORIES)
        )
    ):
        if (
            ("intervals", str(e.id)) not in taken
            and _key(e.name) == _key(row["name"])
            and _same_sport(
                item_sports.plan_family(row), races.guess_sport(e.name, e.type, e.description)
            )
        ):
            found["intervals"] = str(e.id)
            break
    return found


# Origin and the workout link (#424 phase d1) -------------------------------------------


def origin_for(author: str | None) -> str:
    """The origin of an item made by ``author``: ``coach`` for an AI app (``client:<id>``
    or an older AI author), else ``own``. The RunSynergy sync and the plan pass theirs."""
    author = author or ""
    return "coach" if author.startswith("client:") or author in AI_AUTHORS else "own"


def shown_origin(r: dict[str, Any]) -> str:
    """Where an item comes from as the calendar shows it: ``runsynergy`` while it is linked
    to a training there (also a hand-made one the sync linked: RunSynergy leads it then),
    else the stored origin. A value from before migration 0104 is read as it maps there."""
    links = r.get("links") or {}
    rs = links.get("runsynergy") if isinstance(links.get("runsynergy"), dict) else None
    if rs and not rs.get("removed"):
        return "runsynergy"
    origin = r.get("origin")
    if origin in ORIGINS:
        return str(origin)
    return "plan" if origin == "fixed_moment" else "own"


def link_workout(conn: Any, ident: str, session_id: str | None) -> None:
    """Write the link between an item (or one date of a repeating one) and its workout,
    ``plan_session.id`` (None: no workout). A row of its own stores it in ``workout_id``; a
    date of a series without a row of its own in the series' ``links["workouts"]``, so the
    date stays a plain date of the series. Not a change of the item: no undo entry."""
    own = conn.execute(
        select(calendar_item.c.id).where(
            calendar_item.c.id == ident, calendar_item.c.deleted_at.is_(None)
        )
    ).scalar()
    series_id, day = race_series.split_id(ident)
    if own is not None or day is None:
        conn.execute(
            update(calendar_item).where(calendar_item.c.id == ident).values(workout_id=session_id)
        )
        return
    links = conn.execute(
        select(calendar_item.c.links).where(calendar_item.c.id == series_id)
    ).scalar()
    links = dict(links or {})
    found = race_series.workouts({"links": links})
    if session_id is None:
        found.pop(day.isoformat(), None)
    else:
        found[day.isoformat()] = session_id
    if found:
        links["workouts"] = found
    else:
        links.pop("workouts", None)
    conn.execute(update(calendar_item).where(calendar_item.c.id == series_id).values(links=links))


# Reading ------------------------------------------------------------------------------


def public(r: dict[str, Any]) -> dict[str, Any]:
    """One race or event as the MCP and the portal show it. A repeating event carries its
    rule (``repeat``, and ``rrule`` as RFC 5545 text); one date of it carries ``series_id``
    and ``occurrence`` (the date it stands for, ``changed`` when changed on its own)."""
    from vibesynergy.query import fixed_events

    links = r.get("links") or {}
    occurrence = r.get("occurrence")
    # Linked to a training in RunSynergy (#425, ``runsynergy_events``): read only from there.
    rs = links.get("runsynergy") if isinstance(links.get("runsynergy"), dict) else None
    out = {
        "id": r["id"],
        "kind": r.get("kind") or RACE,
        "name": r["name"],
        "date": r["date"].isoformat(),
        "end_date": r["end_date"].isoformat() if r.get("end_date") else None,
        "sport": r.get("sport"),
        "distance_m": r.get("distance_m"),
        "priority": r.get("priority") if (r.get("kind") or RACE) == RACE else None,
        "start_time": r.get("start_time"),
        "duration_min": r.get("duration_min"),
        "location": r.get("location"),
        "url": r.get("url"),
        "goal_time": r.get("goal_time"),
        "notes": r.get("notes"),
        "session": dict(r["session"]) if r.get("session") else None,
        "counts_toward_hours": fixed_events.counts(r),
        "format": r.get("format"),
        "legs": [dict(leg) for leg in r.get("legs") or []] or None,
        "elevation_m": r.get("elevation_m"),
        "water": r.get("water"),
        "load": r.get("load"),
        "repeat": r.get("repeat") or None,
        "rrule": race_series.text(r.get("repeat")),
        "copies": {k: v for k, v in links.items() if k in ("garmin", "intervals") and v},
        "origin": shown_origin(r),
        "workout_id": r.get("workout_id"),
        "runsynergy": {"role": rs.get("role")} if rs and not rs.get("removed") else None,
        "deleted": r.get("deleted_at") is not None,
    }
    if r.get("series_id"):
        out["series_id"] = r["series_id"]
        out["occurrence"] = occurrence.isoformat() if isinstance(occurrence, date) else occurrence
        out["changed"] = bool(r.get("changed", True))
        out["series_repeat"] = r.get("series_repeat")
    return out


# The effect of an event on the plan (#424) ----------------------------------------------


def effect(
    row: dict[str, Any], method: dict[str, Any], kinds: dict[str, Any] | None = None
) -> dict[str, Any]:
    """What an event does to the training of its days, decided by its kind in this one
    place, for the plan builder and the AI coach:

    - ``blocks_day``: no planned sessions on its days (``unavailable``, or a kind whose KB
      season method rule ``[events.<kind>]`` says ``train = false``);
    - ``counts_as_load``: it is training load itself: it carries a workout (``session``),
      or the KB article ``event-kinds`` gives its kind a ``load``;
    - ``load`` (``easy``, ``moderate``, ``hard``), ``hard_day`` (it counts as one of the
      week's hard days) and ``day_after`` (``normal``, ``easy``: no hard session, or
      ``rest``), from ``[kinds.<kind>]`` in ``event-kinds``; a value the article does not
      have is None, and ``rule_missing`` names the first such rule;
    - ``duration_min``: how long it is expected to take (its workout's minutes, else its
      own).

    ``method``: the KB season method (``season_method.load``); ``kinds``: the article
    ``event-kinds`` (``event_kinds.load``). A race is none of these: the race rules decide
    it."""
    from vibesynergy.query import event_kinds, season_method

    kind = row.get("kind") or RACE
    session = row.get("session") or None
    minutes = (session or {}).get("duration_min") or row.get("duration_min")
    if kind == RACE:
        return {
            "blocks_day": False,
            "counts_as_load": False,
            "load": None,
            "hard_day": False,
            "day_after": None,
            "duration_min": minutes,
        }
    rule = event_kinds.rule(kinds or {}, kind)
    out: dict[str, Any] = {
        "blocks_day": not season_method.trains_on(method, kind),
        "counts_as_load": session is not None or rule["load"] is not None,
        **rule,
        "duration_min": minutes,
    }
    missing = event_kinds.missing(kinds or {}, kind)
    if missing:
        out["rule_missing"] = missing
    return out


def session_states(engine: Engine, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per event row that carries a workout (by id), the workout as the portal and the AI
    coach show it: ``sport``, ``duration_min`` and ``state`` ``empty`` or ``filled``.

    A workout is filled when the item links a planned session (``workout_id``, #424 phase
    d1) that is still planned in the plan VibeSynergy leads: ``session_id`` and ``name``
    then name it, and it is delivered like every planned session. The link is written when
    the workout is made or attached (``make_workout``, the RunSynergy sync); it is no
    longer guessed from the day and the sport. An empty one is only these facts: it is
    never sent to a watch or to intervals.icu as a workout.

    A fixed moment (a club training) the plan made a session of has that session as its
    workout without a stored link: the session names its moment (``event_gone``). Then
    ``moment`` is true, and the session can be skipped like any other of the plan. An event
    whose workout was taken off is no such moment any more, also before the plan is rebuilt."""
    from vibesynergy.query import event_gone, fixed_events, item_sports, plan_model
    from vibesynergy.store.schema import plan_session

    days = [r["date"] for r in rows if (r.get("kind") or RACE) != RACE]
    moments = event_gone.moment_sessions(engine, min(days), max(days)) if days else {}
    event = {str(r["id"]): str(r.get("series_id") or r["id"]) for r in rows}
    bare = {i for (i, _) in moments if i in event}
    kept = fixed_events.linked(engine, {event[i] for i in bare})
    wanted = [
        r
        for r in rows
        if r.get("session")
        or ((str(r["id"]), r["date"]) in moments and event[str(r["id"])] in kept)
    ]
    if not wanted:
        return {}
    plan_id = plan_model.leading_plan(engine)
    linked = {str(r["workout_id"]) for r in wanted if r.get("workout_id")} | set(moments.values())
    found: dict[str, dict[str, Any]] = {}
    if plan_id is not None and linked:
        with engine.connect() as conn:
            for s in conn.execute(
                select(plan_session.c.id, plan_session.c.name, plan_session.c.sport).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status == "planned",
                    plan_session.c.id.in_(sorted(linked)),
                )
            ).mappings():
                found[str(s["id"])] = dict(s)
    out: dict[str, dict[str, Any]] = {}
    for r in wanted:
        item: dict[str, Any] = {**(r.get("session") or {}), "state": "empty"}
        hit = found.get(str(r.get("workout_id") or ""))
        if hit is None and (own := moments.get((str(r["id"]), r["date"]))) is not None:
            hit = found.get(own)
            item["moment"] = hit is not None
        if hit is not None:
            item.update(state="filled", session_id=hit["id"], name=hit["name"])
            item.setdefault("sport", r.get("sport") or item_sports.of_plan(hit["sport"]))
        out[str(r["id"])] = item
    return out


def can_remove(engine: Engine, row: dict[str, Any], state: dict[str, Any]) -> bool:
    """Whether taking the workout off event ``row`` does anything. A fixed moment of the plan
    form is a training of the plan also without a workout of its own, so there only a workout
    made for it can go; the plan's own session is skipped instead."""
    from vibesynergy.query import fixed_events

    if state.get("session_id") and not state.get("moment"):
        return True
    return not fixed_events.linked(engine, {str(row["id"]), str(row.get("series_id") or row["id"])})


def shown_as(workout_id: Any, day: Any, sessions: dict[str, Any]) -> str | None:
    """The planned session that stands for an event of ``day`` where the two are shown once
    (Today, the iCal feed, the copied calendar), or None: then the event is shown itself.
    ``sessions``: the day of each session shown there, by id. A workout moved to another day
    leaves the event where it is."""
    ident = str(workout_id or "")
    return ident if ident in sessions and str(sessions[ident]) == str(day) else None


def workout_text(engine: Engine, session_id: str) -> str:
    """The steps of a linked planned session as intervals.icu text (empty when it is gone)."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_session

    with engine.connect() as conn:
        row = (
            conn.execute(select(plan_session).where(plan_session.c.id == session_id))
            .mappings()
            .first()
        )
    return plan_model.session_text(dict(row)) if row else ""


def get(engine: Engine, ident: str) -> dict[str, Any] | None:
    """A race or event by its id. An occurrence id (``<series>@<date>``) gives that date of
    a repeating event: the row of it changed on its own, else the series' values on it."""
    with engine.connect() as conn:
        found = (
            conn.execute(select(calendar_item).where(calendar_item.c.id == ident))
            .mappings()
            .first()
        )
        if found is not None and found["deleted_at"] is None:
            return dict(found)
        hit = _series_of(conn, ident)
    if hit is not None:
        return hit[2]
    return dict(found) if found else None


def listing(
    engine: Engine,
    *,
    since: date | None = None,
    until: date | None = None,
    kind: str | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Races and events (not deleted) that touch ``since`` to ``until``, by their first date
    in it. ``kind`` ``race`` or ``event`` narrows to one of both. A repeating event is one
    item with ``occurrences``: its dates in the window (at most a year ahead when there is
    no ``until``), each with its id, date, start time and whether it was changed on its own;
    ``next`` is the first of them. Every event carries ``effect`` and its workout's state."""
    from vibesynergy.query import event_kinds, season_method

    today = today or since or user_today()
    with engine.connect() as conn:
        found = [
            dict(r)
            for r in conn.execute(
                select(calendar_item)
                .where(calendar_item.c.deleted_at.is_(None))
                .order_by(calendar_item.c.date, calendar_item.c.id)
            ).mappings()
        ]
    expanded = race_series.expand(found, since, until, today)
    by_series: dict[str, list[dict[str, Any]]] = {}
    for r in expanded:
        if r.get("series_id"):
            by_series.setdefault(str(r["series_id"]), []).append(r)
    states = session_states(engine, [r for r in expanded if (r.get("kind") or RACE) != RACE])
    method: dict[str, Any] | None = None
    kinds: dict[str, Any] = {}
    formats: dict[str, Any] = {}
    out: list[tuple[date, dict[str, Any]]] = []
    for r in found:
        if r.get("series_id"):
            continue  # shown under its series
        is_race = (r.get("kind") or RACE) == RACE
        if (kind == RACE and not is_race) or (kind == "event" and is_race):
            continue
        if race_series.is_series(r):
            dates = by_series.get(str(r["id"]), [])
            if not dates:
                continue
            item = public(r)
            item["occurrences"] = [
                {
                    "id": o["id"],
                    "date": o["date"].isoformat(),
                    "occurrence": o["occurrence"].isoformat(),
                    "name": o["name"],
                    "start_time": o.get("start_time"),
                    "changed": bool(o.get("changed")),
                    **({"session": states[o["id"]]} if o["id"] in states else {}),
                }
                for o in dates
            ]
            item["next"] = next(
                (o["date"] for o in item["occurrences"] if o["date"] >= today.isoformat()), None
            )
            first = dates[0]["date"]
        else:
            last = r.get("end_date") or r["date"]
            if since is not None and last < since:
                continue
            if until is not None and r["date"] > until:
                continue
            item = public(r)
            if str(r["id"]) in states:
                item["session"] = states[str(r["id"])]
            if is_race and r.get("legs"):
                # The standard distance its legs are (KB race-formats), or None: custom.
                from vibesynergy.query import race_formats

                formats = formats or race_formats.load(engine)
                item["standard"] = race_formats.standard_of(formats, r.get("format"), r["legs"])
            first = r["date"]
        if not is_race:
            if method is None:
                method, kinds = season_method.load(engine), event_kinds.load(engine)
            item["effect"] = effect(r, method, kinds)
            if race_series.is_series(r):
                # The estimate the coming dates start from, and how the done ones went.
                from vibesynergy.query import event_outcome

                rows = [o for o in expanded if str(o.get("series_id")) == str(r["id"])]
                effects = {str(o["id"]): effect(o, method, kinds) for o in rows}
                event_outcome.annotate(engine, found, rows, effects, kinds, today)
                item["effect"] = effects[str(rows[0]["id"])]
                for o, shown in zip(item["occurrences"], rows, strict=True):
                    o["effect"] = effects[str(shown["id"])]
            else:
                from vibesynergy.query import event_outcome

                event_outcome.annotate(
                    engine, found, [r], {str(r["id"]): item["effect"]}, kinds, today
                )
        out.append((first, item))
    out.sort(key=lambda pair: (pair[0], pair[1]["id"]))
    return [item for _, item in out]


# Writing ------------------------------------------------------------------------------


def _reason(reason: str | None) -> str:
    text = (reason or "").strip()
    if not text:
        raise RaceError("a reason is required")
    return text[:2000]


def _snapshot(r: dict[str, Any] | None) -> dict[str, Any] | None:
    if r is None:
        return None
    out: dict[str, Any] = {k: r.get(k) for k in FIELDS}
    out["id"] = r["id"]
    out["links"] = dict(r.get("links") or {})
    for key in ("date", "end_date"):
        value = out[key]
        out[key] = value.isoformat() if isinstance(value, date) else None
    return out


def _from_snapshot(snap: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {k: snap.get(k) for k in FIELDS}
    for key in ("date", "end_date"):
        value = out[key]
        out[key] = date.fromisoformat(str(value)) if value else None
    out["kind"] = OLD_KINDS.get(out["kind"] or RACE, out["kind"] or RACE)
    return out


def _record(
    conn: Any,
    *,
    action: str,
    reason: str,
    author: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    extra: dict[str, Any] | None = None,
    feed: bool = True,
) -> int:
    """The revertable snapshot (``audit_log``) and one "Plan change" on the coach feed
    (without ``feed``: the other half of a change that has its own entry)."""
    ident = (after or before or {})["id"]
    now = utc_now()
    audit_id = conn.execute(
        insert(audit_log)
        .values(
            at=now,
            actor=ACTOR,
            action=f"race.{action}",
            target=f"race:{ident}",
            author=author,
            outcome="ok",
            detail={
                "action": f"race.{action}",
                "race_id": ident,
                "reason": reason,
                "before": before,
                "after": after,
                "revertable": True,
                **(extra or {}),
            },
        )
        .returning(audit_log.c.id)
    ).scalar_one()
    shown = after or before or {}
    if not feed:
        return int(audit_id)
    noun = "race" if (shown.get("kind") or RACE) == RACE else "event"
    verb = {"add": "add", "update": "change", "delete": "delete", "revert": "change"}[action]
    if action == "revert":
        verb = "add" if before is None else "delete" if after is None else "change"
    conn.execute(
        insert(coach_decision_log).values(
            subject_id=races.SUBJECT,
            at=now,
            kind="note",
            author=author or "user",
            entry_type="plan_change",
            for_date=date.fromisoformat(shown["date"]) if shown.get("date") else None,
            text=reason[:4000],
            meta={
                "action": f"plan.{noun}_{verb}",
                "plan": {
                    "action": f"{noun}_{verb}",
                    "name": shown.get("name"),
                    "date": shown.get("date"),
                    "sport": shown.get("sport"),
                    "kind": shown.get("kind"),
                    "race_id": ident,
                    "audit_id": audit_id,
                },
            },
        )
    )
    return int(audit_id)


def _expect(row: dict[str, Any], expect: str | None) -> None:
    is_race = (row.get("kind") or RACE) == RACE
    if expect == RACE and not is_race:
        raise RaceError("this is an event, not a race: add it with vibesynergy_event_add")
    if expect == "event" and is_race:
        raise RaceError("this is a race: add it with vibesynergy_race_add")


def add(
    engine: Engine,
    values: dict[str, Any],
    *,
    reason: str,
    author: str,
    expect: str | None = None,
    origin: str | None = None,
) -> dict[str, Any]:
    """Add one race or event. ``expect`` (``race`` or ``event``) refuses the other kind.
    ``origin``: who made it (``ORIGINS``); by default from ``author`` (``origin_for``)."""
    why = _reason(reason)
    origin = origin or origin_for(author)
    row = validate(values)
    _expect({**row, "id": row["name"]}, expect)
    now = utc_now()
    with engine.begin() as conn:
        same = _duplicate(conn, row, None)
        if same is not None:
            raise _twice(same, "change that one instead")
        ids = {r for (r,) in conn.execute(select(calendar_item.c.id))}
        ident = base = races.slug(row["date"], row["name"])
        n = 2
        while ident in ids:
            ident, n = f"{base}-{n}", n + 1
        links = {} if row["repeat"] else copies(conn, row)
        conn.execute(
            insert(calendar_item).values(
                id=ident,
                subject_id=races.SUBJECT,
                links=links,
                origin=origin,
                created_at=now,
                updated_at=now,
                **row,
            )
        )
        stored = dict(
            conn.execute(select(calendar_item).where(calendar_item.c.id == ident)).mappings().one()
        )
        audit_id = _record(
            conn, action="add", reason=why, author=author, before=None, after=_snapshot(stored)
        )
    return {"race": public(stored), "audit_id": audit_id, "linked": links}


def _live(conn: Any, ident: str) -> dict[str, Any]:
    found = (
        conn.execute(select(calendar_item).where(calendar_item.c.id == ident)).mappings().first()
    )
    if found is None or found["deleted_at"] is not None:
        raise RaceError(f"there is no race or event {ident!r}")
    return dict(found)


# Dates of a repeating event (#424) ------------------------------------------------------


def _series_of(conn: Any, ident: str) -> tuple[dict[str, Any], date, dict[str, Any]] | None:
    """For an occurrence id: the series row, the date it stands for, and that date as a row
    (the row changed on its own, else the series' values on it). None for any other id, or
    a date that is not one of the series."""
    series_id, day = race_series.split_id(ident)
    if day is None:
        return None
    series = (
        conn.execute(select(calendar_item).where(calendar_item.c.id == series_id))
        .mappings()
        .first()
    )
    if series is None or series["deleted_at"] is not None or not series["repeat"]:
        return None
    series = dict(series)
    own = conn.execute(select(calendar_item).where(calendar_item.c.id == ident)).mappings().first()
    if own is not None and own["deleted_at"] is None:
        shown = race_series.occurrence(series, day, dict(own))
        # The date's own row wins, but its workout link falls back to the series' one.
        return series, day, {**shown, **dict(own), "workout_id": shown["workout_id"]}
    if day not in race_series.dates(series["repeat"], series["date"], day, day):
        return None
    return series, day, race_series.occurrence(series, day, None)


def _first_date(series: dict[str, Any]) -> date | None:
    return race_series.next_date(series["repeat"], series["date"], series["date"])


def _new_id(conn: Any, day: date, name: str) -> str:
    ids = {r for (r,) in conn.execute(select(calendar_item.c.id))}
    ident = base = races.slug(day, name)
    n = 2
    while ident in ids:
        ident, n = f"{base}-{n}", n + 1
    return ident


def _scope(scope: str | None, name: str) -> str:
    if scope not in SCOPES:
        raise RaceError(
            f"{name} repeats: say which dates with scope one (only this date), following "
            "(this date and the ones after it) or all",
            "scope",
        )
    return scope


def _set_rule(
    conn: Any,
    series: dict[str, Any],
    rule: dict[str, Any] | None,
    *,
    why: str,
    author: str,
    feed: bool = True,
) -> int:
    """Store a series' new rule (a skipped date, a new end) as one change with undo."""
    conn.execute(
        update(calendar_item)
        .where(calendar_item.c.id == series["id"])
        .values(repeat=rule, updated_at=utc_now())
    )
    stored = dict(
        conn.execute(select(calendar_item).where(calendar_item.c.id == series["id"]))
        .mappings()
        .one()
    )
    return _record(
        conn,
        action="update",
        reason=why,
        author=author,
        before=_snapshot(series),
        after=_snapshot(stored),
        feed=feed,
    )


def _change_occurrence(
    conn: Any,
    found: tuple[dict[str, Any], date, dict[str, Any]],
    values: dict[str, Any],
    scope: str | None,
    *,
    why: str,
    author: str,
) -> dict[str, Any]:
    series, day, current = found
    scope = _scope(scope, series["name"])
    if scope == "following" and day == _first_date(series):
        scope = "all"  # from its first date on is every date
    if scope == "all":
        given = dict(values)
        moved = given.pop("date", None)
        if moved not in (None, "") and race_series.split_id(f"x@{moved}")[1] != current["date"]:
            raise RaceError("to move every date, change the repeat days of the series", "move_all")
        return _change_row(conn, series["id"], series, given, why=why, author=author)
    if scope == "one":
        if values.get("repeat") not in (None, "", {}):
            raise RaceError("one date of a repeating event does not repeat on its own")
        row = validate({**values, "repeat": None}, current)
        own = (
            conn.execute(select(calendar_item).where(calendar_item.c.id == current["id"]))
            .mappings()
            .first()
        )
        if own is not None and own["deleted_at"] is None:
            return _change_row(conn, current["id"], dict(own), values, why=why, author=author)
        if all(row[k] == current.get(k) for k in FIELDS):
            return {"race": public(current), "audit_id": None, "changed": False}
        same = _duplicate(conn, row, current["id"])
        if same is not None:
            raise _twice(same, "change that one instead")
        now = utc_now()
        fields = {
            **row,
            "series_id": series["id"],
            "occurrence": day,
            "links": {},
            # Its workout link moves onto its own row (#424 phase d1).
            "workout_id": current.get("workout_id"),
            "updated_at": now,
            "deleted_at": None,
        }
        if own is not None:  # changed on its own before, and given back since: again
            conn.execute(
                update(calendar_item).where(calendar_item.c.id == current["id"]).values(**fields)
            )
        else:
            conn.execute(
                insert(calendar_item).values(
                    id=current["id"],
                    subject_id=races.SUBJECT,
                    origin=series.get("origin") or "own",
                    created_at=now,
                    **fields,
                )
            )
        stored = dict(
            conn.execute(select(calendar_item).where(calendar_item.c.id == current["id"]))
            .mappings()
            .one()
        )
        audit_id = _record(
            conn, action="add", reason=why, author=author, before=None, after=_snapshot(stored)
        )
        return {"race": public({**stored, "changed": True}), "audit_id": audit_id, "changed": True}
    # This date and the ones after it: the series ends the day before, a new one starts.
    rule = dict(series["repeat"])
    later = [d for d in rule.get("exdates") or [] if d >= day.isoformat()]
    ending = {
        **rule,
        "until": (day - timedelta(days=1)).isoformat(),
        "exdates": [d for d in rule.get("exdates") or [] if d < day.isoformat()],
    }
    ended = _set_rule(conn, series, ending, why=why, author=author, feed=False)
    base = {k: series.get(k) for k in FIELDS}
    base.update({"date": day, "repeat": {**rule, "exdates": later}})
    merged = {**base, **{k: v for k, v in values.items() if v is not None}}
    if isinstance(values.get("repeat"), dict) and "exdates" not in values["repeat"]:
        merged["repeat"] = {**values["repeat"], "exdates": later}
    if values.get("date") in (None, ""):
        merged["date"] = day
    row = validate(merged)
    if row["repeat"] is None:
        raise RaceError("the dates from here on need a repeat rule; to stop them, delete them")
    new_id = _new_id(conn, row["date"], row["name"])
    now = utc_now()
    # The workouts of the dates from here on go with the new series (copied: an undo of
    # the split gives the old series its dates back, with their workouts).
    later_workouts = {d: w for d, w in race_series.workouts(series).items() if d >= day.isoformat()}
    conn.execute(
        insert(calendar_item).values(
            id=new_id,
            subject_id=races.SUBJECT,
            links={"workouts": later_workouts} if later_workouts else {},
            origin=series.get("origin") or "own",
            created_at=now,
            updated_at=now,
            **row,
        )
    )
    stored = dict(
        conn.execute(select(calendar_item).where(calendar_item.c.id == new_id)).mappings().one()
    )
    audit_id = _record(
        conn,
        action="add",
        reason=why,
        author=author,
        before=None,
        after=_snapshot(stored),
        extra={"with": ended},
    )
    # One change, one undo: the end of the series knows the new one too.
    conn.execute(
        update(audit_log)
        .where(audit_log.c.id == ended)
        .values(detail={**_audit(conn, ended)["detail"], "with": audit_id})
    )
    return {
        "race": public(stored),
        "audit_id": audit_id,
        "audit_ids": [ended, audit_id],
        "ended": series["id"],
        "changed": True,
    }


def _change_row(
    conn: Any, ident: str, current: dict[str, Any], values: dict[str, Any], *, why: str, author: str
) -> dict[str, Any]:
    row = validate(values, current)
    same = _duplicate(conn, row, ident)
    if same is not None:
        raise _twice(same, "change that one instead")
    if all(row[k] == current.get(k) for k in FIELDS):
        return {"race": public(current), "audit_id": None, "changed": False}
    links = dict(current.get("links") or {})
    if row["date"] != current["date"] or _key(row["name"]) != _key(current["name"]):
        # A Garmin event, or an intervals.icu event VibeSynergy did not make, is the copy
        # of the day and name it had. VibeSynergy's own intervals.icu copy follows the
        # change (race_mirror).
        links.pop("garmin", None)
        if links.get("intervals") and not _own_copy(conn, str(links["intervals"])):
            links.pop("intervals")
    if not row["repeat"]:
        for target, ref in copies(conn, row, ident).items():
            links.setdefault(target, ref)
    conn.execute(
        update(calendar_item)
        .where(calendar_item.c.id == ident)
        .values(links=links, updated_at=utc_now(), **row)
    )
    stored = dict(
        conn.execute(select(calendar_item).where(calendar_item.c.id == ident)).mappings().one()
    )
    audit_id = _record(
        conn,
        action="update",
        reason=why,
        author=author,
        before=_snapshot(current),
        after=_snapshot(stored),
    )
    return {"race": public(stored), "audit_id": audit_id, "changed": True}


# An item linked to a training in RunSynergy (#425) follows RunSynergy: only its own notes
# and its workout are changed here, and it is not deleted here (#424 phase b). Every caller
# (portal, MCP, AI coach, plan drafts) obeys it; only the RunSynergy sync itself
# (``runsynergy_events.AUTHOR``) writes the rest.
SOURCE_AUTHOR = "runsynergy"
SOURCE_OWN = ("notes", "session")


def from_source(row: dict[str, Any] | None) -> bool:
    """Whether ``row`` comes from RunSynergy (a live link, not a removed one)."""
    return bool(row and public(row).get("runsynergy"))


def _guard_source(row: dict[str, Any], author: str, values: dict[str, Any] | None = None) -> None:
    if author in (SOURCE_AUTHOR, "preview") or not from_source(row):
        return
    if values is None:
        raise RaceError(
            "this item comes from RunSynergy and cannot be deleted here", code="from_source"
        )
    locked = sorted(k for k, v in values.items() if v is not None and k not in SOURCE_OWN)
    if locked:
        raise RaceError(
            "this item comes from RunSynergy: only its notes and workout can be changed here, "
            f"not {', '.join(locked)}",
            code="from_source",
        )


def change(
    engine: Engine,
    ident: str,
    values: dict[str, Any],
    *,
    reason: str,
    author: str,
    expect: str | None = None,
    scope: str | None = None,
) -> dict[str, Any]:
    """Change one race or event: what ``values`` sets (None keeps, "" clears). For one date
    of a repeating event (its occurrence id) ``scope`` says which dates: ``one`` (only this
    one: a row of its own), ``following`` (the series ends the day before and a new one
    starts with the change) or ``all`` (the series itself)."""
    why = _reason(reason)
    with engine.begin() as conn:
        current = get_on(conn, ident)
        if current is None:
            raise RaceError(f"there is no race or event {ident!r}")
        _expect(current, expect)
        _guard_source(current, author, values)
        return _change_on(conn, ident, values, why=why, author=author, scope=scope)


def get_on(conn: Any, ident: str) -> dict[str, Any] | None:
    """``get`` inside a transaction; None for a deleted one."""
    found = (
        conn.execute(select(calendar_item).where(calendar_item.c.id == ident)).mappings().first()
    )
    if found is not None and found["deleted_at"] is None:
        return dict(found)
    hit = _series_of(conn, ident)
    return hit[2] if hit is not None else None


def delete(
    engine: Engine,
    ident: str,
    *,
    reason: str,
    author: str,
    expect: str | None = None,
    scope: str | None = None,
) -> dict[str, Any]:
    """Delete one race or event. The row stays (``deleted_at``), so ``revert`` brings it
    back; the mirror removes its intervals.icu copy. Garmin is never touched. For one date
    of a repeating event ``scope``: ``one`` skips that date (``exdates``), ``following`` ends
    the series the day before, ``all`` deletes the series."""
    why = _reason(reason)
    with engine.begin() as conn:
        current = get_on(conn, ident)
        if current is not None:
            _guard_source(current, author)
        return _delete_on(conn, ident, why=why, author=author, expect=expect, scope=scope)


def _delete_on(
    conn: Any, ident: str, *, why: str, author: str, expect: str | None, scope: str | None
) -> dict[str, Any]:
    found = _series_of(conn, ident)
    if found is not None:
        series, day, current = found
        _expect(current, expect)
        scope = _scope(scope, series["name"])
        if scope == "following" and day == _first_date(series):
            scope = "all"
        if scope != "all":
            rule = dict(series["repeat"])
            if scope == "one":
                rule["exdates"] = sorted({*(rule.get("exdates") or []), day.isoformat()})
            else:
                rule["until"] = (day - timedelta(days=1)).isoformat()
                rule["exdates"] = [d for d in rule.get("exdates") or [] if d < day.isoformat()]
            audit_id = _set_rule(conn, series, rule, why=why, author=author)
            return {"race": {**public(current), "deleted": True}, "audit_id": audit_id}
        ident = series["id"]
    current = _live(conn, ident)
    _expect(current, expect)
    conn.execute(
        update(calendar_item).where(calendar_item.c.id == ident).values(deleted_at=utc_now())
    )
    audit_id = _record(
        conn,
        action="delete",
        reason=why,
        author=author,
        before=_snapshot(current),
        after=None,
    )
    return {"race": {**public(current), "deleted": True}, "audit_id": audit_id}


def _change_on(
    conn: Any, ident: str, values: dict[str, Any], *, why: str, author: str, scope: str | None
) -> dict[str, Any]:
    found = _series_of(conn, ident)
    own = conn.execute(select(calendar_item).where(calendar_item.c.id == ident)).mappings().first()
    if found is not None:
        if scope == "one" and own is not None and own["deleted_at"] is None:
            return _change_row(conn, ident, dict(own), values, why=why, author=author)
        return _change_occurrence(conn, found, values, scope, why=why, author=author)
    return _change_row(conn, ident, _live(conn, ident), values, why=why, author=author)


def pending_rows(
    engine: Engine, ident: str, values: dict[str, Any] | None, scope: str | None
) -> list[dict[str, Any]]:
    """The rows a change (``values``) or delete (None) of a date of a repeating event would
    leave, without writing: ``[{"id", "row"}]`` (``row`` None when it is gone), for the
    preview (``races.pending``). The write is done and rolled back, so the preview and the
    save never disagree."""
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            if values is None:
                done = _delete_on(
                    conn, ident, why="preview", author="preview", expect=None, scope=scope
                )
            else:
                done = _change_on(conn, ident, values, why="preview", author="preview", scope=scope)
            series, _ = race_series.split_id(ident)
            touched = {ident, series, str(done["race"]["id"])}
            rows = {
                r["id"]: dict(r)
                for r in conn.execute(
                    select(calendar_item).where(calendar_item.c.id.in_(touched))
                ).mappings()
            }
        finally:
            trans.rollback()
    return [
        {"id": key, "row": None if row["deleted_at"] is not None else row}
        for key, row in rows.items()
    ]


def revert(engine: Engine, audit_id: int, *, reason: str, author: str) -> dict[str, Any]:
    """Undo one race or event change (its ``audit_id``): an add is deleted, a delete comes
    back, a change gets its earlier values. Refused when the race changed after it (undo
    that later change first) or when it would make a duplicate. A change of "this date and
    the ones after it" (#424) is two writes (the series ends, a new one starts) and one undo:
    either one undoes both."""
    why = _reason(reason)
    with engine.begin() as conn:
        first = _audit(conn, audit_id)
        partner = (first["detail"] or {}).get("with")
        pair: set[int] = {int(audit_id), *([int(partner)] if partner else [])}
        ids: list[int] = sorted(pair, reverse=True)
        done = [_revert_on(conn, i, why=why, author=author, feed=i == int(audit_id)) for i in ids]
    stored = done[-1][0]  # with a pair: the series that ended is the one that is back
    new_id = done[ids.index(int(audit_id))][1]
    return {
        "race": public(stored),
        "audit_id": new_id,
        "reverts": int(audit_id),
    }


def added(engine: Engine, audit_id: int) -> dict[str, Any] | None:
    """The race or event that undoing this change would take away: the change added it."""
    with engine.connect() as conn:
        detail = _audit(conn, audit_id)["detail"] or {}
    if detail.get("before") is not None or detail.get("with"):
        return None  # it gets its earlier values or comes back
    return detail.get("after")


def _audit(conn: Any, audit_id: int) -> Any:
    found = (
        conn.execute(
            select(audit_log).where(audit_log.c.id == int(audit_id), audit_log.c.actor == ACTOR)
        )
        .mappings()
        .first()
    )
    if found is None:
        raise RaceError(f"there is no race or event change {audit_id}")
    return found


def _revert_on(
    conn: Any, audit_id: int, *, why: str, author: str, feed: bool = True
) -> tuple[dict[str, Any], int]:
    detail = _audit(conn, audit_id)["detail"] or {}
    if not detail.get("revertable"):
        raise RaceError(f"change {audit_id} cannot be undone")
    before, after = detail.get("before"), detail.get("after")
    ident = (after or before or {}).get("id")
    current = (
        conn.execute(select(calendar_item).where(calendar_item.c.id == ident)).mappings().first()
    )
    if current is None:
        raise RaceError(f"there is no race or event {ident!r}")
    current = dict(current)
    now_snap = None if current["deleted_at"] is not None else _snapshot(current)
    if _comparable(now_snap) != _comparable(after):
        raise RaceError(
            f"{current['name']} changed after change {audit_id}: undo the later change first",
            "changed_since",
            name=current["name"],
        )
    if before is None:
        conn.execute(
            update(calendar_item).where(calendar_item.c.id == ident).values(deleted_at=utc_now())
        )
    else:
        row = _from_snapshot(before)
        same = _duplicate(conn, row, ident)
        if same is not None:
            raise _twice(same, "undoing would make it twice")
        conn.execute(
            update(calendar_item)
            .where(calendar_item.c.id == ident)
            .values(deleted_at=None, updated_at=utc_now(), **row)
        )
    stored = dict(
        conn.execute(select(calendar_item).where(calendar_item.c.id == ident)).mappings().one()
    )
    new_id = _record(
        conn,
        action="revert",
        reason=why,
        author=author,
        before=now_snap,
        after=None if before is None else _snapshot(stored),
        extra={"reverts": int(audit_id)},
        feed=feed,
    )
    return stored, new_id


def _comparable(snap: dict[str, Any] | None) -> dict[str, Any] | None:
    """A snapshot without its links: a copy linked later is no change to undo first."""
    if snap is None:
        return None
    return {k: snap.get(k) for k in ("id", *FIELDS)}


def history(engine: Engine, ident: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """The latest race and event changes (newest first), with the audit_id to undo one."""
    query = select(audit_log).where(audit_log.c.actor == ACTOR)
    if ident:
        query = query.where(audit_log.c.target == f"race:{ident}")
    with engine.connect() as conn:
        rows = conn.execute(query.order_by(audit_log.c.id.desc()).limit(limit)).mappings()
        out = []
        for r in rows:
            detail = r["detail"] or {}
            shown = detail.get("after") or detail.get("before") or {}
            out.append(
                {
                    "audit_id": r["id"],
                    "at": r["at"].isoformat(),
                    "action": r["action"],
                    "race_id": detail.get("race_id"),
                    "name": shown.get("name"),
                    "date": shown.get("date"),
                    "author": r["author"],
                    "reason": detail.get("reason"),
                }
            )
    return out


def describe(engine: Engine, action: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """What a proposed race or event change would do, checked without writing, for the
    athlete under Waiting for you (``plan_proposals``)."""
    a = {k: v for k, v in arguments.items() if k not in ("race_id", "scope")}
    if action == "add":
        row = validate(a)
        noun = "race" if row["kind"] == RACE else "event"
        with engine.connect() as conn:
            same = _duplicate(conn, row, None)
        if same is not None:
            raise _twice(same, "change that one instead")
        return _summary(f"{noun}_add", row)
    if action == "revert":
        with engine.connect() as conn:
            found = (
                conn.execute(
                    select(audit_log).where(
                        audit_log.c.id == int(arguments.get("audit_id") or 0),
                        audit_log.c.actor == ACTOR,
                    )
                )
                .mappings()
                .first()
            )
        if found is None:
            raise RaceError(f"there is no race or event change {arguments.get('audit_id')}")
        detail = found["detail"] or {}
        shown = detail.get("before") or detail.get("after") or {}
        noun = "race" if (shown.get("kind") or RACE) == RACE else "event"
        return {**_summary(f"{noun}_revert", _from_snapshot(shown))}
    ident = str(arguments.get("race_id") or "")
    with engine.connect() as conn:
        found = _series_of(conn, ident)
        current = found[2] if found is not None else _live(conn, ident)
    scope = None
    if found is not None:
        scope = _scope(arguments.get("scope"), found[0]["name"])
    noun = "race" if (current.get("kind") or RACE) == RACE else "event"
    if action == "workout":
        if not current.get("session"):
            raise RaceError("this event carries no workout")
        return {**_summary("event_change", current), "workout": arguments.get("name") or True}
    if action == "delete":
        out = _summary(f"{noun}_delete", current)
    else:
        if found is not None and scope == "all":
            a.pop("date", None)
        row = validate({**a, "repeat": None} if scope == "one" else a, current)
        out = _summary(f"{noun}_change", row)
        if row["date"] != current["date"]:
            out["from_date"] = current["date"].isoformat()
    if scope is not None:
        out["scope"] = scope
    return out


def _summary(action: str, row: dict[str, Any]) -> dict[str, Any]:
    day = row.get("date")
    return {
        "action": action,
        "name": row.get("name"),
        "date": day.isoformat() if isinstance(day, date) else day,
        "sport": row.get("sport"),
        "kind": row.get("kind"),
        "priority": row.get("priority"),
    }


def upcoming_events(engine: Engine, today: date) -> list[dict[str, Any]]:
    """Events (not races) that are not over yet, for the AI coach's state."""
    return listing(engine, since=today, kind="event")


# Making the workout of an event (#424) -------------------------------------------------


def attach_workout(engine: Engine, ident: str, session_id: str) -> dict[str, Any]:
    """Link a planned session already in the plan VibeSynergy leads as the workout of an
    event (or of one date of a repeating one): same day, the event carries a workout, and
    the session is not another item's workout. It is then delivered as that event's."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_session

    current = get(engine, ident)
    if current is None or current.get("deleted_at") is not None:
        raise RaceError(f"there is no race or event {ident!r}")
    if current.get("repeat"):
        raise RaceError("a repeating event gets its workout per date: use the date's id")
    if not current.get("session"):
        raise RaceError("this event carries no workout")
    plan_id = plan_model.leading_plan(engine)
    with engine.begin() as conn:
        row = (
            conn.execute(
                select(plan_session.c.id, plan_session.c.date, plan_session.c.status).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.id == session_id
                )
            )
            .mappings()
            .first()
        )
        if row is None or row["status"] != "planned":
            raise RaceError(f"there is no planned session {session_id!r} in the plan")
        if row["date"] != current["date"]:
            raise RaceError("the session is on another day than the event")
        for other in conn.execute(
            select(calendar_item.c.id, calendar_item.c.workout_id, calendar_item.c.links).where(
                calendar_item.c.deleted_at.is_(None)
            )
        ).mappings():
            dated = race_series.workouts({"links": other["links"] or {}})
            owners = [str(other["id"])] if other["workout_id"] == session_id else []
            owners += [f"{other['id']}@{d}" for d, sid in dated.items() if sid == session_id]
            for owner in owners:
                if owner != str(current["id"]):
                    raise RaceError(f"that session is already the workout of {owner!r}")
    state = session_states(engine, [current]).get(str(current["id"])) or {}
    if state.get("session_id") and state["session_id"] != session_id:
        raise RaceError(
            "this event already has a workout: change that one (description or template_id) "
            "or remove it first"
        )
    with engine.begin() as conn:
        link_workout(conn, str(current["id"]), session_id)
    return {"session_id": session_id, "date": current["date"].isoformat()}


def make_workout(
    engine: Engine,
    ident: str,
    *,
    name: str,
    description: str,
    author: str,
    sport: str | None = None,
    minutes: int | None = None,
) -> dict[str, Any]:
    """Fill the empty workout of an event (or of one date of a repeating one): a planned
    session of its sport on that day, written by hand (no template), so a plan rebuild
    keeps it and it is delivered like every planned session. ``description`` is
    intervals.icu step text; with ``minutes`` it is one line on what the workout is, and
    the steps are one timed step of those minutes ("Make one" in the portal). ``sport`` or
    ``minutes`` other than the event's own change its workout first (that date only). Raises
    ``RaceError`` when there is no such event, it carries no workout, the day is past, or
    there is no plan VibeSynergy leads. ``name`` empty: the event's name."""
    from vibesynergy.query import plan_model, self_contained

    current = get(engine, ident)
    if current is None or current.get("deleted_at") is not None:
        raise RaceError(f"there is no race or event {ident!r}")
    if current.get("repeat"):
        raise RaceError("a repeating event gets its workout per date: use the date's id")
    session = current.get("session")
    if not session:
        raise RaceError("this event carries no workout")
    name = (name or "").strip() or str(current.get("name") or "")
    if not (description or "").strip():
        raise RaceError("the workout needs its steps")
    if plan_model.leading_plan(engine) is None:
        raise RaceError("there is no plan VibeSynergy leads yet: make a plan first", "no_plan")
    if minutes is not None:
        line = " ".join(description.split())
        description = f"{line}\n\n- {_minutes(minutes, 'duration_min', 5)}m"
    wanted = {
        "sport": sport or session["sport"],
        "duration_min": minutes or session.get("duration_min"),
    }
    if wanted != {k: session.get(k) for k in wanted}:
        scope = "one" if current.get("series_id") else None
        change(
            engine, ident, {"session": wanted}, reason="workout made", author=author, scope=scope
        )
        session = wanted
    try:
        self_contained.refuse(description)
    except ValueError as exc:
        raise RaceError(str(exc)) from exc
    day = current["date"]
    from vibesynergy.store.schema import plan_session

    # A workout it already has is replaced in place (#424 phase d1: the link says which).
    state = session_states(engine, [{**current, "session": session}]).get(str(current["id"]))
    existing = (state or {}).get("session_id")
    with engine.connect() as conn:
        if existing:
            slot = conn.execute(
                select(plan_session.c.slot).where(plan_session.c.id == existing)
            ).scalar()
        else:
            taken = {
                r.slot
                for r in conn.execute(select(plan_session.c.slot).where(plan_session.c.date == day))
            }
            slot = next(
                s for s in ("event", *(f"event-{n}" for n in range(2, 20))) if s not in taken
            )
    try:
        done = plan_model.set_session(
            engine,
            session_id=existing,
            day=day,
            name=name.strip()[:200],
            sport=item_sports.plan_type(session["sport"]),
            description=description,
            reason=f"Workout for {current['name']}",
            author=author,
            slot=slot,
        )
    except ValueError as exc:
        raise RaceError(str(exc)) from exc
    # The explicit link (#424 phase d1): this session is the item's workout.
    with engine.begin() as conn:
        link_workout(conn, str(current["id"]), done["session_id"])
    return {"session_id": done["session_id"], "date": day.isoformat()}
