"""One safety floor for the dashboard, daily coaching and plan checks.

The dashboard and the daily coach used to keep separate thresholds. The dashboard
ignored the morning check-in, so a sore day could still say "go ahead". Both now
call ``evaluate``. A missing check-in score is not zero.

Levels, from mild to strict: ok, ease, flag, refuse. ``ease`` means take it easier.
``flag`` means no hard training. ``refuse`` means rest or very easy. Callers that
still speak in green / amber / red map ok → green, ease and flag → amber, refuse → red.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from vibesynergy.query import injury_assessment

THRESHOLDS = {
    "short_sleep_s": 6 * 3600,  # flag; under very_short_sleep_s is the same flag, stronger reason
    "very_short_sleep_s": 5 * 3600,
    "hrv_z": -1.0,  # flag
    "hrv_z_strong": -1.5,  # still flag; the old daily-coach line
    "hrv_low_streak": 3,
    "rhr_up_bpm": 5,
    "readiness_low": 25,
    "readiness_z": -1.0,  # ease when the score itself is not already low
    "soreness": 4,
    "pain_flag": 3,
    "pain_refuse": 7,
    "tsb_deep": -30,
    "acwr_high": 1.5,
    "ramp_pct": 50,
}

# Shared with the dashboard's session wording and with plan checks.
HARD_WORDS = (
    "vo2",
    "drempel",
    "threshold",
    "sprint",
    "interval",
    "tempo",
    "race",
    "wedstrijd",
    "long hard",
    "lange zware",
    "heuvel",
    "fartlek",
    "progression",
)
EASY_WORDS = ("basis", "base", "herstel", "recovery", "easy", "rustig", "mobiliteit", "mobility")
REFUSE_TAGS = {"fever", "chest_pain", "dizzy", "dizziness"}
LEVELS = ("ok", "ease", "flag", "refuse")
_RANK = {level: index for index, level in enumerate(LEVELS)}
_HILL = re.compile(r"\bhills?\b")


def stricter(current: str, new: str) -> str:
    if _RANK[new] > _RANK[current]:
        return new
    return current


def signals_from_coach_inputs(inputs: dict) -> dict[str, Any]:
    """Map a daily-coach capture onto the floor. Missing scores stay missing."""
    recovery = inputs.get("recovery") or {}
    hrv = inputs.get("hrv_baseline") or {}
    week = inputs.get("week") or {}
    load = inputs.get("load") or {}
    rhr = inputs.get("rhr_baseline")
    rhr_up = None
    if (
        isinstance(rhr, dict)
        and rhr.get("value") is not None
        and rhr.get("baseline_mean") is not None
    ):
        rhr_up = rhr["value"] - rhr["baseline_mean"]
    ready = inputs.get("readiness_baseline")
    tags = list(inputs.get("tags") or [])
    return {
        "checkin": inputs.get("checkin"),
        "injuries": inputs.get("injuries") or [],
        "tags": tags,
        "sick": bool(inputs.get("sick")) or "sick" in tags,
        "sleep_s": recovery.get("sleep.duration"),
        "readiness": recovery.get("recovery.readiness"),
        "readiness_z": ready.get("z") if isinstance(ready, dict) else None,
        "hrv_z": hrv.get("z") if isinstance(hrv, dict) else None,
        "hrv_low_days": inputs.get("hrv_low_days") or 0,
        "rhr_up_bpm": rhr_up,
        "sleep_check": inputs.get("sleep_check"),
        "tsb": load.get("tsb"),
        "acwr": load.get("acwr"),
        "form": load.get("form"),
        "ramp_pct": week.get("volume_ramp_pct"),
        "recent_s": week.get("last_7d_moving_s"),
        "planned_s": week.get("planned_7d_moving_s"),
    }


def signals_from_dashboard(
    recovery: dict,
    load: dict,
    injuries: list,
    sick: bool,
    *,
    checkin: dict | None = None,
    tags: list[str] | None = None,
    measurement: dict | None = None,
    sleep_check: dict | None = None,
) -> dict[str, Any]:
    """Map the dashboard's already loaded blocks onto the floor. ``measurement`` is
    ``query.measurement.night``: which readiness reading the day's value is (#88).
    ``sleep_check`` is ``query.sleep_quality.night``: the night's mark (#100)."""
    hrv = recovery.get("hrv.night_avg") or {}
    rhr = recovery.get("hr.resting") or {}
    sleep = recovery.get("sleep.duration") or {}
    readiness = recovery.get("recovery.readiness") or {}
    ready_value, ready_z = readiness.get("value"), readiness.get("z")
    reading = (measurement or {}).get("readiness") or {}
    morning = reading.get("morning")
    if reading.get("context") in ("after_exercise", "later") and morning is not None:
        # The day's value is a later recomputation; the floor judges the morning.
        mean, std = readiness.get("baseline_mean"), readiness.get("baseline_std")
        ready_value = morning
        ready_z = (morning - mean) / std if mean is not None and std else None
    rhr_up = None
    if rhr.get("value") is not None and rhr.get("baseline_mean") is not None:
        rhr_up = rhr["value"] - rhr["baseline_mean"]
    tag_list = list(tags or [])
    return {
        "checkin": checkin,
        "injuries": injuries or [],
        "tags": tag_list,
        "sick": bool(sick) or "sick" in tag_list,
        "sleep_s": sleep.get("value"),
        "readiness": ready_value,
        "readiness_z": ready_z,
        # The day's stored value, for the note when it and the morning reading disagree.
        "readiness_daily": readiness.get("value"),
        "readiness_daily_z": readiness.get("z"),
        "measurement": measurement,
        "sleep_check": sleep_check,
        "hrv_z": hrv.get("z"),
        "hrv_low_days": recovery.get("hrv_low_days") or 0,
        "rhr_up_bpm": rhr_up,
        "tsb": (load or {}).get("tsb"),
        "acwr": (load or {}).get("acwr"),
        "form": (load or {}).get("form"),
        "ramp_pct": (load or {}).get("ramp_pct"),
    }


def _readiness_level(value: float | None, z: float | None) -> str | None:
    """flag at or under the low score, ease when only well under the athlete's usual."""
    if value is not None and value <= THRESHOLDS["readiness_low"]:
        return "flag"
    if z is not None and z < THRESHOLDS["readiness_z"]:
        return "ease"
    return None


def evaluate(signals: dict, day: date | None = None) -> dict[str, Any]:
    """Strictest level for one day. ``reasons`` are English sentence keys for the portal."""
    del day  # the caller owns the calendar day; the signals are already for that day
    rules: list[str] = []
    reasons: list[dict[str, Any]] = []
    level = "ok"

    def hit(rule: str, new: str, key: str, **extra: Any) -> None:
        nonlocal level
        if rule not in rules:
            rules.append(rule)
            item: dict[str, Any] = {"key": key, "rule": rule}
            item.update(extra)
            reasons.append(item)
        level = stricter(level, new)

    tags = set(signals.get("tags") or [])
    if signals.get("sick") or "sick" in tags:
        hit("sick", "refuse", "you logged being sick")
    if tags & REFUSE_TAGS:
        hit("red_flag_note", "refuse", "What you reported needs rest today.")

    # Per complaint and per sport (#328). The hard, whole-day rules are as before: illness, a
    # red-flag note, pain that changes how you move, pain getting worse, and high pain that
    # is continuous, at rest, during exercise or of an unknown pattern. Only high pain that
    # is explicitly short, intermittent and movement-specific is narrowed: the sports that
    # load the region rest (a hard rule of its own), the rest of the day has no hard work.
    sports: dict[str, dict[str, Any]] = {}
    restrictions: list[dict[str, Any]] = []
    for item in signals.get("injuries") or []:
        flags = item.get("flags") or []
        flag_names = {f.get("rule") for f in flags}
        moves = item.get("status") != "resolved" and bool(
            (item.get("latest") or {}).get("affects_movement")
        )
        if (
            moves
            or "affects_movement" in flag_names
            or any(f.get("level") == "stop" for f in flags)
        ):
            hit("affects_movement", "refuse", "an injury changes how you move")
        found = injury_assessment.assess(
            item, high=THRESHOLDS["pain_refuse"], flag=THRESHOLDS["pain_flag"]
        )
        if found is None:
            continue
        if found["outcome"] == "whole_day" and found.get("assessed_rest"):
            hit(
                "assessed_rest",
                "refuse",
                "A physiotherapist or doctor advised rest for a complaint, so rest today.",
            )
            restrictions.append(found)
        elif found["outcome"] == "whole_day":
            if found.get("missing_rule"):
                hit(
                    "pain_7",
                    "refuse",
                    "High pain only during some movements, but the knowledge base has no "
                    "rule yet for which sports load the {part}, so rest today.",
                    part=item.get("body_part"),
                    missing_rule=found["missing_rule"],
                )
            elif injury_assessment.from_span(found):
                hit(
                    "pain_7",
                    "refuse",
                    "Pain up to {n}/10 over a period, and how it behaves today is not "
                    "known, so rest today. Log today's pain to narrow it.",
                    values={"n": found["pain"]},
                )
            elif found.get("why"):
                hit(
                    "pain_7",
                    "refuse",
                    "Pain {n}/10 {why}, so rest today.",
                    values={"n": found["pain"]},
                    why=found["why"],
                )
            else:
                hit("pain_7", "refuse", "Pain is high, so rest today.")
            restrictions.append(found)
        elif found["outcome"] == "scoped":
            hit(
                "pain_scoped",
                "flag",
                "Pain {n}/10, short and only with some movements: no {sports} today, "
                "the rest easy. Have it assessed by a physiotherapist or doctor.",
                values={"n": found["pain"]},
                sports=found["sports"],
            )
            restrictions.append(found)
            for sport in found["sports"]:
                entry = sports.setdefault(sport, {"level": "refuse", "rules": [], "spare": []})
                if "pain_scoped" not in entry["rules"]:
                    entry["rules"].append("pain_scoped")
                # A session of this sport that spares this complaint's region stays possible
                # (#328); with several complaints it must spare every one of them. One
                # without a sparing rule in the knowledge base cannot be spared.
                kept = (found.get("spare") or {}).get(sport)
                entry["spare"].append({**kept, "part": found.get("body_part")} if kept else None)
        if found["outcome"] == "warning":
            hit(
                "injury_warning",
                "flag",
                "An open complaint means keeping hard work easy.",
            )
        if found.get("worse") or "worse" in (found.get("why") or []) or ("worsening" in flag_names):
            hit(
                "pain_worsening",
                "flag",
                "A complaint is getting worse: no hard work, and have it checked.",
            )

    # The night's sleep check (#100), with the athlete's choice on top: a metric from a
    # night that is badly recorded or incomplete does not count for the rules below. Without
    # a check, the athlete's own "incomplete" mark (#53) still counts.
    checkin_now = signals.get("checkin")
    mark = signals.get("sleep_check")
    if not isinstance(mark, dict):
        mark = sleep_mark_from_checkin(checkin_now)
    dropped = set((mark or {}).get("not_counted") or [])
    hrv_z = None if "hrv" in dropped else signals.get("hrv_z")
    low_days = signals.get("hrv_low_days") or 0
    rhr_up = None if "resting_hr" in dropped else signals.get("rhr_up_bpm")
    rhr_high = rhr_up is not None and rhr_up >= THRESHOLDS["rhr_up_bpm"]
    if low_days >= THRESHOLDS["hrv_low_streak"] and rhr_high:
        hit(
            "hrv_rhr",
            "refuse",
            "HRV low {n} days and resting HR up",
            values={"n": low_days},
        )
    if (
        signals.get("form") == "overreaching risk"
        and hrv_z is not None
        and hrv_z < THRESHOLDS["hrv_z"]
    ):
        hit("deep_fatigue", "refuse", "deep fatigue with low HRV")

    incomplete = "readiness" in dropped
    sleep = None if "sleep" in dropped else signals.get("sleep_s")
    if sleep is not None and sleep < THRESHOLDS["short_sleep_s"]:
        hit("short_sleep", "flag", "only {time} of sleep", seconds=sleep)
    # Measurement gaps (#88): a readiness computed before the night was complete does not
    # count; a later recomputation was already replaced by the morning reading.
    gap = signals.get("measurement") or {}
    reading = gap.get("readiness") or {}
    partial = bool(reading.get("partial_night"))
    notes: list[dict[str, Any]] = []
    if dropped and mark:
        notes.append(_mark_note(mark, dropped))
    elif mark and mark.get("state") == "suspect":
        notes.append(
            {
                "rule": "sleep_check_suspect",
                "key": "Last night's sleep measurement may be off; it still counts.",
            }
        )
    if gap.get("sleep") and not (mark and "sleep" in dropped):
        notes.append(
            {
                "rule": "sleep_updated",
                "key": "The night was updated after its first reading: {first} became {now}.",
                "times": {"first": gap["sleep"]["first_s"], "now": gap["sleep"]["now_s"]},
            }
        )
    if partial:
        notes.append(
            {
                "rule": "readiness_partial_night",
                "key": "Readiness was computed on a partial night, so it does not count.",
            }
        )
    elif (
        reading.get("morning") is not None
        and reading.get("context") != "morning"
        and not incomplete
        # Said only when it matters: the two readings fall on different sides of the rule.
        and _readiness_level(signals.get("readiness"), signals.get("readiness_z"))
        != _readiness_level(signals.get("readiness_daily"), signals.get("readiness_daily_z"))
    ):
        after = reading.get("context") == "after_exercise"
        notes.append(
            {
                "rule": "readiness_not_morning",
                "key": "Readiness is {n} now, after training; this morning it was {m}, "
                "and the morning counts."
                if after
                else "Readiness is {n} now; this morning it was {m}, and the morning counts.",
                "values": {"n": round(reading["value"]), "m": round(reading["morning"])},
            }
        )
    ready = None if incomplete or partial else signals.get("readiness")
    ready_z = None if incomplete or partial else signals.get("readiness_z")
    ready_level = _readiness_level(ready, ready_z)
    if ready_level:
        hit("low_readiness", ready_level, "readiness below normal")
    if hrv_z is not None and hrv_z < THRESHOLDS["hrv_z"]:
        hit("low_hrv", "flag", "HRV below your usual range")
    checkin = signals.get("checkin") or {}
    if not isinstance(checkin, dict):
        checkin = {}
    soreness = checkin.get("soreness")
    if soreness is not None and soreness >= THRESHOLDS["soreness"]:
        hit("sore", "flag", "Your legs are very sore, so keep today easy.")
    ramp = signals.get("ramp_pct")
    planned, recent = signals.get("planned_s"), signals.get("recent_s")
    # Within the plan's own hours (+15%) a steep rise is the build the plan asks for.
    as_planned = bool(planned) and recent is not None and recent <= planned * 1.15
    if ramp is not None and ramp >= THRESHOLDS["ramp_pct"] and not as_planned:
        hit("load_spike", "flag", "training load rising fast")
    acwr = signals.get("acwr")
    if acwr is not None and acwr > THRESHOLDS["acwr_high"]:
        hit("acwr_high", "flag", "training load rising fast")
    tsb = signals.get("tsb")
    if tsb is not None and tsb < THRESHOLDS["tsb_deep"]:
        hit("tsb_deep", "ease", "fatigue well above fitness")
    if rhr_high and "hrv_rhr" not in rules:
        hit(
            "rhr_up",
            "ease",
            "resting HR {n} bpm up",
            values={"n": round(rhr_up)},
        )

    # Per sport (#328): the day's level, or stricter where a complaint restricts that sport.
    by_sport = {
        sport: {
            "level": stricter(level, entry["level"]),
            "rules": sorted(entry["rules"]),
            **({"spare": entry["spare"]} if all(entry["spare"]) else {}),
        }
        for sport, entry in sorted(sports.items())
    }
    return {
        "level": level,
        "rules": sorted(rules),
        "reasons": reasons,
        "notes": notes,
        "sports": by_sport,
        "restrictions": restrictions,
    }


def sport_level(floor: dict[str, Any], sport: str | None) -> str:
    """The level for a session of ``sport`` (any sport name; ``plan.family`` decides its
    family). A session whose family is unknown gets the strictest sport level of the day:
    it might load the region."""
    from vibesynergy.query.plan import family

    level = floor.get("level") or "ok"
    by_sport = floor.get("sports") or {}
    fam = family(sport)
    if fam is None:
        for entry in by_sport.values():
            level = stricter(level, entry["level"])
        return level
    entry = by_sport.get(fam)
    return stricter(level, entry["level"]) if entry else level


def session_level(
    floor: dict[str, Any],
    sport: str | None,
    text: str | None,
    structured: list[str] | None = None,
) -> str:
    """The level for one session (#328): ``sport_level``, but a session of a resting sport
    whose title or description names a session that spares the region (from the knowledge
    base, ``[regions.<part>.spare.<sport>]``: leg-only swimming for a shoulder) gets the
    day's level instead, when it spares every complaint that rests that sport.
    ``structured``: the session's own ``spares`` list (body parts), preferred over its title
    (``injury_method.session_spares``)."""
    from vibesynergy.query import injury_method
    from vibesynergy.query.plan import family

    level = sport_level(floor, sport)
    if level != "refuse" or (floor.get("level") or "ok") == "refuse":
        return level
    entry = (floor.get("sports") or {}).get(family(sport) or "") or {}
    spare = entry.get("spare")
    if not spare or set(entry.get("rules") or []) != {"pain_scoped"}:
        return level
    if all(injury_method.spares(item, text, structured) for item in spare):
        return floor.get("level") or "ok"
    return level


def sleep_mark_from_checkin(checkin: Any) -> dict[str, Any] | None:
    """The night's mark when only the athlete's choice is known (no sleep check)."""
    from vibesynergy.query import sleep_quality

    override = sleep_quality.override_of(checkin if isinstance(checkin, dict) else None)
    return sleep_quality.decide(None, override)


def _mark_note(mark: dict[str, Any], dropped: set[str]) -> dict[str, Any]:
    from vibesynergy.query import sleep_quality

    names = [sleep_quality.METRIC_NAMES[m] for m in sleep_quality.METRICS if m in dropped]
    by_athlete = mark.get("override") == "incomplete"
    return {
        "rule": "sleep_check",
        "key": "You marked last night's sleep as incomplete: its {metrics} don't count."
        if by_athlete
        else "Last night's sleep may be badly recorded: its {metrics} don't count.",
        "metrics": names,
    }


# Rules the AI advice may never soften (#88, #89): illness, red-flag notes and real pain.
# #328: ``pain_scoped`` (high, short, movement-specific pain: the sports that load the region
# rest, the day no hard work) and ``pain_worsening`` (a complaint getting worse) are hard too.
# #328 part two: ``assessed_rest`` (a professional advised rest) is hard as well.
HARD_RULES = frozenset(
    {
        "sick",
        "red_flag_note",
        "pain_7",
        "affects_movement",
        "pain_scoped",
        "pain_worsening",
        "assessed_rest",
    }
)
COLOURS = {"ok": "green", "ease": "amber", "flag": "amber", "refuse": "red"}


def rank(level: str) -> int:
    return _RANK[level]


def title_band(title: str | None) -> str:
    """hard / easy / normal from a session title. Used by the dashboard's plan sentence."""
    text = (title or "").lower()
    if _hard_text(text):
        return "hard"
    if any(word in text for word in EASY_WORDS):
        return "easy"
    return "normal"


def _hard_text(text: str) -> bool:
    if any(word in text for word in HARD_WORDS):
        return True
    return _HILL.search(text) is not None
