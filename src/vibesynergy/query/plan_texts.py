"""The plan builder's warnings in the athlete's language (#273).

The builder writes its flag texts in Dutch, the plan's source language, and stores them in
the revision's flags together with the values they were made from. This module writes the
same sentences again in English from those values, for an athlete who chose English. Dutch
is never rewritten: the stored text is returned as it is, so Dutch output, old revisions
and the plan audits stay as they were. A flag this module cannot rebuild (an older revision
without the values, a kind it does not know) keeps its stored text.

The language comes from ``kb_language.pick_language``: the one the athlete chose in the
portal, else Dutch.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from vibesynergy.core.user_datetime import format_user_date

ROLE = {
    "key1": "key session",
    "key2": "second key session",
    "key3": "third key session",
    "long": "long session",
    "brick": "brick",
    "test": "test",
    "strength": "strength session",
    "easy": "easy session",
}
SPORT = {"run": "running", "ride": "cycling", "swim": "swimming", "strength": "strength"}
WHY = {
    "fixed": "a fixed moment or a light day",
    "fixed_single": "a fixed moment, and your method does not plan two sessions on one day",
    "hard_days": "the hard-day rule",
    "race": "the easy days around a race",
    "recovery": "the recovery after a race",
    "test_race": "the days around a race, where no test belongs",
    "off": "a day you cannot train",
    "event": "an event: a hard day or the easy day after it",
    "rest": "a rest day",
}
PROBLEM = {
    "eased": "The {what} did not fit anywhere else ({why}): the lighter version is in.",
    "dropped": "The {what} did not fit anywhere ({why}) and is not in the plan.",
    "missing": "The {what} is missing.",
    "too_long": "The {what} is longer than the knowledge base's maximum.",
    "too_short": "The {what} is shorter than the knowledge base's minimum.",
    "test_day": "A {sport} test shares its day with another {sport} session.",
    "merged": "The {what} landed on a day with another {sport} endurance session ({why}): "
    "that day keeps one, the shorter one was dropped.",
    "race_dropped": "The {what} is dropped in a race week ({why}): the week gets lighter, "
    "the other days do not get fuller.",
    "race_eased": "The {what} is lighter in a race week ({why}): the week gets lighter, "
    "the other days do not get fuller.",
    "race_shortened": "The {what} is shorter in a race week, as the knowledge base says.",
    "race_long": "The {what} is dropped: the race of that week is at least as long and is "
    "the long session.",
}
PLACEMENT = {
    "after_easy": "after an easy session",
    "rest_day": "on a rest day",
    "before_run": "before a run",
    "with_strength": "after a strength session",
}
KEY = {"per_week": "number per week", "minutes": "length", "placement": "timing"}
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
LIGHT = {"mobility": "Mobility", "core": "Core and stability"}
LIGHT_KEYS = ("per_week", "minutes", "placement")


def _weeks(days: list[str]) -> str:
    shown = ", ".join(format_user_date(date.fromisoformat(d)) for d in days[:6])
    return shown + (" …" if len(days) > 6 else "")


def _place(used: dict[str, Any]) -> str:
    from vibesynergy.query.plan_builder import placements

    places = " or ".join(PLACEMENT.get(p, p) for p in placements(used.get("placement")))
    days = used.get("days") or []
    if not days:
        return places
    on = "on " + ", ".join(DAYS[d] for d in days)
    if int(used.get("per_week") or 0) <= len(days) or not places:
        return on
    return f"{on}, otherwise {places}"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _light(flag: dict[str, Any]) -> str | None:
    used = {k: flag.get(k) for k in LIGHT_KEYS}
    if used["per_week"] is None or used["minutes"] is None:
        return None
    defaulted = [k for k in flag.get("from_method") or [] if k in LIGHT_KEYS]
    which = (
        "This is the training method's default"
        if len(defaulted) == len(LIGHT_KEYS)
        else "From the training method: " + ", ".join(KEY[k] for k in defaulted)
    )
    used["days"] = flag.get("days")
    return (
        f"{LIGHT[flag['kind']]}: {used['per_week']} per week, {used['minutes']} minutes, "
        f"{_place(used)}. {which}."
    )


def _per_week(flag: dict[str, Any]) -> str | None:
    name = {"mobility.per_week": "Mobility", "core.per_week": "Core and stability"}[flag["setting"]]
    if "placement" not in flag and not flag.get("days"):
        return None
    where = _place({"per_week": flag.get("from_method"), **flag})
    return (
        f"{name} {flag.get('from_method')} per week, as your method says ({where}), "
        f"did not fit in {_count(int(flag.get('weeks') or 0), 'week', 'weeks')}: fewer there, "
        f"at least {flag.get('used')}."
    )


def _setting(flag: dict[str, Any]) -> str | None:
    setting = flag.get("setting")
    if setting == "taper_weeks":
        race = f" before {flag['race']}" if flag.get("race") else ""
        return (
            f"Your chosen taper of {_count(int(flag.get('chosen') or 0), 'week', 'weeks')} did "
            f"not fit{race}: {_count(int(flag.get('used') or 0), 'week', 'weeks')} instead."
        )
    if setting in ("mobility.per_week", "core.per_week"):
        return _per_week(flag)
    if setting == "hours_min":
        return (
            f"Your chosen minimum of {flag.get('chosen'):g} h is above what you trained in "
            f"recent weeks: the plan starts at {flag.get('used'):g} h and builds from there."
        )
    return None


def _incomplete(flag: dict[str, Any]) -> str | None:
    problem = flag.get("problem")
    if problem not in PROBLEM or not flag.get("weeks"):
        return None
    role, sport = flag.get("role") or "", flag.get("sport") or ""
    what = f"{ROLE.get(role, role or 'session')} {SPORT.get(sport, sport)}".strip()
    text = PROBLEM[problem].format(
        what=what, why=WHY.get(flag.get("why") or "", flag.get("why") or ""), sport=SPORT.get(sport)
    )
    return f"{text} Weeks of {_weeks(flag['weeks'])}."


def _limits(flag: dict[str, Any]) -> str | None:
    sports, weeks = flag.get("sports"), flag.get("weeks")
    if not sports or not weeks:
        return None
    parts = [f"{SPORT.get(s, s)} up to {h:.1f} h" for s, h in sorted(sports.items())]
    return (
        f"Your hours target is higher than the sessions can hold in {len(weeks)} weeks "
        "(their limits are in the knowledge base): the hours of those weeks are lowered to "
        "what the sessions hold, " + " and ".join(parts) + f" under the target "
        f"({_weeks(weeks)}). You do not need to do anything; if you want those hours, add a "
        "day for that sport."
    )


def _relocated(flag: dict[str, Any]) -> str | None:
    count = flag.get("count")
    if not isinstance(count, int):
        return None
    return (
        f"{_count(count, 'session', 'sessions')} could not go on "
        f"{'its' if count == 1 else 'their'} day (fixed moment, rest day or the hard-day "
        "rule) and "
        f"{'is' if count == 1 else 'are'} on another free day of that week."
    )


def text(flag: dict[str, Any], language: str) -> str | None:
    """The flag's sentence in ``language``: the stored Dutch text for ``nl`` (and whenever
    English cannot be built from the flag's values), else the English one."""
    stored = flag.get("text")
    if language != "en":
        return stored
    kind = flag.get("kind")
    try:
        if kind == "setting":
            built = _setting(flag)
        elif kind in LIGHT:
            built = _light(flag)
        elif kind == "incomplete":
            built = _incomplete(flag)
        elif kind == "limits":
            built = _limits(flag)
        elif kind == "relocated":
            built = _relocated(flag)
        else:
            built = None
    except (KeyError, TypeError, ValueError):
        built = None
    return built or stored
