"""Portal preferences kept on the server, so they are the same on the phone and the laptop: the
menu (order of the homes and their tabs, hidden tabs), the start page's blocks (order,
hidden ones, the period of the best runs), how the day page is laid out,
how often open pages reload, and where each kind of alert goes. One small JSON file in the
data folder; the page knows the defaults and merges these over them, so an id the page no
longer has is simply ignored.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from vibesynergy.core import localisation

FILE = localisation.PREFS_FILE
ID = re.compile(r"[a-z][a-z0-9_-]{0,31}")
MAX_IDS = 64


def path(data_dir: Path) -> Path:
    return data_dir / FILE


def read(data_dir: Path) -> dict[str, Any] | None:
    """The stored preferences, ``{}`` when there are none yet; None when the file is there but
    cannot be read, so nobody can say what the athlete chose."""
    try:
        stored = json.loads(path(data_dir).read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return _migrate(stored) if isinstance(stored, dict) else None


def load(data_dir: Path) -> dict[str, Any]:
    return read(data_dir) or {}


def _migrate(stored: dict[str, Any]) -> dict[str, Any]:
    """The old intervals.icu-only switch ``garmin_rides`` (+ ``garmin_rides_since``) is the
    Garmin target of ``sync_targets`` (#559): on stays on, with its since time. The file is
    rewritten at the next save."""
    if "garmin_rides" not in stored and "garmin_rides_since" not in stored:
        return stored
    out = {k: v for k, v in stored.items() if k not in ("garmin_rides", "garmin_rides_since")}
    targets = out.get("sync_targets")
    targets = dict(targets) if isinstance(targets, dict) else {}
    if "garmin" not in targets:
        entry: dict[str, Any] = {"on": stored.get("garmin_rides") is True}
        since = stored.get("garmin_rides_since")
        if isinstance(since, str) and since:
            entry["since"] = since
        if entry["on"] or "since" in entry:
            targets["garmin"] = entry
    if targets:
        out["sync_targets"] = targets
    return out


# Held while preferences are read, changed and written; take it around a read whose result
# goes back in, so two changes at once never drop one of them.
LOCK = threading.RLock()


def save(data_dir: Path, changes: dict[str, Any]) -> dict[str, Any]:
    """Validate and merge ``changes`` (a key set to None goes back to the default)."""
    with LOCK:
        return _save(data_dir, changes)


def _save(data_dir: Path, changes: dict[str, Any]) -> dict[str, Any]:
    found = read(data_dir)
    # An unreadable file is replaced: what sends something out by itself then stays off until
    # the athlete chooses it again.
    prefs = {"garmin_routes": False} if found is None else found
    # Preferences nothing reads any more; an older file keeps them until the next save.
    for key in RETIRED:
        prefs.pop(key, None)
    for key, value in changes.items():
        check = VALIDATORS.get(key)
        if check is None:
            raise ValueError(f"unknown preference {key!r}")
        if value is None:
            prefs.pop(key, None)
        else:
            prefs[key] = check(value)
    target = path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False, suffix=".tmp") as tmp:
        json.dump(prefs, tmp, indent=2)
    os.replace(tmp.name, target)
    return prefs


def _mark(value: Any) -> str:
    """The mark in front of VibeSynergy's Garmin workouts: an emoji or symbol, no letters,
    digits or spaces, so a name still compares without it (``garmin_strength.name_key``)."""
    text = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(text) <= 8 or re.search(r"[\w\s]", text):
        raise ValueError("garmin_mark: one emoji or symbol, no letters, digits or spaces")
    return text


MARK_TYPES = (
    "strength_training",
    "pilates",
    "yoga",
    "mobility",
    "run",
    "ride",
    "swim",
    "multisport",
)
# Types from #70, replaced by one multisport (#72): dropped when the marks are saved again.
OLD_MARK_TYPES = ("brick", "duathlon", "triathlon")


def _marks(value: Any) -> dict[str, str]:
    """A mark per workout type; a type left out gets its default (``TYPE_MARKS``)."""
    known = (*MARK_TYPES, *OLD_MARK_TYPES)
    if not isinstance(value, dict) or any(k not in known for k in value):
        raise ValueError(f"garmin_marks: marks for {', '.join(MARK_TYPES)}")
    return {
        k: _mark(v)
        for k, v in value.items()
        if k in MARK_TYPES and isinstance(v, str) and v.strip()
    }


def _sports(value: Any) -> list[str]:
    allowed = ("swim", "run", "ride")
    if not isinstance(value, list) or any(v not in allowed for v in value):
        raise ValueError(f"garmin_delivery: a list of {', '.join(allowed)}")
    return sorted(set(value))


def _iso_time(value: Any, name: str) -> str:
    from datetime import datetime

    try:
        datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: a date and time") from None
    return value


SYNC_TARGETS = ("garmin", "strava", "intervals")


def _sync_targets(value: Any) -> dict[str, Any]:
    """{target: {"on": bool, "since": time, "strava": bool}}: send an activity a service is
    missing there (#559). ``since`` is when the switch went on; only activities after it are
    sent. ``strava``: also Strava-only activities, built into a file."""
    if not isinstance(value, dict):
        raise ValueError("sync_targets: an object")
    out: dict[str, Any] = {}
    for target, entry in value.items():
        if target not in SYNC_TARGETS or not isinstance(entry, dict):
            raise ValueError(f"sync_targets: one of {', '.join(SYNC_TARGETS)}")
        clean: dict[str, Any] = {"on": _bool(entry.get("on", False), "sync_targets.on")}
        if entry.get("since") is not None:
            clean["since"] = _iso_time(entry["since"], "sync_targets.since")
        if entry.get("strava") is not None:
            clean["strava"] = _bool(entry["strava"], "sync_targets.strava")
        out[target] = clean
    return out


def _ids(value: Any, what: str) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_IDS:
        raise ValueError(f"{what}: a list of at most {MAX_IDS} ids")
    for item in value:
        if not isinstance(item, str) or not ID.fullmatch(item):
            raise ValueError(f"{what}: {item!r} is not a page or section id")
    if len(set(value)) != len(value):
        raise ValueError(f"{what}: an id is listed twice")
    return list(value)


def _nav(value: Any) -> dict[str, Any]:
    """{"homes": [ids], "tabs": {home: [ids]}, "hidden": [ids]}, all optional (#247). The
    menu before #247 saved "sections" and "pages"; they are still accepted and kept, but the
    portal no longer reads them."""
    keys = {"homes", "tabs", "sections", "pages", "hidden"}
    if not isinstance(value, dict) or set(value) - keys:
        raise ValueError("nav: an object with homes, tabs and hidden")
    nav: dict[str, Any] = {}
    for key in ("homes", "sections", "hidden"):
        if key in value:
            nav[key] = _ids(value[key], f"nav.{key}")
    for key in ("tabs", "pages"):
        if key in value:
            groups = value[key]
            if not isinstance(groups, dict) or len(groups) > MAX_IDS:
                raise ValueError(f"nav.{key}: an object of home id -> tab ids")
            nav[key] = {
                _ids([group], f"nav.{key}")[0]: _ids(ids, f"nav.{key}.{group}")
                for group, ids in groups.items()
            }
    return nav


DAY_VIEWS = ("smart", "widgets", "list")


def _day_view(value: Any) -> str:
    if value not in DAY_VIEWS:
        raise ValueError(f"day_view: one of {', '.join(DAY_VIEWS)}")
    return value


def _refresh_min(value: Any) -> int:
    """Minutes between reloads of an open page that shows data (0: never)."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 240:
        raise ValueError("refresh_min: whole minutes from 0 (never) to 240")
    return value


# The plan horizon (#195, #229): the days ahead, today included, that the AI coach adapts
# daily, that VibeSynergy keeps on Garmin and checks, and where the primary AI coach may fill
# a free slot without a separate approval. One setting (Settings → Plan), read by every
# consumer through ``horizon_days``.
HORIZON_DEFAULT = 9
HORIZON_MIN = 7
HORIZON_MAX = 14


def _horizon_days(value: Any) -> int:
    """Days ahead VibeSynergy keeps on Garmin and checks (/#195): 7 to 14, default 9."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not HORIZON_MIN <= value <= HORIZON_MAX
    ):
        raise ValueError(f"plan_horizon_days: whole days from {HORIZON_MIN} to {HORIZON_MAX}")
    return value


def horizon_days(data_dir) -> int:
    """The plan horizon in days, today included: the one setting every consumer reads."""
    if data_dir is None:
        return HORIZON_DEFAULT
    value = load(data_dir).get("plan_horizon_days")
    ok = isinstance(value, int) and not isinstance(value, bool)
    return value if ok and HORIZON_MIN <= value <= HORIZON_MAX else HORIZON_DEFAULT


def _weather_location(value: Any) -> dict[str, Any]:
    """A fixed place for the calendar's weather: a name and its coordinates."""
    if not isinstance(value, dict) or set(value) - {"name", "latitude", "longitude"}:
        raise ValueError("weather_location: name, latitude and longitude")
    name = str(value.get("name") or "").strip()
    try:
        lat, lon = float(value["latitude"]), float(value["longitude"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("weather_location: latitude and longitude as numbers") from exc
    if not name or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("weather_location: a name and valid coordinates")
    return {"name": name[:120], "latitude": round(lat, 4), "longitude": round(lon, 4)}


def weather_location(data_dir) -> dict[str, Any] | None:
    value = load(data_dir).get("weather_location")
    return value if isinstance(value, dict) else None


def _bool(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{what}: true or false")
    return value


def _one_of(value: Any, what: str, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise ValueError(f"{what}: one of {', '.join(allowed)}")
    return value


ALERT_CHANNELS = ("portal", "email", "push")
RETIRED_CHANNELS = ("whatsapp",)  # removed 31-10-2026; an old page may still send it


def _alert_routes(value: Any) -> dict[str, list[str]]:
    """{kind: [channels]}: where each kind of alert goes (vibesynergy.alerts.KINDS)."""
    if not isinstance(value, dict) or len(value) > MAX_IDS:
        raise ValueError("alert_routes: an object of alert kind -> channels")
    out = {}
    for kind, channels in value.items():
        _ids([kind], "alert_routes")
        if not isinstance(channels, list) or set(channels) - set(ALERT_CHANNELS + RETIRED_CHANNELS):
            raise ValueError(f"alert_routes.{kind}: channels from {', '.join(ALERT_CHANNELS)}")
        out[kind] = [c for c in ALERT_CHANNELS if c in channels]
    return out


# Periods for best running efforts on the start page; vibesynergy.query.start_page has them.
BEST_RUN_PERIODS = ("last_90d", "last_365d", "this_year", "all")
BEST_SPORTS = ("run", "bike", "swim", "other", "all")

# Colour themes; the portal's theme.js has the same list.
PALETTES = ("vibesynergy", "volt", "stroom", "hartslag")

# The "add approved workouts to Garmin" switch left with the plan flows
# intervals.icu → Garmin.
RETIRED = ("garmin.workout_push",)


def _plan_builder(value: Any) -> dict[str, Any]:
    from vibesynergy.query import plan_builder

    # What is stored again, not a change: a choice of builder kept from when plan templates
    # were switched on is left out while they are off.
    return plan_builder.validate(plan_builder.known(value) if isinstance(value, dict) else value)


def _exercise_pictures(value: Any) -> str:
    """The picture set the exercise library shows (#300): a set id, or ``none``. A set that
    is not installed falls back to the first installed one when read."""
    from vibesynergy.query import exercise_pictures

    if not isinstance(value, str) or not (
        value == exercise_pictures.NONE or exercise_pictures.SET_ID.match(value)
    ):
        raise ValueError("exercise_pictures: a picture set id, or none")
    return value


def _fixed_events(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("done"), str):
        raise ValueError("fixed_events: an object with the date it was done")
    return value


def _athlete_name(value: Any) -> str:
    """How the coach names the athlete; one to forty characters."""
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 40:
        raise ValueError("athlete_name: a name of 1 to 40 characters")
    return value.strip()


def _inbox_seen_at(value: Any) -> str:
    """Up to when everything under Waiting for you was marked as read (an ISO moment)."""
    from datetime import datetime

    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError("inbox_seen_at: an ISO date and time") from exc
    return moment.isoformat()


def _inbox_read(value: Any) -> list[str]:
    """Notices read one by one since then (their keys)."""
    if not isinstance(value, list) or len(value) > 300:
        raise ValueError("inbox_read: a list of at most 300 keys")
    if not all(isinstance(key, str) and 0 < len(key) <= 200 for key in value):
        raise ValueError("inbox_read: keys are short texts")
    return value


def _plan_hours_kept(value: Any) -> dict[str, str]:
    """Weeks (their Monday) whose "target vs. feasible" line was left as it is, each with the
    target and range it was said about (#679): the line returns when those change."""
    from datetime import date

    if not isinstance(value, dict):
        raise ValueError("plan_hours_kept: an object of Monday to what was left")
    out: dict[str, str] = {}
    for key, seen in value.items():
        try:
            date.fromisoformat(str(key))
        except ValueError as exc:
            raise ValueError("plan_hours_kept: keys are dates (YYYY-MM-DD)") from exc
        if not isinstance(seen, str) or len(seen) > 60:
            raise ValueError("plan_hours_kept: values are short texts")
        out[str(key)] = seen
    return dict(sorted(out.items())[-60:])


def _ready_week_done(value: Any) -> str:
    """The Monday of the last week of walking and running after which you chose to go on."""
    from datetime import date

    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as exc:
        raise ValueError("ready_week_done: a date (YYYY-MM-DD)") from exc


VALIDATORS = {
    "ready_week_done": _ready_week_done,
    "inbox_seen_at": _inbox_seen_at,
    "inbox_read": _inbox_read,
    "plan_hours_kept": _plan_hours_kept,
    "athlete_name": _athlete_name,
    "nav": _nav,
    "day_view": _day_view,
    "refresh_min": _refresh_min,
    "alert_routes": _alert_routes,
    # The start page's blocks: their order and the ones switched off. The page knows
    # the blocks and their default order; an id it no longer has is ignored.
    "dashboard_order": lambda value: _ids(value, "dashboard_order"),
    "dashboard_hidden": lambda value: _ids(value, "dashboard_hidden"),
    # Folded and opened blocks (#247). No longer read: open_parts.py keeps what is open on
    # every screen (#960). Kept so saved values and an open older page still validate.
    "dashboard_collapsed": lambda value: _ids(value, "dashboard_collapsed"),
    "dashboard_expanded": lambda value: _ids(value, "dashboard_expanded"),
    # Blocks kept on the start page even while they have no data (otherwise left out).
    "dashboard_pinned": lambda value: _ids(value, "dashboard_pinned"),
    # The "Get started" guide on the start page was put away.
    "setup_guide_dismissed": lambda value: _bool(value, "setup_guide_dismissed"),
    "best_runs_period": lambda value: _one_of(value, "best_runs_period", BEST_RUN_PERIODS),
    "best_sport": lambda value: _one_of(value, "best_sport", BEST_SPORTS),
    "language": lambda value: _one_of(value, "language", ("auto", "en", "nl")),
    # Region and custom parts for dates, numbers and units (#436; core/localisation.py).
    "localisation": localisation.validate,
    "palette": lambda value: _one_of(value, "palette", PALETTES),
    # Copy diary notes to intervals.icu wellness comments, only while those are private.
    "intervals_icu.private_notes": lambda value: _bool(value, "intervals_icu.private_notes"),
    # Copy the plan, races and events to intervals.icu (#207); absent = on.
    "intervals_icu.plan_copy": lambda value: _bool(value, "intervals_icu.plan_copy"),
    # Sports VibeSynergy delivers to Garmin itself: swim first, run and ride later.
    "garmin_delivery": lambda value: _sports(value),
    # A route made at a workout goes to Garmin by itself (#988); absent = on.
    "garmin_routes": lambda value: _bool(value, "garmin_routes"),
    # Send an activity a service is missing there, once each, from every source (#559); off
    # by default. Replaces the intervals.icu-only ``garmin_rides`` of #477 (see ``_migrate``).
    "sync_targets": _sync_targets,
    # The mark in front of their names on Garmin; absent = ⚡ (garmin_strength.MARK).
    "garmin_mark": _mark,
    # One mark for everything ("one", the default), a mark per workout type ("per_type"), or
    # no mark at all ("none").
    "garmin_mark_mode": lambda value: _one_of(
        value, "garmin_mark_mode", ("one", "per_type", "none")
    ),
    "garmin_marks": _marks,
    "plan_horizon_days": _horizon_days,
    # The plan builder's settings: goal, sport, method and options.
    "plan_builder": lambda value: _plan_builder(value),
    # The fixed moments were turned into repeating events (#424, ``fixed_events``): when,
    # what it made and linked, and whether it was undone. Written by VibeSynergy only.
    "fixed_events": _fixed_events,
    # Daily advice (#89): ai (default: the AI coach decides colour, safety and words, the
    # rules are the fallback with a reason), rules (no AI) or off.
    "daily_advice": lambda value: _one_of(value, "daily_advice", ("ai", "rules", "off")),
    # Where the calendar's weather forecast is for; absent = where you last trained outside.
    "weather_location": _weather_location,
    # The exercise library's picture set (#300): a set id or "none"; absent = the first one.
    "exercise_pictures": _exercise_pictures,
    # An exercise the chosen set lacks takes its pictures from another installed set;
    # absent = on.
    "exercise_pictures_fill": lambda value: _bool(value, "exercise_pictures_fill"),
}
