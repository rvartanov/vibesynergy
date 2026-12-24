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

from vibesynergy.core import localisation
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
    "steady": "steady session",
    "recovery": "recovery session",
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
    "hours": "too few hours, even up to your maximum",
    "counted": "the fixed moment counts for those hours",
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
    "optional": "A short easy session is optional: otherwise there are too many days in a row "
    "with endurance training, and the knowledge base names a maximum.",
    "streak": "Too many days in a row with endurance training, and there is no short easy "
    "session to make optional: the run stays.",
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


def _number(value: float, digits: int | None = None) -> str:
    """A number with the athlete's decimal separator (the Localisation region); without a
    chosen region the one of the English text. Without ``digits`` at most two, no zeros
    at the end."""
    loc = localisation.configured() or localisation.region_defaults("uk")
    if digits is None:
        digits = len(f"{value:.2f}".rstrip("0").partition(".")[2])
    return localisation.number(value, digits, loc)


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
            f"Your chosen minimum of {_number(flag['chosen'])} h is above what you trained in "
            f"recent weeks: the plan starts at {_number(flag['used'])} h and builds from there."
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
    parts = [f"{SPORT.get(s, s)} up to {_number(h, 1)} h" for s, h in sorted(sports.items())]
    return (
        f"Your hours target is higher than the sessions can hold in {len(weeks)} weeks "
        "(their limits are in the knowledge base): the hours of those weeks are lowered to "
        "what the sessions hold, " + " and ".join(parts) + f" under the target "
        f"({_weeks(weeks)}). You do not need to do anything; if you want those hours, add a "
        "day for that sport."
    )


def _minima(flag: dict[str, Any]) -> str | None:
    weeks, added = flag.get("weeks"), flag.get("added")
    if not weeks or not isinstance(added, (int, float)):
        return None
    return (
        f"Your method needs more time than your hours target in "
        f"{_count(len(weeks), 'week', 'weeks')}: its sessions are longer together, even each at "
        "the knowledge base's minimum. Those weeks get the hours their sessions need, up to "
        f"{_number(added, 1)} h more ({_weeks(weeks)}). Rather keep to your hours? Choose fewer "
        "sessions or another method."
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


# --- preferences, long sessions, blocks, hours and the starting point (#273, third slice) ----

DAY_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WISH = {"swim_days": "swimming", "long_run_days": "long run", "long_ride_days": "long ride"}
PREF_WHY = {
    "rest": "a rest day",
    "blocked": "a race or a day you cannot train",
    "fixed": "a fixed moment",
    "sport": "another session of that sport on that day",
    "hard_days": "the hard-day rule",
    "other": "the week pattern",
}
CONFLICT_SPORT = {"run": "running", "ride": "cycling", "swim": "swimming"}
CONFLICT = {
    "long_rest": "a day before the long session is a rest day ({days}); the rest day comes first",
    "swim_rest": "a swim day is a rest day ({days}); the rest day comes first",
}
BLOCK_SPORT = {"run": "running block", "ride": "cycling block", "swim": "swimming block"}


def _days(days: list[int], joiner: str) -> str:
    return joiner.join(DAY_SHORT[d] for d in sorted(days))


def _wish(key: str, days: list[int]) -> str:
    return f"{WISH.get(key, key)} on {_days(days, ' or ')}"


def _preferences(flag: dict[str, Any]) -> str | None:
    met, total, wishes = flag["met"], flag["total"], flag["wishes"]
    order = ["swim_days", "long_run_days", "long_ride_days"]
    keys = sorted(total, key=lambda k: order.index(k) if k in order else len(order))
    parts = []
    for key in keys:
        n, ok = total[key], met.get(key, 0)
        when = f"all {n} weeks" if ok == n else f"{ok} of {n} weeks"
        parts.append(f"{_wish(key, wishes[key])}: {when}")
    return "Your preferences in the plan: " + "; ".join(parts) + "."


def _preference(flag: dict[str, Any]) -> str | None:
    key, why, weeks = flag["preference"], flag["why"], flag["weeks"]
    if "days" not in flag or not weeks:
        return None
    where = f"; those weeks on {_days(flag['to'], ', ')}" if flag.get("to") else ""
    return (
        f"Preference not met: {_wish(key, flag['days'])} ({PREF_WHY.get(why, why)}){where}. "
        f"Weeks of {_weeks(weeks)}."
    )


def _conflict(flag: dict[str, Any]) -> str | None:
    found = flag.get("conflicts")
    if not found:
        return None
    parts = [
        f"{CONFLICT_SPORT.get(c['sport'], c['sport'])}: "
        + CONFLICT[c["kind"]].format(days=_days(c["days"], ", "))
        for c in found
    ]
    return "Your day choices contradict each other: " + "; ".join(parts) + "."


def _long_start(flag: dict[str, Any]) -> str | None:
    if "hours" not in flag:
        return None
    name = SPORT.get(flag["sport"], flag["sport"])
    reasons = []
    if flag.get("limit") is not None:
        reasons.append(f"the method keeps it to at most {flag['limit']:.0f} minutes in this phase")
    if flag["hours"]:
        reasons.append(f"your hours for {name} do not allow more that week")
    return (
        f"Your long {name} session was about {flag['now']:.0f} minutes in recent weeks. The "
        f"plan starts at {flag['planned']} minutes: {' and '.join(reasons)}."
    )


def _grow(flag: dict[str, Any]) -> str | None:
    if "target" not in flag:
        return None
    name = SPORT.get(flag["sport"], flag["sport"])
    weeks = flag["weeks"]
    why = (
        "it does not grow faster per week than the step in the knowledge base"
        if flag["why"] == "step"
        else f"your hours for {name} do not allow more"
    )
    return (
        f"The long {name} session stays below the knowledge base's build in "
        f"{_count(len(weeks), 'week', 'weeks')} (for example {flag['minutes']} where "
        f"{flag['target']:.0f} minutes is set): {why}. Weeks of {_weeks(weeks)}."
    )


def _race_sim_test(flag: dict[str, Any]) -> str | None:
    if "days" not in flag or "after" not in flag:
        return None
    return (
        f"A test within {flag['after']} days after a race simulation is left out "
        f"(knowledge base): {_weeks(flag['days'])}."
    )


def _race_sim(flag: dict[str, Any]) -> str | None:
    if "share" not in flag:
        return None
    return (
        f"After a race simulation the long session soon after is {flag['share']:.0%} of its "
        f"length (knowledge base): {_weeks(flag['days'])}."
    )


def _block_plan(flag: dict[str, Any]) -> str | None:
    race, b = flag.get("race") or {}, flag.get("block")
    if not b or not race.get("title"):
        return None
    name = f"{race['title']} ({race['priority']})"
    bits = [f"{name}: {BLOCK_SPORT[b['sport']]} from week {b['from_week']}"]
    if b["sessions_sharpen"]:
        bits.append(f"{b['sessions_before']}→{b['sessions_sharpen']} sessions")
        minutes = round(b["long_to_minutes"] or 0)
        bits.append(f"long session up to {minutes // 60}h{minutes % 60:02d}")
    else:
        bits.append(f"{b['sessions_before']} sessions per week")
    if b["taper_weeks"]:
        bits.append(f"{_count(int(b['taper_weeks']), 'week', 'weeks')} taper")
    if b["borrowed_hours"]:
        bits.append(f"borrows up to {_number(b['borrowed_hours'])} h per week")
    return ", ".join(bits)


def _beyond_window(flag: dict[str, Any]) -> str | None:
    from vibesynergy.core.user_datetime import format_user_date

    if "until" not in flag or "first" not in flag:
        return None
    until = format_user_date(date.fromisoformat(flag["until"]))
    first = format_user_date(date.fromisoformat(flag["first"]))
    return (
        f"After {until} your plan stays as it is. The build would still lay out "
        f"{_count(flag['sessions'], 'session', 'sessions')} and "
        f"{_count(flag['weeks'], 'week', 'weeks')} differently there (first: {first}), for "
        "example through the build-up of the long sessions, the spacing of tests or your hours "
        "maximum. That was not applied. If you want it, say so: the plan is then rebuilt from "
        "that day (vibesynergy_plan_replan_apply with from_date)."
    )


def _hours_cap(flag: dict[str, Any]) -> str | None:
    from vibesynergy.query import plan_week_hours

    if "covers" not in flag:
        return None
    high = flag.get("max")
    what = (
        "endurance only" if flag["covers"] == plan_week_hours.COVERS_ENDURANCE else "all training"
    )
    if flag.get("why") == "minima":
        if high is None:
            return None
        over = flag["over"]
        return (
            f"Your maximum of {_number(high)} hours per week ({what}) does not fit in "
            f"{_count(len(over), 'week', 'weeks')}: the sessions together are at least as long "
            f"as the knowledge base asks per session (week of {_weeks(over)}). Those weeks are "
            "above it; raise your maximum or choose fewer sessions if you do not want that."
        )
    if flag.get("why") != "agreed":
        return None
    shown, over = flag["weeks"], flag["over"]
    limit = (
        f"Your maximum of {_number(high)} hours per week ({what})"
        if high is not None
        else "Your hours"
    )
    return (
        f"{limit} was not applied in the weeks you approved or changed yourself "
        f"({len(shown)}: week of {_weeks(shown)}); {len(over)} of them are above your maximum. "
        "Those weeks stay as they are. If you want them to follow your setting, say so: your "
        "coach can build them again (vibesynergy_plan_replan_apply with release_agreed; your "
        "own edits to single sessions stay). Otherwise they stay as they are."
    )


def _hours(hours: float) -> str:
    return _number(round(hours, 1))


def _start_week(item: dict[str, Any]) -> str:
    if item.get("week"):
        return f"week {item['week']}"
    return f"the week of {format_user_date(date.fromisoformat(item['monday']))}"


def _recent(flag: dict[str, Any]) -> str | None:
    if flag.get("reason") == "no_history":
        return "No recent training found to build on: the plan starts at your chosen hours."
    info = flag.get("info")
    if not info or not info.get("first"):
        return None
    split = " · ".join(f"{SPORT.get(s, s)} {_hours(h)}" for s, h in info["sports"].items() if h > 0)
    out = f"Last {info['weeks']} weeks averaged {_hours(info['average'])} h"
    out += f" ({split})" if split else ""
    first = info["first"]
    out += f"; starts {_start_week(first)} at {_hours(first['hours'])} h"
    recovery = info.get("next_recovery")
    if recovery and recovery["monday"] == first["monday"]:
        out += " (a recovery week)"
    elif recovery and recovery.get("week"):
        out += f", recovery week {recovery['week']} follows your rhythm"
    elif recovery:
        out += f", the recovery week in {_start_week(recovery)} follows your rhythm"
    extra = []
    if info.get("race_recovery_weeks"):
        weeks = _count(int(info["race_recovery_weeks"]), "recovery week", "recovery weeks")
        extra.append(f"first {weeks} after your race")
    if info.get("injuries"):
        extra.append("with an open injury the first weeks do not build up faster")
    if info.get("held"):
        extra.append("you are tired, so the first week does not build")
    if info.get("missed"):
        counted = "counts" if info.get("missed_counted") else "does not count"
        extra.append(
            f"{_count(int(info['missed']), 'missed week', 'missed weeks')} {counted} in the average"
        )
    longest = " · ".join(
        f"{SPORT.get(s, s)} {m} min" for s, m in (info.get("longest") or {}).items()
    )
    if longest:
        extra.append(f"your longest session now: {longest}")
    if extra:
        out += "; " + "; ".join(extra)
    return f"Starting point: {out}."


def _equipment(flag: dict[str, Any]) -> str | None:
    if "swims" not in flag:
        return None
    return f"{_count(flag['swims'], 'swim', 'swims')} left out: you have no pool then."


_EXTRA = {
    "equipment": _equipment,
    "preferences": _preferences,
    "preference": _preference,
    "preference_conflict": _conflict,
    "long_start": _long_start,
    "grow": _grow,
    "race_sim": _race_sim,
    "race_sim_test": _race_sim_test,
    "block_plan": _block_plan,
    "hours_cap": _hours_cap,
    "beyond_window": _beyond_window,
    "recent": _recent,
}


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
        elif kind == "minima":
            built = _minima(flag)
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
        elif kind in _EXTRA:
            built = _EXTRA[kind](flag)
        else:
            built = None
    except (KeyError, TypeError, ValueError):
        built = None
    return built or stored
