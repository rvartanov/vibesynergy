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
NO_SAY = "The knowledge base does not say "
# The race rules the builder reads and what it does without them (``RACE_RULE_TEXT``).
RACE_RULE = {
    "long_share": NO_SAY + "how much of the long session stays in the week of a {p} race: "
    "those long sessions stay as they are.",
    "recovery_days": NO_SAY + "how many days after a {p} race bring no test or hard session: "
    "only the easy days after the race apply.",
    "minutes_per_km": "The knowledge base has no pace per sport to estimate the length of a "
    "race without a goal time: such a race does not count as a long session and gets the "
    "shortest recovery.",
    "recovery_week_over_minutes": NO_SAY + "from what length a {p} race is followed by a "
    "recovery week: the week after stays a normal week.",
    "recovery_week_long_share": NO_SAY + "how much of the long session stays in the recovery "
    "week after a {p} race: that long session stays as it is.",
    "sharpen_per_sport": NO_SAY + "how many sharp sessions per sport fit in the week of a {p} "
    "race: that week keeps them as they are.",
    "heavy_strength_days": NO_SAY + "how many days before a {p} race there is no heavy "
    "strength: the strength training stays as it is.",
    "race_load_share": NO_SAY + "how much of a {p} race's own time counts in the hours of "
    "its week: those hours stay as they are.",
}
TEST_RULE = {
    "recent.test_fresh_weeks": NO_SAY + "how long a new threshold counts between two tests "
    "of a sport: the plan only keeps the method's spacing.",
    "tests.race_buffer_days": NO_SAY + "how many days around a race have no test: a test can "
    "be close to a race.",
    "tests.per_recovery_week": NO_SAY + "how many tests a recovery week may have: the method "
    "decides that alone.",
    "tests.retest_weeks": NO_SAY + "after how many weeks a sport with training at a share of "
    "its threshold is tested again: such a retest is not planned.",
    "hard_days.recovery_tests": "The method counts a test as a hard day and allows no hard day "
    "in a recovery week; the knowledge base does not say how many tests a recovery week may "
    "have: recovery weeks therefore have no test.",
}
BLOCK_WHAT = {
    "weeks": "the weeks until the race",
    "hours": "your hours per week",
    "hard_days": "the hard days of your method",
}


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
    if setting:
        return (
            f"Your chosen setting {setting} ({flag.get('chosen')}) did not fit: "
            f"{flag.get('used')} instead."
        )
    return None


def _rule_missing(flag: dict[str, Any]) -> str | None:
    """A knowledge-base rule that is missing, and what the plan does without it. Only the
    rules the builder wrote a sentence for; the others have no text to translate."""
    rule = str(flag.get("rule") or "")
    parts = rule.split(".")
    if not flag.get("text") or not rule:
        return None
    if rule in TEST_RULE:
        return TEST_RULE[rule]
    if rule == "limits":
        return (
            "The knowledge base has no limits per session yet ([limits]): no maximum or "
            "minimum per training; the hours follow the week pattern."
        )
    if rule == "race_sim.long_share":
        return (
            "After a race simulation a long session follows later that week; the knowledge "
            "base does not say how much shorter it is: it stays as it is."
        )
    if rule in ("mobility", "core") or parts[:2] in (
        ["mobility", "rotation"],
        ["core", "rotation"],
    ):
        name = "Mobility" if parts[0] == "mobility" else "Core and stability"
        what = "mobility" if parts[0] == "mobility" else "core"
        return (
            f"{name} is on, but the training method does not have the rule {rule} yet: no "
            f"{what} sessions."
        )
    if len(parts) == 5 and parts[0] == "limits" and parts[2:] == ["long", "grow", "step"]:
        sport = SPORT.get(parts[1], parts[1])
        return (
            f"The knowledge base gives no step per week for the long {sport}"
            f" session ({rule}): it follows your hours and the build of the last weeks, with no "
            "limit on the step from week to week."
        )
    if parts[0] == "limits" and len(parts) >= 3:
        if parts[-1] in ("key1", "key2", "key3"):
            return (
                f"The knowledge base has no limit for {rule} (or for the key sessions "
                f"together, {rule.rsplit('.', 1)[0]}.key): that key session keeps its own "
                "length, at most as long as the longest session of that sport in that week."
            )
        return (
            f"The knowledge base has no limit for {rule}: that session takes over the hours "
            "that other sessions of that sport have above their maximum."
        )
    if parts[-1] in RACE_RULE and parts[0] in ("races", "race_length", "race_sim"):
        return RACE_RULE[parts[-1]].format(p=parts[1] if len(parts) == 3 else "")
    return None


def _recent_floor(flag: dict[str, Any]) -> str | None:
    sports = flag.get("sports")
    if not sports:
        return None
    names = ", ".join(SPORT.get(str(x), str(x)) for x in sports)
    return (
        f"The first weeks keep {names} below your recent average: your hours do not allow more "
        "without bringing another sport below its own average."
    )


def _method(flag: dict[str, Any]) -> str | None:
    missing = flag.get("missing")
    if not missing or "name" not in flag:
        return None
    return (
        f"The method {flag['name']} lacks in the knowledge base: "
        f"{', '.join(sorted(missing)[:6])}; those sessions are not in the plan."
    )


def _block(flag: dict[str, Any]) -> str | None:
    race = flag.get("race") or {}
    if not race.get("title") or not race.get("priority"):
        return None
    name = f"{race['title']} ({race['priority']})"
    reason = flag.get("reason")
    if reason == "sport":
        return (
            f"{name} is a {race.get('sport')}: the plan makes no block of its own for it; the "
            "race gets its easy days."
        )
    if reason == "distance":
        return (
            f"{race['title']} has no distance: add one and the race gets its block. For now "
            "only the easy days around the race."
        )
    if reason == "accepted":
        return (
            f"{name}: the block does not fully fit your hours or weeks; you accept that risk, "
            "the plan builds the whole block."
        )
    reasons = flag.get("reasons") or []
    if not reasons or any(r not in BLOCK_WHAT for r in reasons):
        return None
    return (
        f"{name}: {' and '.join(BLOCK_WHAT[r] for r in reasons)} are too tight for the whole "
        "block. The plan builds what fits; choose what you want: the goal 'finish', the race "
        "to C, more hours or accepting the risk."
    )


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
        elif kind == "kb_rule_missing":
            built = _rule_missing(flag)
        elif kind == "recent_floor":
            built = _recent_floor(flag)
        elif kind == "method":
            built = _method(flag)
        elif kind == "block":
            built = _block(flag)
        else:
            built = None
    except (KeyError, TypeError, ValueError):
        built = None
    return built or stored
