"""The plan builder's warnings in the athlete's language (#273).

A flag of the builder holds the values its sentence is made from. ``build`` writes that
sentence in English or Dutch from the shared catalogue (``vibesynergy.i18n``: the English
text here is the key, the Dutch stands in ``portal/static/i18n/nl/``). The builder stores the
Dutch one with the flag (``with_text``), because Dutch is the plan's source language; ``text``
returns that stored text for an athlete who reads Dutch, so an old revision keeps the words it
was made with, and builds the English one. A flag this module cannot build (an older revision
without the values, a kind it does not know) keeps its stored text.

The language comes from ``kb_language.pick_language``: the one the athlete chose in the
portal, else Dutch.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import date
from typing import Any

from vibesynergy import i18n
from vibesynergy.core import localisation
from vibesynergy.core.user_datetime import format_user_date

log = logging.getLogger(__name__)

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
# The catalogue has the sports as labels; in a sentence they are in lower case (``sport_word``).
SPORT = {"run": "Running", "ride": "Cycling", "swim": "Swimming", "strength": "Strength"}
# The builder's distances and types, with the words of the form (``plan_builder.js``).
DISTANCE = {
    "15k": "15 km",
    "10mi": "10 miles",
    "half": "Half marathon",
    "marathon": "Marathon",
    "ultra": "Ultra",
    "super_sprint": "Super sprint",
    "sprint": "Sprint",
    "olympic": "Olympic",
    "middle": "Middle distance (70.3)",
    "full": "Full distance",
    "time_trial": "Time trial",
    "road_race": "Road race",
    "gran_fondo": "Gran fondo",
}
GOAL_TYPE = {"road": "Road", "trail": "Trail", "cross": "Cross", "offroad": "Off-road"}
WHY = {
    "fixed": "a fixed moment or a light day",
    "fixed_single": "a fixed moment, and your method does not plan two sessions on one day",
    "hard_days": "the hard-day rule",
    "race": "the easy days around a race",
    "recovery": "the recovery after a race",
    "rhythm": "the recovery weeks come at other times after a race",
    "test_race": "the days around a race, where no test belongs",
    "test_sim": "the days around a race simulation, where no test belongs",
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
    "fixed_long": "The {what} is dropped: the fixed moment of that week is at least as long and "
    "is the long session.",
    "fixed_key": "The {what} is dropped: the hard fixed moment of that week takes its place.",
    "away_stays": "The {what} is still on a day you are away: the week that is running stays as "
    "it is. Move it or skip it.",
    "race_crowded": "A B race's week holds more than its hours or a normal day; the knowledge "
    "base does not say which sessions go first, so they stay. Skip one if it is too much.",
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
# The race rules the builder reads and what it does without them (``RACE_RULE_TEXT``).
RACE_RULE = {
    "long_share": "The knowledge base does not say "
    "how much of the long session stays in the week of a {p} race: "
    "those long sessions stay as they are.",
    "recovery_days": "The knowledge base does not say "
    "how many days after a {p} race bring no test or hard session: "
    "only the easy days after the race apply.",
    "minutes_per_km": "The knowledge base has no pace per sport to estimate the length of a "
    "race without a goal time: such a race does not count as a long session and gets the "
    "shortest recovery.",
    "recovery_week_over_minutes": "The knowledge base does not say "
    "from what length a {p} race is followed by a "
    "recovery week: the week after stays a normal week.",
    "recovery_week_long_share": "The knowledge base does not say "
    "how much of the long session stays in the recovery "
    "week after a {p} race: that long session stays as it is.",
    "sharpen_per_sport": "The knowledge base does not say "
    "how many sharp sessions per sport fit in the week of a {p} "
    "race: that week keeps them as they are.",
    "give_up": "The knowledge base does not say "
    "which sessions go first in the week of a {p} race: a full week keeps them all.",
    "heavy_strength_days": "The knowledge base does not say "
    "how many days before a {p} race there is no heavy "
    "strength: the strength training stays as it is.",
    "race_load_share": "The knowledge base does not say "
    "how much of a {p} race's own time counts in the hours of "
    "its week: those hours stay as they are.",
}
TEST_RULE = {
    "recent.test_fresh_weeks": "The knowledge base does not say "
    "how long a new threshold counts between two tests "
    "of a sport: the plan only keeps the method's spacing.",
    "tests.race_buffer_days": "The knowledge base does not say "
    "how many days around a race have no test: a test can "
    "be close to a race.",
    "tests.per_recovery_week": "The knowledge base does not say "
    "how many tests a recovery week may have: the method "
    "decides that alone.",
    "tests.retest_weeks": "The knowledge base does not say "
    "after how many weeks a sport with training at a share of "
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


def _number(value: float, tr: i18n.Translator, digits: int | None = None) -> str:
    """A number with the athlete's decimal separator (the Localisation region); without a
    chosen region the one of the language. Without ``digits`` at most two, no zeros at the
    end."""
    loc = localisation.configured() or localisation.region_defaults(
        "nl" if tr.lang == "nl" else "uk"
    )
    if digits is None:
        digits = len(f"{value:.2f}".rstrip("0").partition(".")[2])
    return localisation.number(value, digits, loc)


def sport_word(sport: Any, tr: i18n.Translator) -> str:
    """A sport's name inside a sentence: "running"."""
    name = SPORT.get(str(sport or ""))
    return tr(name).lower() if name else str(sport or "")


def _word(table: dict[str, str], key: Any, tr: i18n.Translator) -> str:
    """The table's word for ``key``, or the key itself when the table lacks it."""
    word = table.get(str(key or ""))
    return tr(word) if word else str(key or "")


def _weeks(days: list[str]) -> str:
    shown = ", ".join(format_user_date(date.fromisoformat(d)) for d in days[:6])
    return shown + (" …" if len(days) > 6 else "")


def _place(used: dict[str, Any], tr: i18n.Translator) -> str:
    from vibesynergy.query.plan_builder import placements

    places = f" {tr('or')} ".join(
        _word(PLACEMENT, p, tr) for p in placements(used.get("placement"))
    )
    days = used.get("days") or []
    if not days:
        return places
    on = tr("on {days}", days=", ".join(tr(DAYS[d]) for d in days))
    if int(used.get("per_week") or 0) <= len(days) or not places:
        return on
    return tr("{days}, otherwise {places}", days=on, places=places)


def _n_weeks(n: Any, tr: i18n.Translator) -> str:
    n = int(n or 0)
    return tr("{n} week", n=n) if n == 1 else tr("{n} weeks", n=n)


def _n_sessions(n: int, tr: i18n.Translator) -> str:
    return tr("{n} session", n=n) if n == 1 else tr("{n} sessions", n=n)


def _light(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    used = {k: flag.get(k) for k in LIGHT_KEYS}
    if used["per_week"] is None or used["minutes"] is None:
        return None
    defaulted = [k for k in flag.get("from_method") or [] if k in LIGHT_KEYS]
    which = (
        tr("This is the training method's default.")
        if len(defaulted) == len(LIGHT_KEYS)
        else tr(
            "From the training method: {parts}.", parts=", ".join(tr(KEY[k]) for k in defaulted)
        )
    )
    used["days"] = flag.get("days")
    return tr(
        "{name}: {per_week} per week, {minutes} minutes, {place}. {which}",
        name=tr(LIGHT[flag["kind"]]),
        per_week=used["per_week"],
        minutes=used["minutes"],
        place=_place(used, tr),
        which=which,
    )


def _per_week(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if "placement" not in flag and not flag.get("days"):
        return None
    return tr(
        "{name} {n} per week, as your method says ({place}), did not fit in {weeks}: fewer "
        "there, at least {used}.",
        name=tr(LIGHT[flag["setting"].partition(".")[0]]),
        n=flag.get("from_method"),
        place=_place({"per_week": flag.get("from_method"), **flag}, tr),
        weeks=_n_weeks(flag.get("weeks"), tr),
        used=flag.get("used"),
    )


def _setting(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    setting = flag.get("setting")
    if setting == "taper_weeks":
        chosen, used = _n_weeks(flag.get("chosen"), tr), _n_weeks(flag.get("used"), tr)
        if flag.get("race"):
            return tr(
                "Your chosen taper of {chosen} did not fit before {race}: {used} instead.",
                chosen=chosen,
                race=flag["race"],
                used=used,
            )
        return tr(
            "Your chosen taper of {chosen} did not fit: {used} instead.", chosen=chosen, used=used
        )
    if setting in ("mobility.per_week", "core.per_week"):
        return _per_week(flag, tr)
    if setting == "hours_min" and flag.get("kept"):
        return tr(
            "Your chosen minimum of {chosen} h is above the last load week that stays ({used} h): "
            "the plan builds from there.",
            chosen=_number(flag["chosen"], tr),
            used=_number(flag["used"], tr),
        )
    if setting == "hours_min":
        return tr(
            "Your chosen minimum of {chosen} h is above what you trained in recent weeks: the "
            "plan starts at {used} h and builds from there.",
            chosen=_number(flag["chosen"], tr),
            used=_number(flag["used"], tr),
        )
    if setting:
        return tr(
            "Your chosen setting {setting} ({chosen}) did not fit: {used} instead.",
            setting=setting,
            chosen=flag.get("chosen"),
            used=flag.get("used"),
        )
    return None


def _rule_missing(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    """A knowledge-base rule that is missing, and what the plan does without it. Only the
    rules with a sentence of their own; the others have no text to write."""
    rule = str(flag.get("rule") or "")
    parts = rule.split(".")
    if not rule:
        return None
    if rule in TEST_RULE:
        return tr(TEST_RULE[rule])
    if rule == "limits":
        return tr(
            "The knowledge base has no limits per session yet ([limits]): no maximum or "
            "minimum per training; the hours follow the week pattern."
        )
    if rule == "race_sim.long_share":
        return tr(
            "After a race simulation a long session follows later that week; the knowledge "
            "base does not say how much shorter it is: it stays as it is."
        )
    light = rule in LIGHT or parts[1:2] == ["rotation"]
    if light and parts[0] == "mobility":
        return tr(
            "Mobility is on, but the training method does not have the rule {rule} yet: no "
            "mobility sessions.",
            rule=rule,
        )
    if light and parts[0] == "core":
        return tr(
            "Core and stability is on, but the training method does not have the rule {rule} "
            "yet: no core sessions.",
            rule=rule,
        )
    if len(parts) == 5 and parts[0] == "limits" and parts[2:] == ["long", "grow", "step"]:
        return tr(
            "The knowledge base gives no step per week for the long {sport} session ({rule}): "
            "it follows your hours and the build of the last weeks, with no limit on the step "
            "from week to week.",
            sport=sport_word(parts[1], tr),
            rule=rule,
        )
    if parts[0] == "limits" and len(parts) >= 3:
        if parts[-1] in ("key1", "key2", "key3"):
            return tr(
                "The knowledge base has no limit for {rule} (or for the key sessions together, "
                "{key}): that key session keeps its own length, at most as long as the longest "
                "session of that sport in that week.",
                rule=rule,
                key=f"{rule.rsplit('.', 1)[0]}.key",
            )
        return tr(
            "The knowledge base has no limit for {rule}: that session takes over the hours "
            "that other sessions of that sport have above their maximum.",
            rule=rule,
        )
    if parts[-1] in RACE_RULE and parts[0] in ("races", "race_length", "race_sim"):
        return tr(RACE_RULE[parts[-1]], p=parts[1] if len(parts) == 3 else "")
    return None


def _recent_floor(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    sports = flag.get("sports")
    if not sports:
        return None
    return tr(
        "The first weeks keep {sports} below your recent average: your hours do not allow more "
        "without bringing another sport below its own average.",
        sports=", ".join(sport_word(x, tr) for x in sports),
    )


def _race_rhythm(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if not flag.get("weeks"):
        return None
    return tr(
        "The week after a long B or C race is a recovery week (knowledge base): {weeks}.",
        weeks=_weeks(flag["weeks"]),
    )


def _in_sentence(words: dict[str, str], key: Any, tr: i18n.Translator) -> str:
    """A label of the form inside a sentence: without its capital."""
    word = _word(words, key, tr)
    return word[:1].lower() + word[1:]


def _block_build(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """A plan without a race: a block that ends with a test (``plan_blocks``)."""
    from vibesynergy.query import plan_blocks

    if not flag.get("method_name"):  # a note of before the method was kept with it
        return tr(
            "{name}: a block that ends on {date}. Nothing follows by itself; near the end you get "
            "one proposal for what comes next.",
            name=plan_blocks.title(flag["block"], flag["sport"], tr),
            date=format_user_date(date.fromisoformat(flag["until"])),
        )
    return tr(
        "{name}, with method {method}: a block that ends on {date}. Nothing follows by itself; "
        "near the end you get one proposal for what comes next.",
        name=plan_blocks.title(flag["block"], flag["sport"], tr),
        method=flag["method_name"],
        date=format_user_date(date.fromisoformat(flag["until"])),
    )


def _goal_build(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    """What the plan follows from the goal (#802); a custom distance also names the standard
    distance its kilometres are closest to."""
    if "method_name" not in flag:
        return None  # a revision from before the values were stored
    if flag.get("block"):
        return _block_build(flag, tr)
    parts = [sport_word(flag.get("sport"), tr), _in_sentence(DISTANCE, flag.get("distance"), tr)]
    if flag.get("type"):
        parts.append(_in_sentence(GOAL_TYPE, flag["type"], tr))
    if flag.get("method_name"):
        parts.append(tr("method {name}", name=flag["method_name"]))
    line = tr("This plan follows your goal: {parts}.", parts=", ".join(parts))
    km = flag.get("custom_km") or {}
    if not km:
        return line
    legs = " + ".join(_number(km[leg], tr) for leg in ("swim", "ride", "run") if leg in km)
    return tr(
        "{line} It is built as {distance}, the standard distance closest to your {km} km.",
        line=line,
        distance=_in_sentence(DISTANCE, flag.get("distance"), tr),
        km=legs,
    )


# --- a plan from a plan template (``template_season``) ---

# The notes a plan from a template carries as flags of its revision: each is shown with its
# own sentence wherever a revision is read (``shown``; in the page: plan_flags.js, SAID).
TEMPLATE_NOTES = (
    "template_outlook",
    "template_unfit",
    "template_hours",
    "template_lighter_own",
    "template_threshold",
    "template_off",
    "template_aim",
)
# What a new plan does with an earlier one, whatever builds it (``plan_builder.merge``).
EARLIER_NOTES = ("after_plan", "goes_on", "coach_strength")


def _template_unfit(
    codes: list[str], tr: i18n.Translator, alone: bool = False, events: Any = ()
) -> str:
    """What a plan template cannot hold, in words; ``alone``: of a plan without a race.
    ``events``: what the athlete calls the events, when those are known."""
    words = {
        "too_far": tr("a race more than two years away"),
        "goal": tr("this distance"),
        "method": tr("this training method"),
        "sport_methods": tr("a method of its own per sport"),
        "road_type": tr("this type of course"),
        "race_between": tr("a race in these weeks")
        if alone
        else tr("another race before your main race"),
        "race_after": tr("another race after your main race"),
        "fixed_moments": tr("fixed training moments"),
        "events": ", ".join(events) or tr("an event in these weeks"),
        "race_blocks": tr("a training block for another race"),
        "mobility": tr("mobility sessions"),
        "core": tr("core sessions"),
        "equipment": tr("no pool to swim in"),
        "rhythm": tr("another rhythm of recovery weeks"),
        "taper_weeks": tr("another length of the taper"),
        "recent": tr("a plan that does not build on your recent training"),
        "calm_start": tr("a calm start"),
        "hours": tr("fewer hours a week than the smallest plan of this method asks"),
        "faults": tr("your training days, hours, limits and calendar together"),
        "not_enough": tr("a season this far from your goal"),
    }
    return ", ".join(str(words.get(c, c)) for c in codes)


def _alone(flag: dict[str, Any]) -> bool:
    """Whether a flag is about a plan without a race: by its goal, or as it says."""
    from vibesynergy.query import plan_blocks

    return bool(flag.get("alone")) or plan_blocks.is_key(str(flag.get("for") or ""))


def unfit(codes: list[str], language: str, *, alone: bool = False, events: Any = ()) -> str:
    """``_template_unfit`` in ``language``, for a page that makes the sentence around it."""
    return _template_unfit(codes, i18n.translator(language), alone, events)


def beside(what: str, flag: dict[str, Any], language: str) -> str:
    """Something in the way of the goal, with what the season lacks beside it and what does work
    with it in (``template_season._Maker.beside``)."""
    tr = i18n.translator(language)
    out = tr(
        "{what}. With that in it your season does not reach your goal: {lacks}",
        what=what,
        lacks=_template_lacks(flag["lacks"], tr),
    )
    if works := _works_beside(flag, tr):
        out += ". " + tr("What does work: {what}.", what=f" {tr('or')} ".join(works))
    return out


def unsound(flag: dict[str, Any], language: str) -> str:
    """Nothing that can be left out gives a season that builds up well: that, and what does
    work (``template_season._Maker.beside``)."""
    return _unsound(flag, i18n.translator(language))


def _unsound(flag: dict[str, Any], tr: i18n.Translator) -> str:
    if works := _works_beside(flag, tr):
        return (
            tr(
                "Your training days, hours and calendar together leave no season that builds up "
                "well to your goal."
            )
            + " "
            + tr("What does work: {what}.", what=f" {tr('or')} ".join(works))
        )
    return tr(
        "Your training days, hours and calendar together leave no season that builds up well to "
        "your goal, and we found no change that solves it."
    )


def _works_beside(flag: dict[str, Any], tr: i18n.Translator) -> list[str]:
    helps = flag.get("helps") or {}
    tight = helps.get("tight") or ()
    works = []
    if helps.get("days"):
        works.append(_more_time({"days": helps["days"], "tight": "days" in tight}, tr))
    if helps.get("from"):
        works.append(_later(helps["from"], "from" in tight, tr))
    return works


def _later(day: str, tight: bool, tr: i18n.Translator) -> str:
    what = tr("this distance from {date}", date=format_user_date(date.fromisoformat(day)))
    return _but_tight(what, tight, tr)


def _but_tight(what: str, tight: bool, tr: i18n.Translator) -> str:
    """What works, with that the plan is then only tight because of a holiday, if so."""
    return tr("{what} (tight because of your holiday)", what=what) if tight else what


def _template_lacks(reasons: list[dict[str, Any]], tr: i18n.Translator) -> str:
    """What a season lacks of its goal (``plan_templates.outlook``), in words."""
    return "; ".join(_each_lack(reasons, tr))


def _each_lack(reasons: list[dict[str, Any]], tr: i18n.Translator) -> list[str]:
    out = []
    for r in reasons:
        code = str(r["code"])
        if code in ("long", "run", "ride", "minutes", "average"):  # in whole minutes, never up
            r = {**r, **{k: int(float(r[k])) for k in ("reached", "wanted") if k in r}}
        values = {k: _number(float(r[k]), tr) for k in ("reached", "wanted") if k in r}
        if code in ("long", "run"):
            out.append(tr("longest run {reached} of {wanted} minutes", **values))
        elif code == "ride":
            out.append(tr("longest ride {reached} of {wanted} minutes", **values))
        elif code == "whole_swim":
            out.append(tr("longest swim without a rest {reached} of {wanted} metres", **values))
        elif code == "minutes":
            out.append(tr("fullest week {reached} of {wanted} minutes", **values))
        elif code == "average":
            out.append(tr("average week {reached} of {wanted} minutes", **values))
        elif code == "weeks":
            out.append(tr("{reached} of at least {wanted} weeks to the race", **values))
        elif code == "bricks":
            out.append(tr("{reached} of {wanted} long rides with a run after it", **values))
        elif code == "continuous":
            out.append(tr("{reached} of {wanted} long swims without a rest", **values))
        elif code == "missed":
            weeks = _n_weeks(r["weeks"], tr)
            if r.get("sport"):
                weeks = f"{weeks} {sport_word(r['sport'], tr)}"
            out.append(tr("{weeks} missed shortly before the race", weeks=weeks))
        elif code == "race_day":
            out.append(tr("a limit on the day of the race"))
        elif code == "race_pace":
            out.append(tr("{reached} of {wanted} sessions at race pace", **values))
        elif code == "no_key":
            out.append(tr("too few harder workouts in the last weeks"))
        elif code == "from_nothing" and r.get("sport"):
            out.append(tr("{sport} from nothing", sport=sport_word(r["sport"], tr)))
        elif code == "from_nothing":
            out.append(tr("a start from nothing"))
        elif code.endswith("_sessions"):
            sport = sport_word(code.removesuffix("_sessions"), tr)
            out.append(tr("{sport} {reached} of {wanted} times a week", sport=sport, **values))
    return [str(x) for x in out]


def _template_stays(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """Why a plan from a template is not made again, and what the athlete can do."""
    if flag.get("again"):
        return tr(
            "Your plan stays as it is. A plan template cannot make the rest of this season: "
            "{what}.",
            what=_template_unfit(flag["reasons"], tr, _alone(flag)),
        )
    if flag.get("outlook") and flag.get("offered"):
        said = tr(
            "Your goal is out of reach: {lacks}. Your plan stays as it is until you choose: "
            "a proposal with lighter weeks waits for you. A later race or another goal helps "
            "too.",
            lacks=_template_lacks(flag["outlook"], tr),
        )
        if flag.get("closed"):
            said += " " + tr(
                "Another proposal for your whole plan could not be carried out and is closed."
            )
        return said
    if flag.get("outlook"):
        return tr(
            "Your plan stays as it is. Made again from what you did, it would not reach your "
            "goal: {lacks}. What helps: a later race or another goal.",
            lacks=_template_lacks(flag["outlook"], tr),
        )
    return tr(
        "Your plan stays as it is. It was made from a plan template, which cannot hold: {what}. "
        "Take that out to have the plan changed.",
        what=_template_unfit(flag["reasons"], tr, _alone(flag)),
    )


def _template_lighter(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """The proposal after weeks that were missed when the goal is out of reach."""
    return tr(
        "Lighter weeks that follow on what you did. Your plan asks more now than is wise "
        "after the weeks you missed, and your goal is out of reach: {lacks}. A later race or "
        "another goal helps too.",
        lacks=_template_lacks(flag["outlook"], tr),
    )


def _template_lighter_gone(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """Why the proposal of lighter weeks was taken back."""
    return tr("Taken back: your plan was made again, so these lighter weeks no longer fit it.")


def _template_lighter_limit(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """Why the proposal of lighter weeks was taken back after a limit."""
    return tr(
        "Taken back: because of a limit your plan was made again from what you did, so "
        "these lighter weeks are in it already."
    )


def _template_lighter_own(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """What a change of a setting stores while the goal is out of reach."""
    return tr(
        "With this change your plan gets the lighter weeks that follow on what you did; "
        "your goal stays out of reach."
    )


def _template_threshold(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """Key sessions that were done in full and look easy next to the threshold."""
    return tr(
        "Check your threshold ({sports}): your key sessions look easy next to it, so the next "
        "ones stay smaller. If they felt hard, it is probably set too high; change it under "
        "Zones & thresholds.",
        sports=", ".join(sport_word(s, tr) for s in flag["sports"]),
    )


def _template_aim(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """What a plan has less of than the swimming it aims for: enough to finish all the same."""
    parts = []
    if "swims" in flag:
        have, aim = (_number(float(x), tr) for x in flag["swims"])
        parts.append(tr("about {have} swims a week instead of {aim}", have=have, aim=aim))
    if "metres" in flag:
        have, aim = (_number(float(x), tr) for x in flag["metres"])
        parts.append(tr("at most {have} of {aim} metres without a stop", have=have, aim=aim))
    line = {
        "hours": tr("Your hours a week leave no room for more swimming"),
        "race": tr("The race before it leaves no room for more swimming"),
        "days": tr("Your training days leave no room for more swimming"),
        "time": tr("There is too little time before the race to build up your swimming further"),
    }[flag["why"]]
    return tr(
        "{why}: {parts}. That is less than ideal for a comfortable swim.",
        why=line,
        parts=", ".join(str(p) for p in parts),
    )


def _template_lighter_chosen(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """Why the proposal of lighter weeks was closed after a setting of the athlete."""
    return tr(
        "Closed: you changed a setting yourself, and your plan was made again from what "
        "you did. That was this choice."
    )


def _template_replaced(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """Why another proposal for the whole season was closed."""
    return tr(
        "Closed: your goal is out of reach, so this could not be carried out. A proposal "
        "with lighter weeks took its place."
    )


FIRST_STEPS = "run-start"  # the ready-made plan of walking and running


def _first_minutes(reasons: list[dict[str, Any]]) -> int:
    """The minutes of running without a stop the first week asks of who starts from nothing."""
    found = (r["minutes"] for r in reasons if r["code"] == "from_nothing" and "minutes" in r)
    return int(next(found, 0))


def first_steps(reasons: list[dict[str, Any]], language: str) -> dict[str, Any] | None:
    """For a page: the plan of walking and running, for who starts running from nothing."""
    from vibesynergy.query import ready_plans

    if not (minutes := _first_minutes(reasons)):
        return None
    name = ready_plans.load()[FIRST_STEPS]["name"][language]
    return {"plan": FIRST_STEPS, "name": name, "minutes": minutes}


def lacks(reasons: list[dict[str, Any]], language: str) -> list[str]:
    """What a season lacks of its goal, each in words."""
    return _each_lack(reasons, i18n.translator(language))


def short(reasons: list[dict[str, Any]], language: str) -> str:
    """The line with a plan that stays short of its goal."""
    tr = i18n.translator(language)
    return tr("This plan stays short of your goal: {lacks}.", lacks=_template_lacks(reasons, tr))


def tight_holiday(reasons: list[dict[str, Any]], language: str, there: bool = True) -> str:
    """The line with a plan that only a holiday of the athlete makes tight; ``there``: whether
    that holiday still is, else only what the plan reaches of what the goal asks."""
    tr = i18n.translator(language)
    if there:
        return _tight_holiday(reasons, tr)
    return tr("It is tight for your goal: {lacks}.", lacks=_template_lacks(reasons, tr))


def _tight_holiday(reasons: list[dict[str, Any]], tr: i18n.Translator) -> str:
    return tr(
        "It is tight for your goal because of your holiday: {lacks}. You can follow this plan; "
        "a later race can give more room.",
        lacks=_template_lacks(reasons, tr),
    )


def shorter(distance: str, three: bool, language: str) -> str:
    return _shorter(distance, three, i18n.translator(language))


def _shorter(distance: str, three: bool, tr: i18n.Translator) -> str:
    """The name of a shorter race, inside a sentence."""
    if three and distance in TRIATHLON:
        return tr(TRIATHLON[distance])
    return KM.get(distance) or _in_sentence(DISTANCE, distance, tr)


def _first_steps(reasons: list[dict[str, Any]], tr: i18n.Translator) -> str:
    """For who starts running from nothing: what the first week asks, and the ready-made plan
    of walking and running for who cannot do that yet."""
    from vibesynergy.query import ready_plans

    if not (minutes := _first_minutes(reasons)):
        return ""
    return " " + tr(
        "This plan is for you if you can run {n} minutes without stopping. Not yet? Take the "
        'ready-made plan "{plan}" first.',
        n=minutes,
        plan=ready_plans.load()[FIRST_STEPS]["name"][tr.lang],
    )


# The distances that have no name of their own.
KM = {
    "5k": "5 km",
    "10k": "10 km",
    "750m": "750 m",
    "1500m": "1500 m",
    "3800m": "3800 m",
}
TRIATHLON = {
    "sprint": "sprint triathlon",
    "olympic": "Olympic triathlon",
    "middle": "half triathlon",
}


def _more_time(more: dict[str, Any], tr: i18n.Translator) -> str:
    """This distance with more training days or hours a week (``template_season``)."""
    given = []
    if more.get("days"):
        given.append(tr("{n} training days a week", n=more["days"]))
    if more.get("hours"):
        given.append(tr("at most {n} hours a week", n=_number(more["hours"], tr)))
    what = f" {tr('and')} ".join(given)
    if more.get("from"):
        day = format_user_date(date.fromisoformat(more["from"]))
        said = tr("this distance from {date} with {what}", date=day, what=what)
    else:
        said = tr("this distance with {what}", what=what)
    return _but_tight(said, bool(more.get("tight")), tr)


def short_of(helps: dict[str, Any]) -> str:
    """What is too little for the goal, by what does work (``template_season._Maker.helps``):
    the ``time`` until the race, the training ``days`` or the ``hours`` a week; ``mix`` when it
    is not one of them alone."""
    more = helps.get("more") or {}
    if helps.get("from"):
        return "mix" if more else "time"
    if more.get("from") or bool(more.get("days")) == bool(more.get("hours")):
        return "mix"
    return "days" if more.get("days") else "hours"


def _template_no_time(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """The goal is out of reach, so no plan was made: why, and what works."""
    helps = flag["helps"]
    works = []
    if helps.get("from"):
        works.append(_later(helps["from"], "from" in (helps.get("tight") or ()), tr))
    if more := helps.get("more"):
        works.append(_more_time(more, tr))
    if helps.get("goal"):
        works.append(
            tr(
                "{distance} on this day",
                distance=_shorter(helps["goal"], flag["short_of_goal"].startswith("tri"), tr),
            )
        )
    lacks = _template_lacks(flag["lacks"], tr)
    out = {
        "time": tr(
            "There is not enough time for this goal, so no plan was made: {lacks}.", lacks=lacks
        ),
        "days": tr(
            "You have too few training days for this goal, so no plan was made: {lacks}.",
            lacks=lacks,
        ),
        "hours": tr(
            "You have too few hours a week for this goal, so no plan was made: {lacks}.",
            lacks=lacks,
        ),
        "mix": tr(
            "This plan does not reach your goal yet, so it was not made: {lacks}.", lacks=lacks
        ),
    }[short_of(helps)]
    if works:
        out += " " + tr("What does work: {what}.", what=f" {tr('or')} ".join(works))
    return (
        out
        + " "
        + tr("You can also choose a plan that stays short of this goal.")
        + _first_steps(flag["lacks"], tr)
    )


def _race_clock(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02d}:{rest:02d}"


def _about(seconds: float, goal: float) -> str:
    """A prediction as a clock time, no more exact than it is: in whole minutes, and for a
    short race in tens of seconds. It stays on its own side of the goal time: what is slower
    than the goal never reads as faster, or the other way round."""
    step = 10 if seconds < 1800 else 60
    shown = round(seconds / step) * step
    if seconds > goal >= shown:
        shown = math.ceil(seconds / step) * step
    elif seconds < goal <= shown:
        shown = math.floor(seconds / step) * step
    return _race_clock(shown)


def _template_goal_time(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """What the goal time is next to what the athlete can do now, and what the sessions do."""
    goal, likely = _race_clock(flag["goal_s"]), _about(flag["likely_s"], flag["goal_s"])
    fast, slow = (_about(x, flag["goal_s"]) for x in flag["now_s"])
    if flag["said"] == "easy":
        return tr(
            "Your goal time of {goal} is easy for you: you can do about {fast} to {slow} now. "
            "You can choose a faster one.",
            goal=goal,
            fast=fast,
            slow=slow,
        )
    if flag["said"] in ("too_far", "ambitious"):
        text = (
            tr(
                "Your goal time of {goal} is not realistic by the race: with good training about "
                "{likely} is.",
                goal=goal,
                likely=likely,
            )
            if flag["said"] == "too_far"
            else tr(
                "Your goal time of {goal} is ambitious: with good training about {likely} is "
                "likely.",
                goal=goal,
                likely=likely,
            )
        )
        if flag.get("pace"):
            pace = localisation.pace(1000 / flag["pace"])
            return f"{text} {tr('Race pace in your plan lies around {pace}.', pace=pace)}"
        if flag.get("pace_from") == "method":
            return f"{text} {tr('Race pace in your plan comes from your method.')}"
        return text
    return tr(
        "Race pace in your plan is not that of your goal time of {goal}: that lies too far from "
        "the race pace this method trains.",
        goal=goal,
    )


def goal_time_first(flag: dict[str, Any], language: str, tight: str | None) -> str:
    """The first line of a preview when the goal time is not simply within reach, or was not
    judged: whether the athlete gets to the finish (``tight``: what makes that tight), what
    is realistic and what they can do. They decide; the plan is the same either way."""
    tr = i18n.translator(language)
    goal = _race_clock(flag["goal_s"])
    finish = tight or tr("You are on course to finish your race.")
    if flag["said"] == "not_judged":
        why = {
            "kind": tr("the app cannot estimate a time for this kind of race"),
            "css": tr("your threshold pace in the water (CSS) is not known"),
            "css_old": tr("your threshold pace in the water (CSS) is too old to go by"),
            "little": tr("too little is known about what you can do now"),
        }[flag["why"]]
        text = tr("Your goal time of {goal} was not judged: {why}.", goal=goal, why=why)
        return f"{finish} {text}"
    if flag["said"] == "easy":
        fast, slow = (_about(x, flag["goal_s"]) for x in flag["now_s"])
        text = tr(
            "Your goal time of {goal} is easy for you: you can do about {fast} to {slow} now.",
            goal=goal,
            fast=fast,
            slow=slow,
        )
    else:
        likely = _about(flag["likely_s"], flag["goal_s"])
        text = (
            tr(
                "Your goal time of {goal} is not realistic by then: with good training about "
                "{likely} is.",
                goal=goal,
                likely=likely,
            )
            if flag["said"] == "too_far"
            else tr(
                "Your goal time of {goal} is ambitious: with good training about {likely} is "
                "likely.",
                goal=goal,
                likely=likely,
            )
        )
    what = tr("You can change the goal time of your race, or go on with this plan as it is.")
    return f"{finish} {text} {what}"


def _light_words(what: list[str], tr: i18n.Translator, *, without: bool = False) -> str:
    words = {
        "strength": tr("strength training"),
        "core": tr("core"),
        "mobility": tr("mobility"),
        "fixed": tr("your fixed training"),
    }
    *most, last = [str(words[k]) for k in words if k in what]
    joined = tr("or") if without else tr("and")
    return f"{', '.join(most)} {joined} {last}" if most else last


def _block_outlook(reasons: list[dict[str, Any]], tr: i18n.Translator) -> str:
    """What to know of a block without a race. There is no goal it can fall short of."""
    out = []
    for r in reasons:
        if r["code"] == "minutes":
            out.append(
                tr(
                    "Your fullest week has {reached} minutes. The advice for your health is "
                    "{wanted} minutes a week, other sports included; less is worth doing too.",
                    reached=int(r["reached"]),
                    wanted=int(r["wanted"]),
                )
            )
        elif r["code"] == "no_test" and r.get("off"):
            out.append(
                tr(
                    "There is no test in the last week, because tests are off in your settings. "
                    "The next block then follows from what you did."
                )
            )
        elif r["code"] == "no_test":
            out.append(
                tr(
                    "There is no test in the last week: it would take too much of a week this "
                    "small. The next block then follows from what you did."
                )
            )
        elif r["code"] == "less_strength":
            out.append(
                tr("To fit your hours there is one strength workout a week in it, not two.")
                if r["left"]
                else tr("Your hours leave no room for strength training in it.")
            )
        elif r["code"] == "no_light":
            out.append(
                tr(
                    "To fit your hours there is no {what} in it.",
                    what=_light_words(r["what"], tr, without=True),
                )
            )
        elif r["code"] == "on_top":
            out.append(
                tr(
                    "On top of your {hours} hours comes {what}: up to {minutes} minutes a week.",
                    hours=_number(r["hours"], tr),
                    what=_light_words(r["what"], tr),
                    minutes=r["minutes"],
                )
            )
        elif r["code"] == "missed":
            out.append(
                tr("You missed {weeks} at the end of this block.", weeks=_n_weeks(r["weeks"], tr))
            )
        elif r["code"] == "no_key":
            out.append(tr("There are few harder workouts in it."))
        elif r["code"] == "from_nothing":
            out.append(tr("It begins from nothing, so with very short and easy sessions."))
    return " ".join(str(x) for x in out) + _first_steps(reasons, tr)


def _template_outlook(flag: dict[str, Any], tr: i18n.Translator) -> str:
    if flag.get("block"):
        return _block_outlook(flag["reasons"], tr)
    if flag["state"] == "goal_time":
        return _template_goal_time(flag, tr)
    if flag["state"] == "distance":
        if "km" in flag:
            return tr(
                "Your longest run is {minutes} minutes, about {km} km at your pace: the rest of "
                "the race will be new to you. Start slowly and plan short walking breaks.",
                minutes=flag["minutes"],
                km=flag["km"],
            )
        return tr(
            "Your longest run is {minutes} minutes. Is that less than {km} km for you, then much "
            "of the race will be new to you: start slowly and plan short walking breaks.",
            minutes=flag["minutes"],
            km=flag["under"],
        )
    if flag.get("because") == "holiday":
        return _tight_holiday(flag["reasons"], tr) + _first_steps(flag["reasons"], tr)
    lacks = _template_lacks(flag["reasons"], tr)
    if flag.get("because") == "race":
        return tr(
            "It is tight for your goal because of a race before it: {lacks}. You can follow this "
            "plan; without a race before it there is more room.",
            lacks=lacks,
        ) + _first_steps(flag["reasons"], tr)
    if flag["state"] == "tight":
        return tr(
            "It is tight for your goal: {lacks}. You can follow this plan; a later race gives "
            "more room.",
            lacks=lacks,
        ) + _first_steps(flag["reasons"], tr)
    return tr(
        "There is not enough time left for your goal: {lacks}. What helps: a later race or "
        "another goal.",
        lacks=lacks,
    ) + _first_steps(flag["reasons"], tr)


def _template_blocked(flag: dict[str, Any], tr: i18n.Translator) -> str:
    from vibesynergy.query import template_season

    alone = _alone(flag)
    what = _template_unfit(flag["reasons"], tr, alone, flag.get("events") or ())
    if alone:  # nothing else makes a plan without a race
        return tr(
            "No plan was made: a plan template cannot hold {what}. Leave that out of this plan.",
            what=what,
        )
    if flag.get("lacks"):
        works = _works_beside(flag, tr)
        if flag.get("more"):
            works.append(_more_time(flag["more"], tr))
        if "hours" not in flag["reasons"]:  # else leaving it out is not enough
            works.append(tr("leaving it out of this plan"))
        out = tr(
            "No plan was made: with {what} in it the season does not reach your goal: {lacks}.",
            what=what,
            lacks=_template_lacks(flag["lacks"], tr),
        )
        if works:
            out += " " + tr("What does work: {what}.", what=f" {tr('or')} ".join(works))
        return out
    if more := flag.get("more"):
        return tr(
            "No plan was made: in its fullest week this goal asks more than your most of {max} "
            "hours. What does work: {what}.",
            max=_number(flag["max"], tr),
            what=_more_time(more, tr),
        )
    if flag["reasons"] == [template_season.FAULTS]:
        return tr("No plan was made.") + " " + _unsound(flag, tr)
    if not set(flag["reasons"]) <= {*template_season.LEAVABLE}:  # leaving it out is not enough
        return tr(
            "No plan was made: a plan template cannot hold {what}. You can take the template "
            "back: your weeks are then calculated without your answers about where you start.",
            what=what,
        )
    return tr(
        "No plan was made: a plan template cannot hold {what}. Leave that out of this plan, or "
        "take the template back: your weeks are then calculated without your answers about "
        "where you start.",
        what=what,
    )


def _template_note(flag: dict[str, Any], tr: i18n.Translator) -> str:
    what = _template_unfit(flag["reasons"], tr, _alone(flag))
    if flag.get("chosen"):
        return tr(
            "You left this out of your plan: {what}. The weeks do not count on it.", what=what
        )
    if flag.get("weeks"):
        return tr(
            "Your plan was made again because of your limit. The plan template could "
            "not hold everything ({what}), so the weeks were made without a template.",
            what=what,
        )
    return tr(
        "Your plan was made again because of your limit. The weeks do not take into "
        "account: {what}. A plan template cannot hold that.",
        what=what,
    )


def _template_off(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """The plan came from a template and this installation no longer makes plans that way."""
    return tr(
        "Plan templates are switched off here, so these weeks were made by the week "
        "calculation and no longer by your plan template. Undo gives you the plan you had."
    )


def _template_hours(flag: dict[str, Any], tr: i18n.Translator) -> str:
    from vibesynergy.query import plan_week_hours

    if flag.get("alone"):
        return tr(
            "Your maximum of {hours} hours a week is less than the shortest workouts take "
            "together in {count} (week of {weeks}). Those weeks are a little over it.",
            hours=_number(flag["max"], tr),
            count=_n_weeks(len(flag["weeks"]), tr),
            weeks=_weeks(flag["weeks"]),
        )
    endurance = flag["covers"] == plan_week_hours.COVERS_ENDURANCE
    return tr(
        "Your maximum of {hours} hours per week ({what}) does not fit in {count} (week of "
        "{weeks}): there is no smaller plan that reaches your goal. Raise your maximum, or "
        "choose a later race or another goal.",
        hours=_number(flag["max"], tr),
        what=tr("endurance only") if endurance else tr("all training"),
        count=_n_weeks(len(flag["weeks"]), tr),
        weeks=_weeks(flag["weeks"]),
    )


def shown(flag: dict[str, Any]) -> bool:
    """Whether a note about the whole season is said to the athlete, in the preview and in the
    revision: weeks above or below what he asked, a race that changes the rhythm, and the
    standard distance a custom one was built as (a distance he chose himself is no news)."""
    kind = flag.get("kind")
    return bool(flag.get("text")) and (
        kind in ("minima", "recent_floor", "race_rhythm", *TEMPLATE_NOTES, *EARLIER_NOTES)
        or (kind == "goal_build" and bool(flag.get("custom_km")))
    )


def _method(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if flag.get("bands"):
        return tr(
            "{name}: the season has {weeks} weeks, and not every phase fits the weeks of the "
            "method: {phases}.",
            name=flag["name"],
            weeks=flag["weeks"],
            phases=", ".join(flag["bands"]),
        )
    if flag.get("min_weeks"):
        return tr(
            "{name} asks at least {min_weeks} weeks and there are {weeks}: the phases are shorter.",
            name=flag["name"],
            min_weeks=flag["min_weeks"],
            weeks=flag["weeks"],
        )
    missing = flag.get("missing")
    if not missing or "name" not in flag:
        return None
    return tr(
        "The method {name} lacks in the knowledge base: {missing}; those sessions are not in "
        "the plan.",
        name=flag["name"],
        missing=", ".join(sorted(missing)[:6]),
    )


def _block(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    race = flag.get("race") or {}
    if not race.get("title") or not race.get("priority"):
        return None
    name = f"{race['title']} ({race['priority']})"
    reason = flag.get("reason")
    if reason == "sport":
        return tr(
            "{race} is a {sport}: the plan makes no block of its own for it; the race gets its "
            "easy days.",
            race=name,
            sport=race.get("sport"),
        )
    if reason == "distance":
        return tr(
            "{race} has no distance: add one and the race gets its block. For now only the "
            "easy days around the race.",
            race=race["title"],
        )
    if reason == "accepted":
        return tr(
            "{race}: the block does not fully fit your hours or weeks; you accept that risk, "
            "the plan builds the whole block.",
            race=name,
        )
    reasons = flag.get("reasons") or []
    if not reasons or any(r not in BLOCK_WHAT for r in reasons):
        return None
    if flag.get("no_most") and "hours" in reasons:  # no hours of the athlete's: no fault of those
        return tr(
            "{race}: the whole block does not fit next to the training for your main race. The "
            "plan builds what fits; choose what you want: the goal 'finish', the race to C or "
            "accepting the risk.",
            race=name,
        )
    return tr(
        "{race}: {reasons} are too tight for the whole block. The plan builds what fits; "
        "choose what you want: the goal 'finish', the race to C, more hours or accepting the "
        "risk.",
        race=name,
        reasons=f" {tr('and')} ".join(tr(BLOCK_WHAT[r]) for r in reasons),
    )


def _incomplete(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    problem = flag.get("problem")
    if problem not in PROBLEM or not flag.get("weeks"):
        return None
    sport = sport_word(flag.get("sport"), tr)
    text = tr(
        PROBLEM[problem],
        what=f"{_word(ROLE, flag.get('role') or 'session', tr)} {sport}".strip(),
        why=_word(WHY, flag.get("why"), tr),
        sport=sport,
    )
    return f"{text} {tr('Weeks of {weeks}.', weeks=_weeks(flag['weeks']))}"


def _limits(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    sports, weeks = flag.get("sports"), flag.get("weeks")
    if not sports or not weeks:
        return None
    parts = [
        tr("{sport} up to {hours} h", sport=sport_word(s, tr), hours=_number(h, tr, 1))
        for s, h in sorted(sports.items())
    ]
    return tr(
        "Your hours target is higher than the sessions can hold in {count} (their limits are "
        "in the knowledge base): the hours of those weeks are lowered to what the sessions "
        "hold, {parts} under the target ({weeks}). You do not need to do anything; if you want "
        "those hours, add a day for that sport.",
        count=_n_weeks(len(weeks), tr),
        parts=f" {tr('and')} ".join(parts),
        weeks=_weeks(weeks),
    )


def _minima(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    weeks, added = flag.get("weeks"), flag.get("added")
    if not weeks or not isinstance(added, (int, float)):
        return None
    return tr(
        "Your method needs more time than your hours target in {count}: its sessions are "
        "longer together, even each at the knowledge base's minimum. Those weeks get the hours "
        "their sessions need, up to {added} h more ({weeks}). Rather keep to your hours? "
        "Choose fewer sessions or another method.",
        count=_n_weeks(len(weeks), tr),
        added=_number(added, tr, 1),
        weeks=_weeks(weeks),
    )


def _relocated(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    count = flag.get("count")
    if not isinstance(count, int):
        return None
    if count == 1:
        return tr(
            "1 session could not go on its day (fixed moment, rest day or the hard-day rule) "
            "and is on another free day of that week."
        )
    return tr(
        "{n} sessions could not go on their day (fixed moment, rest day or the hard-day rule) "
        "and are on another free day of that week.",
        n=count,
    )


# --- preferences, long sessions, blocks, hours and the starting point (#273, third slice) ----

DAY_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WISH = {"long_run_days": "long run", "long_ride_days": "long ride"}
PREF_WHY = {
    "rest": "a rest day",
    "blocked": "a race or a day you cannot train",
    "fixed": "a fixed moment",
    "sport": "another session of that sport on that day",
    "hard_days": "the hard-day rule",
    "other": "the week pattern",
}
CONFLICT = {
    "long_rest": "a day before the long session is a rest day ({days}); the rest day comes first",
    "swim_rest": "a swim day is a rest day ({days}); the rest day comes first",
}
BLOCK_SPORT = {"run": "running block", "ride": "cycling block", "swim": "swimming block"}


def _days(days: list[int], joiner: str, tr: i18n.Translator) -> str:
    return joiner.join(tr(DAY_SHORT[d]) for d in sorted(days))


def _wish(key: str, days: list[int], tr: i18n.Translator) -> str:
    what = sport_word("swim", tr) if key == "swim_days" else _word(WISH, key, tr)
    return tr("{what} on {days}", what=what, days=_days(days, f" {tr('or')} ", tr))


def _preferences(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    met, total, wishes = flag["met"], flag["total"], flag["wishes"]
    order = ["swim_days", "long_run_days", "long_ride_days"]
    keys = sorted(total, key=lambda k: order.index(k) if k in order else len(order))
    parts = []
    for key in keys:
        n, ok = total[key], met.get(key, 0)
        when = tr("all {n} weeks", n=n) if ok == n else tr("{ok} of {n} weeks", ok=ok, n=n)
        parts.append(f"{_wish(key, wishes[key], tr)}: {when}")
    return tr("Your preferences in the plan: {parts}.", parts="; ".join(parts))


def _preference(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    key, weeks = flag["preference"], flag["weeks"]
    if "days" not in flag or not weeks:
        return None
    wish = _wish(key, flag["days"], tr)
    why = _word(PREF_WHY, flag["why"], tr)
    if flag.get("to"):
        return tr(
            "Preference not met: {wish} ({why}); those weeks on {days}. Weeks of {weeks}.",
            wish=wish,
            why=why,
            days=_days(flag["to"], ", ", tr),
            weeks=_weeks(weeks),
        )
    return tr(
        "Preference not met: {wish} ({why}). Weeks of {weeks}.",
        wish=wish,
        why=why,
        weeks=_weeks(weeks),
    )


def _conflict(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    found = flag.get("conflicts")
    if not found:
        return None
    parts = [
        f"{sport_word(c['sport'], tr)}: {tr(CONFLICT[c['kind']], days=_days(c['days'], ', ', tr))}"
        for c in found
    ]
    return tr("Your day choices contradict each other: {parts}.", parts="; ".join(parts))


def _long_start(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if "hours" not in flag:
        return None
    name = sport_word(flag["sport"], tr)
    reasons = []
    if flag.get("limit") is not None:
        reasons.append(
            tr(
                "the method keeps it to at most {minutes} minutes in this phase",
                minutes=f"{flag['limit']:.0f}",
            )
        )
    if flag["hours"]:
        reasons.append(tr("your hours for {sport} do not allow more that week", sport=name))
    return tr(
        "Your long {sport} session was about {now} minutes in recent weeks. The plan starts at "
        "{planned} minutes: {why}.",
        sport=name,
        now=f"{flag['now']:.0f}",
        planned=flag["planned"],
        why=f" {tr('and')} ".join(reasons),
    )


def _grow(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if "target" not in flag:
        return None
    name = sport_word(flag["sport"], tr)
    weeks = flag["weeks"]
    why = (
        tr("it does not grow faster per week than the step in the knowledge base")
        if flag["why"] == "step"
        else tr("your hours for {sport} do not allow more", sport=name)
    )
    return tr(
        "The long {sport} session stays below the knowledge base's build in {count} (for "
        "example {minutes} where {target} minutes is set): {why}. Weeks of {weeks}.",
        sport=name,
        count=_n_weeks(len(weeks), tr),
        minutes=flag["minutes"],
        target=f"{flag['target']:.0f}",
        why=why,
        weeks=_weeks(weeks),
    )


def _race_sim_test(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if "days" not in flag or "after" not in flag:
        return None
    return tr(
        "A test within {n} days after a race simulation is left out (knowledge base): {days}.",
        n=flag["after"],
        days=_weeks(flag["days"]),
    )


def _race_sim(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if "share" not in flag:
        return None
    return tr(
        "After a race simulation the long session soon after is {share} of its length "
        "(knowledge base): {days}.",
        share=f"{flag['share']:.0%}",
        days=_weeks(flag["days"]),
    )


def _block_plan(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    race, b = flag.get("race") or {}, flag.get("block")
    if not b or not race.get("title"):
        return None
    return block_line(race, b, tr)


def block_line(race: dict[str, Any], b: dict[str, Any], tr: i18n.Translator) -> str:
    """A race block in one line: "Half marathon (B): running block from week 18, 2→3
    sessions, long session up to 1h45, 1 week taper"."""
    name = f"{race['title']} ({race['priority']})"
    block = tr("{block} from week {n}", block=tr(BLOCK_SPORT[b["sport"]]), n=b["from_week"])
    bits = [f"{name}: {block}"]
    if b["sessions_sharpen"]:
        change = f"{b['sessions_before']}→{b['sessions_sharpen']}"
        bits.append(tr("{n} sessions", n=change))
        minutes = round(b["long_to_minutes"] or 0)
        bits.append(tr("long session up to {h}h{m}", h=minutes // 60, m=f"{minutes % 60:02d}"))
    else:
        bits.append(tr("{n} sessions per week", n=b["sessions_before"]))
    if b["taper_weeks"]:
        bits.append(tr("{weeks} taper", weeks=_n_weeks(b["taper_weeks"], tr)))
    if b["borrowed_hours"]:
        bits.append(tr("borrows up to {hours} h per week", hours=_number(b["borrowed_hours"], tr)))
    return ", ".join(bits)


def _beyond_window(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if "until" not in flag or "first" not in flag:
        return None
    return tr(
        "After {until} your plan stays as it is. The build would still lay out {sessions} and "
        "{weeks} differently there (first: {first}), for example through the build-up of the "
        "long sessions, the spacing of tests or your hours maximum. That was not applied. If "
        "you want it, say so: the plan is then rebuilt from that day "
        "(vibesynergy_plan_replan_apply with from_date).",
        until=format_user_date(date.fromisoformat(flag["until"])),
        sessions=_n_sessions(flag["sessions"], tr),
        weeks=_n_weeks(flag["weeks"], tr),
        first=format_user_date(date.fromisoformat(flag["first"])),
    )


def _coach_gone(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    days = ", ".join(format_user_date(date.fromisoformat(d)) for d in flag["days"][:5])
    if len(flag["days"]) > 5:
        days += ", …"
    return tr(
        "The season changed here, so {n} earlier changes of the AI coach no longer fit and were "
        "not kept ({days}). The reason then: {reasons}",
        n=flag["n"],
        days=days,
        reasons=" / ".join(flag["reasons"]),
    )


def _coach_strength(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """A strength goal of the AI coach that goes, and why."""
    days = ", ".join(format_user_date(date.fromisoformat(d)) for d in flag["days"][:5])
    if len(flag["days"]) > 5:
        days += ", …"
    if flag["why"] == "off":
        return tr(
            "The strength time your AI coach set goes out, because strength is off. Weeks: {days}.",
            days=days,
        )
    return tr(
        "The strength time your AI coach set no longer fits in your hours a week, so the plan "
        "sets it again. Weeks: {days}.",
        days=days,
    )


def _hours_cap(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    from vibesynergy.query import plan_week_hours

    if "covers" not in flag:
        return None
    high = flag.get("max")
    what = (
        tr("endurance only")
        if flag["covers"] == plan_week_hours.COVERS_ENDURANCE
        else tr("all training")
    )
    if flag.get("why") == "minima":
        if high is None:
            return None
        over = flag["over"]
        return tr(
            "Your maximum of {hours} hours per week ({what}) does not fit in {count}: the "
            "sessions together are at least as long as the knowledge base asks per session "
            "(week of {weeks}). Those weeks are above it; raise your maximum or choose fewer "
            "sessions if you do not want that.",
            hours=_number(high, tr),
            what=what,
            count=_n_weeks(len(over), tr),
            weeks=_weeks(over),
        )
    if flag.get("why") != "agreed":
        return None
    shown, over = flag["weeks"], flag["over"]
    limit = (
        tr(
            "Your maximum of {hours} hours per week ({what}) was not applied",
            hours=_number(high, tr),
            what=what,
        )
        if high is not None
        else tr("Your hours were not applied")
    )
    return tr(
        "{limit} in the weeks you approved or changed yourself ({n}: week of {weeks}); {over} "
        "of them are above your maximum. Those weeks stay as they are. If you want them to "
        "follow your setting, say so: your AI coach can build them again "
        "(vibesynergy_plan_replan_apply with release_agreed; your own edits to single sessions "
        "stay). Otherwise they stay as they are.",
        limit=limit,
        n=len(shown),
        weeks=_weeks(shown),
        over=len(over),
    )


def _hours(hours: float, tr: i18n.Translator) -> str:
    return _number(round(hours, 1), tr)


def _start_week(item: dict[str, Any], tr: i18n.Translator) -> str:
    if item.get("week"):
        return tr("week {n}", n=item["week"])
    return tr("the week of {day}", day=format_user_date(date.fromisoformat(item["monday"])))


def _recent(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if flag.get("reason") == "no_history":
        return tr("No recent training found to build on: the plan starts at your chosen hours.")
    info = flag.get("info")
    if not info or not info.get("first"):
        return None
    return tr("Starting point: {line}", line=recent_line(info, tr))


def recent_line(info: dict[str, Any], tr: i18n.Translator) -> str:
    """The starting point of a build on recent training in one line."""
    out: str = tr(
        "Last {weeks} weeks averaged {hours} h",
        weeks=info["weeks"],
        hours=_hours(info["average"], tr),
    )
    split = " · ".join(
        f"{sport_word(s, tr)} {_hours(h, tr)}" for s, h in info["sports"].items() if h > 0
    )
    out += f" ({split})" if split else ""
    first = info["first"]
    start = tr(
        "starts {week} at {hours} h", week=_start_week(first, tr), hours=_hours(first["hours"], tr)
    )
    out += f"; {start}"
    recovery = info.get("next_recovery")
    if recovery and recovery["monday"] == first["monday"]:
        out += f" ({tr('a recovery week')})"
    elif recovery and recovery.get("week"):
        out += ", " + tr("recovery week {n} follows your rhythm", n=recovery["week"])
    elif recovery:
        out += ", " + tr(
            "the recovery week in {week} follows your rhythm", week=_start_week(recovery, tr)
        )
    extra: list[str] = []
    after = int(info.get("race_recovery_weeks") or 0)
    if after == 1:
        extra.append(tr("first 1 recovery week after your race"))
    elif after:
        extra.append(tr("first {n} recovery weeks after your race", n=after))
    if info.get("calm"):
        extra.append(tr("the first weeks do not build up faster, as you chose"))
    if info.get("held"):
        extra.append(tr("you are tired, so the first week does not build"))
    missed = int(info.get("missed") or 0)
    if missed and info.get("missed_counted"):
        extra.append(
            tr("1 missed week counts in the average")
            if missed == 1
            else tr("{n} missed weeks count in the average", n=missed)
        )
    elif missed:
        extra.append(
            tr("1 missed week does not count in the average")
            if missed == 1
            else tr("{n} missed weeks do not count in the average", n=missed)
        )
    longest = " · ".join(
        f"{sport_word(s, tr)} {m} min" for s, m in (info.get("longest") or {}).items()
    )
    if longest:
        extra.append(tr("your longest session now: {sessions}", sessions=longest))
    if extra:
        out += "; " + "; ".join(extra)
    return out + "."


def _goes_on(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """The season goes on to the race that the earlier plan was for."""
    out = tr(
        "After this race the training goes on to {race} on {date}. The workouts up to it are "
        "planned again.",
        race=flag["race"],
        date=format_user_date(date.fromisoformat(flag["date"])),
    )
    if drops := flag.get("drops"):
        sports = ", ".join(f"{sport_word(s, tr)} ({n})" for s, n in drops.items())
        out += " " + tr("Workouts of these sports go out after this race: {sports}.", sports=sports)
    return out


def _after_plan(flag: dict[str, Any], tr: i18n.Translator) -> str:
    """What an earlier plan still has after the last day of the new one, and whether it goes."""
    first, until = (format_user_date(date.fromisoformat(flag[k])) for k in ("from", "until"))
    n = flag["sessions"]
    out = (
        tr("After this plan, 1 workout of your earlier plan is left, on {first}.", first=first)
        if n == 1
        else tr(
            "After this plan, {n} workouts of your earlier plan are left, from {first} up to "
            "{until}.",
            n=n,
            first=first,
            until=until,
        )
    )
    if not flag["goes"]:
        return f"{out} {tr('They stay: the race they lead to is still a main race of yours.')}"
    out += " " + tr("They are taken out. Your races stay in the calendar.")
    if flag["stay"]:
        out += " " + tr("What you agreed to or changed yourself stays too.")
    return out


def _equipment(flag: dict[str, Any], tr: i18n.Translator) -> str | None:
    if "swims" not in flag:
        return None
    if flag["swims"] == 1:
        return tr("1 swim left out: you have no pool then.")
    return tr("{n} swims left out: you have no pool then.", n=flag["swims"])


_BUILD: dict[str, Callable[[dict[str, Any], i18n.Translator], str | None]] = {
    "setting": _setting,
    **dict.fromkeys(LIGHT, _light),
    "incomplete": _incomplete,
    "limits": _limits,
    "minima": _minima,
    "relocated": _relocated,
    "kb_rule_missing": _rule_missing,
    "recent_floor": _recent_floor,
    "race_rhythm": _race_rhythm,
    "goal_build": _goal_build,
    "method": _method,
    "block": _block,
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
    "coach_gone": _coach_gone,
    "coach_strength": _coach_strength,
    "recent": _recent,
    "template_stays": _template_stays,
    "template_lighter": _template_lighter,
    "template_lighter_gone": _template_lighter_gone,
    "template_lighter_chosen": _template_lighter_chosen,
    "template_lighter_limit": _template_lighter_limit,
    "template_lighter_own": _template_lighter_own,
    "template_replaced": _template_replaced,
    "template_no_time": _template_no_time,
    "template_blocked": _template_blocked,
    "template_outlook": _template_outlook,
    "template_unfit": _template_note,
    "template_hours": _template_hours,
    "template_off": _template_off,
    "template_aim": _template_aim,
    "after_plan": _after_plan,
    "goes_on": _goes_on,
    "template_threshold": _template_threshold,
}


def build(flag: dict[str, Any], language: str) -> str | None:
    """The flag's sentence written from its values, in English or (anything else) Dutch;
    None when the flag lacks them or its kind is unknown."""
    write = _BUILD.get(str(flag.get("kind")))
    if write is None:
        return None
    try:
        built = write(flag, i18n.translator("en" if language == "en" else "nl"))
    except (KeyError, TypeError, ValueError):
        return None
    return None if built is None else str(built)


def with_text(flag: dict[str, Any]) -> dict[str, Any]:
    """The builder's flag with its sentence in Dutch, the plan's source language."""
    built = build(flag, "nl")
    if built is None:  # the plan stands; only its sentence is missing
        log.warning("no sentence for the plan warning %s", flag.get("kind"))
    return {**flag, "text": built or ""}


def text(flag: dict[str, Any], language: str) -> str | None:
    """The flag's sentence in ``language``: the stored Dutch text for ``nl`` (and whenever
    English cannot be built from the flag's values), else the English one."""
    stored = flag.get("text")
    if language != "en" or (flag.get("kind") == "kb_rule_missing" and not stored):
        return stored
    return build(flag, "en") or stored
