"""Functions in the chat with the AI coach (#382 step 3b): a conversation with a helpful form.

A function is a declaration, here, as data: a goal, a small preset form (a few choices that
the coach cannot work out itself, each with a one-line hint, plus free text), the context
packs the coach gets preloaded while it is active (``context.BLOCKS``), the tools it adds to
the chat's allow-list while it is active, the checks its result must have been through, and
how its result is shown. Its instructions are a knowledge-base prompt article
(``coach-prompt-<prompt>``, seeded from ``docs/coach-prompts``), as every task's are.

A function becomes active in the main session when the athlete sends its form (from a page's
request block or the chat's own menu), or when the AI coach starts it because he asked for
it in words (the chat tool ``chat_function_start``). While it is active the turn has the
function's tools, its prompt and its context; a plan turn goes on until its concept is
whole (the guards in ``coach_runner.chat``). It ends when the athlete applies or keeps the result,
when the coach ends it, or after ``query.chat.FUNCTION_HOURS`` without use.

To add a function: a ``Function`` in ``FUNCTIONS`` with its form builder, and a prompt
article in ``docs/coach-prompts/chat-<id>.md`` (its job in ``query.coach_prompts.JOBS``).
Nothing here decides coaching content: the form gives the athlete's wishes, the coach does
the work, and the checks inform it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from vibesynergy.core import localisation

TEXT_LIMIT = 1000  # the free-text field of a form


@dataclass(frozen=True)
class Field:
    """One question of a function's form. ``kind``: ``one`` (one choice), ``many`` (toggle
    chips, at least ``min``) or ``text`` (free text). ``label`` and ``hint`` are English,
    translated by the portal; the options come from the form builder. ``when``: the field is
    asked only while an earlier answer has this value (``{"goal": "none"}``); otherwise its
    answer is left out."""

    id: str
    kind: str
    label: str
    hint: str
    min: int = 0
    when: tuple[tuple[str, str], ...] = ()
    # The form's group it sits in (#417): the choices are shown as closed groups, one open
    # at a time, each with a one-line summary; the free text sits below them, ungrouped.
    group: str = ""


@dataclass(frozen=True)
class Function:
    id: str
    title: str  # what the athlete reads (English; the portal translates it)
    goal: str  # the goal line for the AI coach (Dutch, as the prompts are)
    prompt: str  # the prompt article's job: coach-prompt-<prompt>
    fields: tuple[Field, ...]
    form: Callable[[Any, date], dict[str, Any]]  # options per field and the prefill
    describe: Callable[[dict[str, Any], dict[str, Any]], str]  # the answers in words
    context: tuple[str, ...]  # context packs (context.BLOCKS), loaded at every turn
    tools: frozenset[str]  # added to the chat's tools while the function is active
    checks: tuple[str, ...]  # the tools whose result the coach reads before showing it
    preview: str  # how the result is shown in the chat: "plan_concept", "activity_texts"
    request: str  # the message when the athlete sends the form without words (English)
    # Why an option does not fit the answers before it (#417): ``(field, built, answers,
    # today) -> {value: reason}`` (``built``: the form as ``form`` built it, read once);
    # None: every option fits.
    reasons: Callable[..., dict[str, dict[str, Any]]] | None = None
    # Lines under a field about the field, not one option: ``(field, built, answers) ->
    # [reason]``.
    notes: Callable[..., list[dict[str, Any]]] | None = None
    # Where a single choice goes when the athlete's own change made it not fit (#417):
    # ``(field, built, answers, value, reasons, before, today) -> value | None`` (None: left
    # open, the AI coach works it out). Only after his own change, never on opening the form.
    fallback: Callable[..., str | None] | None = None
    # The form's groups in order, with their titles (English; the portal translates).
    groups: tuple[tuple[str, str], ...] = ()
    # The task whose model its turns run on when the athlete started it (#421): "chat", or
    # "plan_chat" ("Plan in the chat") from its first turn.
    task: str = "chat"


# --- "Make my plan" ------------------------------------------------------------------------

PLAN_TOOLS = frozenset(
    {
        "vibesynergy_plan_concept_open",
        "vibesynergy_plan_concept_write",
        "vibesynergy_plan_concept_mark",
        "vibesynergy_plan_concept_discard",
    }
)
PERIODS = ("race", "4", "8", "12", "16", "24")
SPORTS = ("run", "ride", "swim")
ENDURANCE = SPORTS
# Added to any plan, with or without a race (#417); "none" is a valid answer.
EXTRAS = ("strength", "mobility", "core")
NO_EXTRAS = "none"
HOURS = ("4", "6", "8", "10", "12", "13")  # up to that many hours a week; 13: more than 12
COACH_CHOOSES = "coach"
DAY_WORDS = ("ma", "di", "wo", "do", "vr", "za", "zo")
SPORT_WORDS = {
    "run": "lopen",
    "ride": "fietsen",
    "swim": "zwemmen",
    "strength": "kracht",
    "mobility": "mobiliteit",
    "core": "core en stabiliteit",
    NO_EXTRAS: "niets extra",
}
# What the athlete reads (English; the portal translates it).
SPORT_LABELS = {
    "run": "Running",
    "ride": "Cycling",
    "swim": "Swimming",
    "strength": "Strength",
    "mobility": "Mobility",
    "core": "Core & stability",
}
HOURS_LABELS = {
    "4": "up to 4 h",
    "6": "4\u20136 h",
    "8": "6\u20138 h",
    "10": "8\u201310 h",
    "12": "10\u201312 h",
    "13": "more than 12 h",
}
HOURS_WORDS = {
    "4": "tot 4 uur",
    "6": "4 tot 6 uur",
    "8": "6 tot 8 uur",
    "10": "8 tot 10 uur",
    "12": "10 tot 12 uur",
    "13": "meer dan 12 uur",
}

# The groups of the form, in order, with their titles (English; the portal translates).
PLAN_GROUPS = (
    ("goal", "Goal"),
    ("sports", "Sports"),
    ("time", "Days and time"),
    ("method", "Method"),
)
# The fields in the form's order: an answer greys only the options of the fields after it.
PLAN_FIELDS = (
    Field(
        "goal",
        "one",
        "What are you training for?",
        "A race from your season, or none.",
        group="goal",
    ),
    Field(
        "period",
        "one",
        "For how long?",
        "From next week. Up to the race includes the taper and the race week.",
        group="goal",
    ),
    # Asked only without a race: with a race, the sports follow from it.
    Field(
        "sports",
        "many",
        "Which sports do you want to stay fit in?",
        "One or more.",
        min=1,
        when=(("goal", "none"),),
        group="sports",
    ),
    Field(
        "extras",
        "many",
        "What do you add to your training?",
        "Your AI coach fits it into your weeks.",
        group="sports",
    ),
    Field(
        "days",
        "many",
        "On which days do you train?",
        "The other days are rest days.",
        min=2,
        group="time",
    ),
    Field(
        "hours",
        "one",
        "How much time a week, roughly?",
        "Your AI coach builds up to it.",
        group="time",
    ),
    Field(
        "method",
        "one",
        "Which training method?",
        "Your AI coach can choose the one that fits you best.",
        group="method",
    ),
    # The plan settings beyond these choices (#433): tests and starting point, rhythm and
    # taper, fixed moments, day preferences and the other races, sent with the form and saved
    # when he applies the plan. The page draws them (plan_builder.js), not as chips.
    Field("details", "settings", "Plan settings", "Saved when you apply the plan."),
    Field(
        "request",
        "text",
        "Anything to add?",
        "In your own words, for example: no pool on Fridays, the gym on Tuesdays.",
    ),
)


def _hours_bucket(value: Any) -> str | None:
    try:
        hours = float(value)
    except (TypeError, ValueError):
        return None
    return next((h for h in HOURS if hours <= float(h)), "13")


def _sports_of(settings: dict[str, Any]) -> list[str]:
    """The endurance sports in the athlete's own builder settings (only the keys he set)."""
    if "sport" not in settings:
        return []
    sport = settings["sport"]
    return list(ENDURANCE) if sport == "triathlon" else [sport] if sport in ENDURANCE else []


def _extras_of(settings: dict[str, Any]) -> list[str] | None:
    """What the athlete added in his own builder settings: strength, mobility and core.
    None: he set none of them (left open); an empty list: he chose none."""
    if not any(k in settings for k in ("strength", "mobility", "core")):
        return None
    out = ["strength"] if settings.get("strength") else []
    for key in ("mobility", "core"):  # each as itself
        found = settings.get(key)
        if isinstance(found, dict) and found.get("on"):
            out.append(key)
    return out or [NO_EXTRAS]


def _hours_option(value: str) -> dict[str, Any]:
    """An hours choice with the range it stands for (``from`` up to ``to`` hours a week;
    ``to`` None: more), so a method's hours can be weighed against it."""
    index = HOURS.index(value)
    last = index == len(HOURS) - 1
    return {
        "value": value,
        "label": HOURS_LABELS[value],
        "from": float(HOURS[index - 1]) if index else 0.0,
        "to": None if last else float(value),
    }


def _needs(defn: Any) -> set[str]:
    """The gear a KB method cannot do without (``needs.gear.required``)."""
    needs = defn.data.get("needs") if defn is not None else None
    gear = needs.get("gear") if isinstance(needs, dict) else None
    return set((gear.get("required") if isinstance(gear, dict) else None) or [])


def _span(value: Any) -> bool:
    """Whether a KB method's ``hours`` is a ``[least, most]`` pair."""
    return (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(v, (int, float)) for v in value)
        and value[0] <= value[1]
    )


def _excluded(defn: Any) -> list[str]:
    """The add-ons of the plan form's extras that a KB method leaves out (``mode =
    "excludes"``)."""
    if defn is None:
        return []
    return [a for a in EXTRAS if defn.mode(a) == "excludes"]


def race_facts(stored: dict[str, Any], sport: Any) -> dict[str, Any]:
    """What VibeSynergy knows of a race from the athlete's own data: its distance, goal time
    and the sports a plan for it has (``plan_builder.RACE_PLAN_SPORTS``; a triathlon is run,
    ride and swim)."""
    from vibesynergy.query import plan_builder

    extra = stored.get("extra") or {}
    out: dict[str, Any] = {}
    if extra.get("distance"):
        out["distance_km"] = round(float(extra["distance"]) / 1000, 2)
    if extra.get("goal_time"):
        out["goal_time"] = str(extra["goal_time"])
    plan_sports = plan_builder.RACE_PLAN_SPORTS.get(str(sport or ""), ())
    sports = [s for p in plan_sports for s in (ENDURANCE if p == "triathlon" else (p,))]
    if sports:
        out["sports"] = [s for s in sports if s in ENDURANCE]
    return out


def plan_form(rt, today: date) -> dict[str, Any]:
    """The form of "make my plan": per field its options (greyed with the reason where one
    does not fit; ``needs`` says which earlier answer it depends on) and the prefill from
    the stored builder settings and races."""
    from vibesynergy.query import (
        chat_results,
        plan_builder,
        plan_custom_distance,
        plan_methods,
        race_formats,
        training_plan,
        workout_method,
    )
    from vibesynergy.query import races as own_races

    # Everything is read once per call (#417): the plan overview, the stored settings, the
    # races and the KB methods; the option state reuses them.
    overview = training_plan.overview(rt.engine, today)
    stored = plan_builder.chosen_settings(rt.settings.data_dir)
    settings = {**plan_builder.defaults(rt.engine, today, overview), **stored}
    # Fixed moments are events since #424: the ones with a workout, per date.
    settings["fixed"] = plan_builder.event_moments(rt.engine, today)
    # What the athlete stored with each race: the form shows it, he does not answer it again.
    stored_races = {r["source_id"]: r for r in own_races.rows(rt.engine, today, since=today)}
    races = [
        {
            "id": r["source_id"],
            "title": r["title"],
            "date": str(r["date"]),
            "priority": r.get("priority"),
            "sport": r.get("sport"),
        }
        for r in overview["races"]
        if str(r.get("date") or "") > today.isoformat()
    ]
    defs = plan_methods.definitions(rt.engine)
    workout = workout_method.load(rt.engine)
    switched_off = set((stored.get("equipment") or {}).get("off") or [])
    no_power = set(workout_method.ride_kit(workout)) & switched_off
    no_pool = set(workout_method.pool_kit(workout)) & switched_off
    formats = race_formats.load(rt.engine)
    judged = plan_custom_distance.read(formats, settings, strict=False)[0]
    methods = plan_methods.offered(
        rt.engine,
        judged.get("sport"),
        judged.get("distance"),
        workout,
        defs=defs,
    )
    judge = plan_builder.FormJudge(
        current=settings,
        races=[{"id": k, "sport": v.get("sport")} for k, v in stored_races.items()],
        defs=defs,
        formats=formats,
        change=lambda answers: chat_results.settings_change(answers, stored, stored_races),
    )
    # Only what the athlete set himself (``chosen``) fills the form: nothing the code picks
    # is shown as his choice; what is left open, the AI coach works out.
    own = dict(stored)
    race_ids = {r["id"] for r in races}
    goal_setting = own.get("goal") if isinstance(own.get("goal"), dict) else {}
    goal = goal_setting.get("race") if goal_setting.get("race") in race_ids else None
    no_race = bool(goal_setting.get("none"))
    days = [int(d) for d in own.get("training_days") or [] if str(d).isdigit()]
    options = {
        "goal": [
            {
                "value": r["id"],
                "name": r["title"],
                "date": r["date"],
                "priority": r.get("priority"),
                "sport": r.get("sport"),
                **race_facts(stored_races.get(r["id"]) or {}, r.get("sport")),
            }
            for r in races
        ]
        + [{"value": "none", "label": "No race: stay fit"}],
        "period": [
            {
                "value": p,
                "label": "Up to the race" if p == "race" else "{n} weeks",
                "n": None if p == "race" else int(p),
                **({"needs": {"goal": "race"}} if p == "race" else {}),
            }
            for p in PERIODS
        ],
        "sports": [{"value": s, "label": SPORT_LABELS[s]} for s in SPORTS],
        # "Nothing extra" is a choice of its own: it stands alone (#417).
        "extras": [{"value": s, "label": SPORT_LABELS[s]} for s in EXTRAS]
        + [{"value": NO_EXTRAS, "label": "Nothing extra", "alone": True}],
        "days": [{"value": str(d)} for d in range(7)],
        "hours": [_hours_option(h) for h in HOURS],
        "method": [{"value": COACH_CHOOSES, "label": "Let the AI coach choose", "coach": True}]
        + [
            {
                "value": m["id"],
                "name": m["name"],
                "sports": m["sports"],
                "no_race": bool(m["no_race"]),
                # From the KB method (#417): the hours a week it is made for and the extras
                # it leaves out, so the form greys what does not fit.
                **(
                    {"hours": list(defs[m["id"]].method["hours"])}
                    if m["id"] in defs and _span(defs[m["id"]].method.get("hours"))
                    else {}
                ),
                **(
                    {"excludes": _excluded(defs.get(m["id"]))}
                    if _excluded(defs.get(m["id"]))
                    else {}
                ),
                # Not complete in the knowledge base: never chosen, the reason shown.
                **({"incomplete": True} if m["missing"] else {}),
                # It needs power and the athlete has nothing that measures it (#256).
                **({"no_power": True} if _needs(defs.get(m["id"])) & no_power else {}),
                **({"no_pool": True} if _needs(defs.get(m["id"])) & no_pool else {}),
            }
            for m in methods
            if m["season"]
        ],
    }
    prefill: dict[str, Any] = {"request": ""}
    if goal:
        prefill["goal"] = goal
        prefill["period"] = "race"  # from the race's date
    elif no_race:
        prefill["goal"] = "none"
    sports = _sports_of(own)
    if sports and not goal:
        prefill["sports"] = sports
    extras = _extras_of(own)
    if extras:
        prefill["extras"] = extras
    if days:
        prefill["days"] = [str(d) for d in sorted(days)]
    hours = _hours_bucket(own.get("hours_max"))
    if hours:
        prefill["hours"] = hours
    if own.get("method") and any(o["value"] == own["method"] for o in options["method"]):
        prefill["method"] = own["method"]
    # The judge is the server's own: never sent to the page.
    return {"options": options, "prefill": prefill, "judge": judge, "current": settings}


def _option(form: dict[str, Any], field: str, value: Any) -> dict[str, Any] | None:
    return next((o for o in form["options"].get(field, []) if o["value"] == value), None)


FROM_RACE = "uit de wedstrijd"
FROM_SETTINGS = "uit je instellingen"
CHOSEN_NOW = "nu gekozen"


def _source(field: str, answers: dict[str, Any], form: dict[str, Any]) -> str:
    """Where an answer comes from: his stored settings (the prefill, unchanged) or chosen
    now."""
    prefill = form.get("prefill") or {}
    return (
        FROM_SETTINGS if field in prefill and prefill[field] == answers.get(field) else CHOSEN_NOW
    )


BLOCK_WORDS = {"fit": "fit te blijven", "base": "een basis te houden of op te bouwen"}


def _block(goal: Any) -> tuple[str, str] | None:
    """The block without a race the plan form asks (``plan_blocks``), with plan templates on."""
    from vibesynergy.query import plan_blocks, template_season

    return plan_blocks.answered(goal) if template_season.enabled() else None


def plan_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    """The answers of "make my plan" in words, for the AI coach, each with its source: from
    the race, from his settings, or chosen now. Only what he has or chose: the rest the
    coach works out."""
    parts: list[str] = []
    goal = answers.get("goal")
    race = _option(form, "goal", goal) if goal and goal != "none" else None
    if race:
        prio = f", {race['priority']}-wedstrijd" if race.get("priority") else ""
        parts.append(
            f"doel ({_source('goal', answers, form)}): {race['name']} op {race['date']} "
            f"(id {race['value']}{prio})"
        )
        facts = []
        if race.get("sport"):
            facts.append(f"sport {race['sport']}")
        if race.get("distance_km"):
            km = race["distance_km"]
            shown = (
                localisation.distance(km * 1000, loc, digits=2)
                if (loc := localisation.configured())
                else f"{km} km"
            )
            facts.append(f"afstand {shown}")
        if race.get("goal_time"):
            facts.append(f"doeltijd {race['goal_time']}")
        if race.get("sports"):
            facts.append("sporten " + ", ".join(SPORT_WORDS.get(x, x) for x in race["sports"]))
        if facts:
            parts.append(f"{FROM_RACE}: " + ", ".join(facts))
    elif goal == "none":
        parts.append(f"doel ({_source('goal', answers, form)}): geen wedstrijd, fit blijven")
    elif block := _block(goal):
        kind, sport = block
        parts.append(
            f"doel ({CHOSEN_NOW}): geen wedstrijd; een blok van 12 weken met een test in de "
            f"laatste week om {BLOCK_WORDS[kind]}, sport {SPORT_WORDS[sport]}"
        )
    period = answers.get("period")
    if period == "race" and race:
        parts.append(
            f"periode (uit de wedstrijddatum): vanaf volgende week tot en met {race['date']}"
        )
    elif period and period != "race":
        parts.append(
            f"periode ({_source('period', answers, form)}): {period} weken vanaf volgende week"
        )
    if answers.get("sports") and not race:
        words = ", ".join(SPORT_WORDS.get(x, x) for x in answers["sports"])
        parts.append(f"sporten ({_source('sports', answers, form)}): {words}")
    if answers.get("extras"):
        words = ", ".join(SPORT_WORDS.get(x, x) for x in answers["extras"])
        parts.append(f"erbij ({_source('extras', answers, form)}): {words}")
    if answers.get("days"):
        days = ", ".join(DAY_WORDS[int(d)] for d in answers["days"])
        parts.append(f"trainingsdagen ({_source('days', answers, form)}): {days}")
    if answers.get("hours"):
        hours = HOURS_WORDS.get(answers["hours"], answers["hours"])
        parts.append(f"tijd ({_source('hours', answers, form)}): {hours} per week")
    method = answers.get("method")
    if method == COACH_CHOOSES:
        parts.append(f"methode ({CHOSEN_NOW}): laat de coach kiezen")
    elif method:
        found = _option(form, "method", method)
        name = found["name"] if found else method
        parts.append(f"methode ({_source('method', answers, form)}): {name} (id {method})")
    details = answers.get("details") or {}
    if details.get("settings"):
        said = ("starting_point", "short_of_goal")
        rest = {k: v for k, v in details["settings"].items() if k not in said}
        if rest:
            given = json.dumps(rest, ensure_ascii=False, sort_keys=True)
            parts.append(f"schema-instellingen ({CHOSEN_NOW}, gelden bij doorvoeren): {given}")
        if point := details["settings"].get("starting_point"):
            parts.append(_start_words(point))
        if details["settings"].get("short_of_goal"):
            parts.append(
                f"het doel is nu niet haalbaar ({CHOSEN_NOW}): hij weet dat het schema het doel "
                "niet haalt en wil het toch; bouw zo ver als veilig kan en zeg dat erbij"
            )
    for sport, days in (details.get("long_days") or {}).items():
        chosen = ", ".join(DAY_WORDS[int(d)] for d in days) or "geen voorkeur"
        parts.append(f"dag van de lange training {SPORT_WORDS[sport]} ({CHOSEN_NOW}): {chosen}")
    if details.get("cleared"):
        words = ", ".join(CLEARED_WORDS[k] for k in details["cleared"])
        parts.append(f"geen eigen keuze meer ({CHOSEN_NOW}): {words}; volg de methode")
    if details.get("races"):
        prios = ", ".join(f"{k}: {v or 'geen'}" for k, v in sorted(details["races"].items()))
        parts.append(f"wedstrijdprioriteiten ({CHOSEN_NOW}): {prios}")
    return "; ".join(parts)


CLEARED_WORDS = {
    "training_days": "trainingsdagen",
    "hours_max": "hoogste aantal uren per week",
    "strength": "krachttraining",
}


def _start_words(point: dict[str, Any]) -> str:
    """The answers of the plan wizard, for the AI coach: what he said counts, and what he left
    to his recordings is not asked again either. An estimate he let stand is said to be one."""
    names = {
        "week": "gewone week {} minuten",
        "longest": "langste training van de laatste maand {} minuten",
        "quality": "hooguit {} minuten zwaar werk in één training",
        "sessions": "{} trainingen in een gewone week",
    }
    unknown = {
        "week": "gewone week",
        "longest": "langste training",
        "quality": "zwaar werk",
        "sessions": "aantal trainingen",
    }
    said = []
    for sport, answers in point.items():
        if sport not in SPORT_WORDS or not isinstance(answers, dict):
            continue
        guessed, days = answers.get("estimated") or (), answers.get("days") or {}
        words = [
            (names[k].format(f"{v:g}") if v is not None else f"{unknown[k]} weet hij niet")
            + (" (geschat uit zijn opnames, niet door hem gezegd)" if k in guessed else "")
            + (f" (gezegd op {days[k]})" if k in days else "")
            for k, v in answers.items()
            if k in names
        ]
        said.append(f"{SPORT_WORDS[sport]}: {', '.join(words)}")
    again = f"; het schema begint opnieuw op {point['again']}" if point.get("again") else ""
    return (
        f"beginpunt ({CHOSEN_NOW}, zijn eigen antwoorden tenzij er staat dat het geschat is, "
        f"vraag dit niet opnieuw; wat hier niet "
        f"staat, klopt zoals het is vastgelegd; weet hij iets niet, begin dan voorzichtig): "
        f"{'; '.join(said) or 'zoals vastgelegd'}{again}"
    )


def _plan_reasons(
    field: str, built: dict[str, Any], answers: dict[str, Any], today: date
) -> dict[str, dict[str, Any]]:
    from vibesynergy.query import plan_builder

    return plan_builder.form_reasons(field, built["options"], answers, today, built.get("judge"))


def _plan_notes(field: str, built: dict[str, Any], answers: dict[str, Any]) -> list[dict]:
    from vibesynergy.query import plan_builder

    return plan_builder.form_notes(field, built["options"], answers, built.get("current"))


def _race_weeks(form: dict[str, Any], goal: Any, today: date) -> int | None:
    """The weeks from next Monday up to and including a race's week; None without one."""
    race = _option(form, "goal", goal) if goal and goal != "none" else None
    if not race or not race.get("date"):
        return None
    monday = today + timedelta(days=7 - today.weekday())
    days = (date.fromisoformat(str(race["date"])[:10]) - monday).days
    return max(1, days // 7 + 1)


def _plan_fallback(
    field: str,
    built: dict[str, Any],
    answers: dict[str, Any],
    value: str,
    reasons: dict[str, Any],
    before: dict[str, Any],
    today: date,
) -> str | None:
    """The nearest choice that fits, after his own change made ``value`` not fit (#417): a
    method goes to "let the AI coach choose"; a period to the one of about the same length
    (up to his former race, or the weeks he had). None: left open."""
    if field == "method":
        return COACH_CHOOSES
    if field != "period":
        return None
    target = _race_weeks(built, before.get("goal"), today) if value == "race" else int(value)
    if target is None:
        return None
    now = _race_weeks(built, answers.get("goal"), today)
    fitting: list[tuple[int, str]] = []
    for option in built["options"].get("period", []):
        if option["value"] in reasons:
            continue
        weeks = now if option["value"] == "race" else int(option["value"])
        if weeks is not None:
            fitting.append((weeks, option["value"]))
    if not fitting:
        return None
    # The nearest in length; of two as near, the shorter.
    return min(fitting, key=lambda w: (abs(w[0] - target), w[0]))[1]


PLAN = Function(
    id="plan",
    title="Make my plan",
    goal=(
        "Een trainingsschema maken of opnieuw maken dat past bij het verzoek en de keuzes "
        "van de atleet, als concept dat hij doorvoert of bewaart."
    ),
    prompt="plan-chat",
    fields=PLAN_FIELDS,
    form=plan_form,
    describe=plan_describe,
    context=(
        "plan_methods",
        "plan_settings",
        "races",
        "safety",
        "training_history",
        "fitness",
        "plan_season",
    ),
    tools=PLAN_TOOLS,
    checks=("vibesynergy_plan_concept_check",),
    preview="plan_concept",
    request="Make my plan with these choices.",
    reasons=_plan_reasons,
    notes=_plan_notes,
    fallback=_plan_fallback,
    groups=PLAN_GROUPS,
    task="plan_chat",  # building a plan: "Plan in the chat"
)

# --- "Today's advice" and the morning check-in (#382) -------------------------------------

DAILY_MINUTES = ("20", "40", "60", "90", "120")
DAILY_FEELS = ("fresh", "usual", "heavy", "low")
MINUTES_LABELS = {
    "20": "20 minutes",
    "40": "40 minutes",
    "60": "1 hour",
    "90": "1.5 hours",
    "120": "2 hours or more",
}
FEEL_LABELS = {
    "fresh": "Fresh",
    "usual": "As usual",
    "heavy": "Heavy legs",
    "low": "Low on energy",
}
FEEL_WORDS = {
    "fresh": "fris",
    "usual": "zoals altijd",
    "heavy": "zware benen",
    "low": "weinig energie",
}
DAILY_FIELDS = (
    Field(
        "minutes",
        "one",
        "How much time do you have today?",
        "Your AI coach fits today's session into it.",
    ),
    Field(
        "feel",
        "one",
        "How do you feel?",
        "On top of your check-in, if anything changed.",
    ),
    Field(
        "request",
        "text",
        "Anything to add?",
        "In your own words, for example: only 40 minutes, or I would rather swim.",
    ),
)


def daily_form(rt, today: date) -> dict[str, Any]:
    """The form of the day's advice: a few presets, nothing prefilled (the check-in and the
    data already say what the AI coach can work out)."""
    return {
        "options": {
            "minutes": [{"value": m, "label": MINUTES_LABELS[m]} for m in DAILY_MINUTES],
            "feel": [{"value": f, "label": FEEL_LABELS[f]} for f in DAILY_FEELS],
        },
        "prefill": {"request": ""},
    }


def daily_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    """The answers of the day's form in words, for the AI coach."""
    parts: list[str] = []
    if answers.get("minutes"):
        parts.append(f"tijd vandaag ({CHOSEN_NOW}): {answers['minutes']} minuten")
    if answers.get("feel"):
        parts.append(f"gevoel ({CHOSEN_NOW}): {FEEL_WORDS.get(answers['feel'], answers['feel'])}")
    return "; ".join(parts)


DAILY = Function(
    id="daily",
    title="Today's advice",
    goal=(
        "Met de atleet praten over het advies van vandaag en zijn check-in: toelichten, "
        "aanpassen aan wat hij zegt (tijd, gevoel, wensen) en de sessie van vandaag zo nodig "
        "zichtbaar aanpassen, met log en ongedaan maken."
    ),
    prompt="daily-chat",
    fields=DAILY_FIELDS,
    form=daily_form,
    describe=daily_describe,
    context=("today", "recovery", "safety", "week", "plan_horizon", "day_thread", "weather"),
    tools=frozenset(),
    checks=(),
    preview="",  # the answer is the result: no card
    request="Let's talk about today's advice.",
)

# --- Change one planned session (#382) ----------------------------------------------------

SESSION_ACTIONS = {
    "move": "Move to another day",
    "swap": "Swap with another planned session",
    "skip": "Skip this session",
}
SESSION_FIELDS = (
    Field("session_id", "one", "Which session?", "Choose a session from your plan."),
    Field("action", "one", "What would you like to change?", "Your AI coach adjusts your plan."),
    Field(
        "date",
        "one",
        "Which day?",
        "Choose a coming day in your plan.",
        when=(("action", "move"),),
    ),
    Field(
        "other_session_id",
        "one",
        "Swap with which session?",
        "Choose another session from your plan.",
        when=(("action", "swap"),),
    ),
    Field("request", "text", "Anything to add?", "Optional: what would suit you better?"),
)


def session_form(rt, today: date) -> dict[str, Any]:
    """Choices from the current plan within the window the chat tools can change."""
    from vibesynergy.core.timeutil import Window
    from vibesynergy.query import horizon, plan, plan_model

    own = plan_model.leading_plan(rt.engine)
    summary = plan_model.summary(rt.engine, own) if own else None
    first, last = horizon.window(rt.settings.data_dir, today)
    days = []
    sessions = []
    if summary:
        first = max(first, date.fromisoformat(summary["start"]))
        last = min(last, date.fromisoformat(summary["end"]))
        days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
        if days:
            calendar = plan.plan(rt.engine, Window(first, last), today, include_sync_status=False)
            sessions = [
                {"value": item["session_id"], "name": item["title"], "date": item["date"]}
                for item in calendar["items"]
                if item.get("session_id")
                and item["status"] in ("today", "upcoming")
                and not item.get("done_by")
            ]
    return {
        "options": {
            "session_id": sessions,
            "action": [{"value": key, "label": label} for key, label in SESSION_ACTIONS.items()],
            "date": [{"value": day.isoformat(), "date": day.isoformat()} for day in days],
            "other_session_id": sessions,
        },
        "prefill": {"request": ""},
    }


def _session_reasons(field, built, answers, today):
    selected = _option(built, "session_id", answers.get("session_id"))
    if not selected:
        return {}
    if field == "other_session_id":
        return {selected["value"]: {"text": "Choose a different session."}}
    if field == "date":
        return {selected["date"]: {"text": "This session is already on that day."}}
    return {}


def session_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    """Keep the source date with the selected id, read afresh rather than trusted from UI."""
    parts = []
    for key, label in (("session_id", "sessie"), ("other_session_id", "ruilen met")):
        option = _option(form, key, answers.get(key))
        if option:
            parts.append(f"{label}: {option['name']} op {option['date']} (id {option['value']})")
    if answers.get("action"):
        parts.append(f"actie: {answers['action']}")
    if answers.get("date"):
        parts.append(f"doeldag: {answers['date']}")
    return "; ".join(parts)


SESSION = Function(
    id="session",
    title="Change a planned session",
    goal=(
        "Eén geplande sessie verplaatsen, ruilen of overslaan, zichtbaar met log en ongedaan maken."
    ),
    prompt="session-chat",
    fields=SESSION_FIELDS,
    form=session_form,
    describe=session_describe,
    context=("week", "plan_horizon", "plan_settings", "plan_methods", "recovery", "safety"),
    tools=frozenset(),
    checks=("vibesynergy_plan_check",),
    preview="",
    request="Let's change this planned session.",
    reasons=_session_reasons,
)

ACTIVITY_FEELS = {
    "easy": "Easy",
    "as_planned": "As planned",
    "hard": "Hard",
    "too_hard": "Too hard",
}


def activity_form(rt, today: date) -> dict[str, Any]:
    from vibesynergy.query import views

    return {
        "options": {
            "activity_id": [
                {"value": a["group_id"], "name": a["name"] or a["sport"], "date": a["local_date"]}
                for a in views.feedback_activities(rt.engine, today)
            ],
            "feel": [{"value": key, "label": label} for key, label in ACTIVITY_FEELS.items()],
        },
        "prefill": {"request": ""},
    }


def activity_describe(answers, form) -> str:
    parts = []
    activity = _option(form, "activity_id", answers.get("activity_id"))
    if activity:
        parts.append(
            f"activiteit: {activity['name']} op {activity['date']} (id {activity['value']})"
        )
    if answers.get("feel"):
        parts.append(f"inspanning: {ACTIVITY_FEELS[answers['feel']]}")
    if answers.get("observation"):
        parts.append(f"opmerking van de atleet: {answers['observation']}")
    return "; ".join(parts)


ACTIVITY = Function(
    id="activity",
    title="Feedback on an activity",
    goal="Eén uitgevoerde activiteit nabespreken en zo nodig de komende trainingen aanpassen.",
    prompt="activity-chat",
    fields=(
        Field("activity_id", "one", "Which activity?", "Choose a completed activity."),
        Field("feel", "one", "How did it feel?", "Choose what fits your effort."),
        Field(
            "observation",
            "text",
            "Anything that hurt or stood out?",
            "Optional: describe it in your own words.",
        ),
        Field("request", "text", "Anything to add?", "What would you like to discuss?"),
    ),
    form=activity_form,
    describe=activity_describe,
    context=("activity", "plan_match", "fitness", "recovery", "safety", "plan_horizon"),
    tools=frozenset(),
    checks=("vibesynergy_plan_check",),
    preview="",
    request="Talk about this activity.",
)

# --- Look back on a week (#382) -----------------------------------------------------------

WEEK_CHOICES = {"last": "Last week", "this": "This week"}
WEEK_FEELS = {
    "good": "Good",
    "ok": "Fine",
    "heavy": "Heavy",
    "off": "Off track",
}
WEEK_FEEL_WORDS = {
    "good": "goed",
    "ok": "prima",
    "heavy": "zwaar",
    "off": "uit het ritme",
}


def default_week(today: date) -> str:
    """The week a review is about: last week on Monday and Tuesday, else this week."""
    return "last" if today.weekday() <= 1 else "this"


def week_monday(choice: Any, today: date) -> date:
    """The Monday of the chosen week (``this`` or ``last``; anything else: the default)."""
    chosen = choice if choice in WEEK_CHOICES else default_week(today)
    monday = today - timedelta(days=today.weekday())
    return monday - timedelta(days=7) if chosen == "last" else monday


def week_form(rt, today: date) -> dict[str, Any]:
    return {
        "options": {
            "week": [
                {
                    "value": key,
                    "label": label,
                    "monday": week_monday(key, today).isoformat(),
                }
                for key, label in WEEK_CHOICES.items()
            ],
            "feel": [{"value": key, "label": label} for key, label in WEEK_FEELS.items()],
        },
        "prefill": {"week": default_week(today), "request": ""},
    }


def week_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    parts = []
    week = _option(form, "week", answers.get("week"))
    if week:
        parts.append(f"week: {week['label'].lower()}, vanaf maandag {week['monday']}")
    if answers.get("feel"):
        parts.append(f"gevoel van de week: {WEEK_FEEL_WORDS[answers['feel']]}")
    if answers.get("next_week"):
        parts.append(f"wens voor volgende week: {answers['next_week']}")
    return "; ".join(parts)


WEEK = Function(
    id="week",
    title="Review the week",
    goal=(
        "Met de atleet terugkijken op één week: kort wat het betekent en wat er nu verstandig "
        "is, en de komende dagen zo nodig zichtbaar aanpassen, met log en ongedaan maken."
    ),
    prompt="week-chat",
    fields=(
        Field("week", "one", "Which week?", "Choose the week to look back on."),
        Field("feel", "one", "How did the week feel?", "Choose what fits."),
        Field(
            "next_week",
            "text",
            "Anything to change for next week?",
            "Optional: describe it in your own words.",
        ),
        Field("request", "text", "Anything to add?", "What would you like to discuss?"),
    ),
    form=week_form,
    describe=week_describe,
    context=("week", "plan_next_week", "recovery", "safety", "plan_horizon"),
    tools=frozenset(),
    checks=("vibesynergy_plan_check",),
    preview="",
    request="Let's review the week.",
)

# --- Plan a threshold test (#382) ---------------------------------------------------------

# The tests the system knows (``query.threshold_tests.TEMPLATES``): the sport each belongs to.
THRESHOLD_TESTS = {
    "ftp": ("bike", "Cycling: FTP test", "FTP-test op de fiets"),
    "run": ("run", "Running: threshold test", "drempeltest hardlopen"),
    "css": ("swim", "Swimming: CSS test", "CSS-test zwemmen"),
}
THRESHOLD_WHEN = {"suggest": "Suggest a good day", "date": "On a day I choose"}
THRESHOLD_DATA_DAYS = 90
THRESHOLD_FIELDS = (
    Field(
        "test",
        "one",
        "Which test?",
        "Leave it open and your AI coach picks the one that is most due.",
    ),
    Field("when", "one", "When?", "Your AI coach can suggest a good day."),
    Field(
        "date",
        "one",
        "Which day?",
        "Choose a coming day in your plan.",
        when=(("when", "date"),),
    ),
    Field("request", "text", "Anything to add?", "Optional: anything the test should fit around."),
)


def threshold_form(rt, today: date) -> dict[str, Any]:
    """The tests the system knows, the sports with recent training, and the coming days of the
    plan horizon."""
    from vibesynergy.query import horizon, thresholds

    first, last = horizon.window(rt.settings.data_dir, today)
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    have = thresholds.recent_sports(rt.engine, today, THRESHOLD_DATA_DAYS)
    return {
        "options": {
            "test": [
                {"value": key, "label": label, "sport": sport, "has_data": sport in have}
                for key, (sport, label, _words) in THRESHOLD_TESTS.items()
            ],
            "when": [{"value": key, "label": label} for key, label in THRESHOLD_WHEN.items()],
            "date": [{"value": d.isoformat(), "date": d.isoformat()} for d in days],
        },
        "prefill": {"when": "suggest", "request": ""},
    }


def _threshold_reasons(field, built, answers, today):
    """A test of a sport without recent training stays visible, greyed with its reason."""
    if field != "test":
        return {}
    return {
        o["value"]: {"text": "No training in this sport in the last 90 days."}
        for o in built["options"]["test"]
        if not o["has_data"]
    }


def threshold_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    parts = []
    if answers.get("test"):
        parts.append(f"test: {THRESHOLD_TESTS[answers['test']][2]}")
    if answers.get("when") == "date" and answers.get("date"):
        parts.append(f"op: {answers['date']}")
    elif answers.get("when") == "suggest":
        parts.append("wanneer: stel een goede dag voor")
    return "; ".join(parts)


THRESHOLD = Function(
    id="threshold",
    title="Plan a threshold test",
    goal=(
        "Met de atleet een drempeltest plannen of opnieuw plannen: een geschikte dag kiezen, de "
        "test als geplande sessie zetten met rustige dagen eromheen, zichtbaar met log en "
        "ongedaan maken."
    ),
    prompt="threshold-chat",
    fields=THRESHOLD_FIELDS,
    form=threshold_form,
    describe=threshold_describe,
    context=(
        "thresholds",
        "training_history",
        "recovery",
        "safety",
        "plan_horizon",
        "plan_next_week",
        "plan_methods",
    ),
    tools=frozenset(),
    checks=("vibesynergy_plan_check",),
    preview="",
    request="Let's plan a threshold test.",
    reasons=_threshold_reasons,
)

# --- Talk about a diary note (#382) -----------------------------------------------------------

DIARY_WANTS = {
    "advice": "Just advice",
    "adjust": "Adjust the coming days",
    "none": "Nothing to change",
}
DIARY_WANT_WORDS = {
    "advice": "alleen advies",
    "adjust": "pas de komende dagen aan als dat verstandig is",
    "none": "er hoeft niets te veranderen; denk mee",
}
DIARY_NOTE_DAYS = 60  # the notes the form offers (the portal's button follows the same span)
DIARY_NOTE_LIMIT = 100


def diary_form(rt, today: date) -> dict[str, Any]:
    from vibesynergy.core.timeutil import Window
    from vibesynergy.query import journal

    found = journal.notes(rt.engine, Window(today - timedelta(days=DIARY_NOTE_DAYS), today))
    found.sort(key=lambda n: (n["start_date"], n["created_at"]), reverse=True)
    return {
        "options": {
            "note_id": [
                {
                    "value": n["id"],
                    "name": " ".join(n["text"].split())[:60],
                    "date": n["start_date"],
                }
                for n in found[:DIARY_NOTE_LIMIT]
            ],
            "want": [{"value": key, "label": label} for key, label in DIARY_WANTS.items()],
        },
        "prefill": {"request": ""},
    }


def diary_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    parts = []
    note = _option(form, "note_id", answers.get("note_id"))
    if note:
        parts.append(f"dagboeknotitie van {note['date']} (id {note['value']})")
    if answers.get("want"):
        parts.append(f"wens: {DIARY_WANT_WORDS[answers['want']]}")
    return "; ".join(parts)


DIARY = Function(
    id="diary",
    title="Talk about a diary note",
    goal=(
        "Een dagboeknotitie van de atleet bespreken: wat die voor de training betekent en of de "
        "komende dagen anders moeten, met zichtbare aanpassingen, log en ongedaan maken."
    ),
    prompt="diary-chat",
    fields=(
        Field("note_id", "one", "Which note?", "Choose a diary note."),
        Field("want", "one", "What should happen?", "Choose what fits."),
        Field("request", "text", "Anything to add?", "What would you like to discuss?"),
    ),
    form=diary_form,
    describe=diary_describe,
    context=("diary", "recovery", "plan_horizon", "safety"),
    tools=frozenset(),
    checks=("vibesynergy_plan_check",),
    preview="",
    request="Let's talk about this diary note.",
)

# --- Adjust the plan to a race change (#382) -------------------------------------------------

RACE_CHANGES = {
    "new": "A new race",
    "moved": "The date moved",
    "priority": "The priority changed",
    "dropped": "The race is dropped",
    "other": "Something else",
}
RACE_CHANGE_WORDS = {
    "new": "een nieuwe wedstrijd",
    "moved": "de datum is verschoven",
    "priority": "de prioriteit is veranderd",
    "dropped": "de wedstrijd vervalt",
    "other": "iets anders; lees zijn woorden",
}
RACE_LIMIT = 100


def race_form(rt, today: date) -> dict[str, Any]:
    """The coming races and one-off events of the calendar, and what may have changed."""
    from vibesynergy.query import race_events

    found = [
        i
        for i in race_events.listing(rt.engine, since=today, today=today)
        if not i.get("occurrences") and not i.get("series_id")
    ]
    return {
        "options": {
            "race_id": [
                {"value": i["id"], "name": i["name"], "date": i["date"]} for i in found[:RACE_LIMIT]
            ],
            "change": [{"value": key, "label": label} for key, label in RACE_CHANGES.items()],
        },
        "prefill": {"request": ""},
    }


def race_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    parts = []
    race = _option(form, "race_id", answers.get("race_id"))
    if race:
        parts.append(
            f"wedstrijd of evenement: {race['name']} op {race['date']} (id {race['value']})"
        )
    if answers.get("change"):
        parts.append(f"wat is er veranderd: {RACE_CHANGE_WORDS[answers['change']]}")
    return "; ".join(parts)


RACE = Function(
    id="race",
    title="Adjust the plan to a race change",
    goal=(
        "Het plan aanpassen aan een verandering in een wedstrijd of evenement (nieuw, verschoven, "
        "andere prioriteit of vervallen): advies eerst, de komende dagen zichtbaar bijgesteld "
        "met log en ongedaan maken."
    ),
    prompt="race-chat",
    fields=(
        Field("race_id", "one", "Which race or event?", "Choose a race or event."),
        Field("change", "one", "What changed?", "Choose what fits."),
        Field("request", "text", "Anything to add?", "What would you like to discuss?"),
    ),
    form=race_form,
    describe=race_describe,
    context=(
        "race_change",
        "races",
        "plan_horizon",
        "plan_next_week",
        "training_history",
        "recovery",
        "safety",
        "plan_methods",
    ),
    tools=frozenset(),
    checks=("vibesynergy_plan_check",),
    preview="",
    request="Let's adjust my plan to this race change.",
)

# --- Make or adjust a workout of the library (#443) ---------------------------------------

WORKOUT_CHANGES = {"shorter": "Shorter", "easier": "Easier", "other_sport": "Another sport"}
WORKOUT_CHANGE_WORDS = {"shorter": "korter", "easier": "lichter", "other_sport": "andere sport"}


def workout_form(rt, today: date) -> dict[str, Any]:
    """The workouts of Training → Workouts to start from, and a few ready wishes."""
    from vibesynergy.query import own_workouts, workout_method

    found = own_workouts.library(rt.engine, "nl", workout_method.load(rt.engine))
    return {
        "options": {
            "workout_id": [{"value": w["id"], "name": w["name"]} for w in found["workouts"]],
            "change": [{"value": key, "label": label} for key, label in WORKOUT_CHANGES.items()],
        },
        "prefill": {"request": ""},
    }


def workout_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    parts = []
    workout = _option(form, "workout_id", answers.get("workout_id"))
    if workout:
        parts.append(f"workout uit de bibliotheek: {workout['name']} (id {workout['value']})")
    if answers.get("change"):
        parts.append(f"wens: {WORKOUT_CHANGE_WORDS[answers['change']]}")
    return "; ".join(parts)


WORKOUT = Function(
    id="workout",
    title="Make or adjust a workout",
    goal=(
        "Op verzoek van de atleet een eigen workout voor de bibliotheek maken of aanpassen, "
        "met log en ongedaan maken."
    ),
    prompt="workout-chat",
    fields=(
        Field("workout_id", "one", "Which workout?", "Choose one to start from, or none."),
        Field("change", "one", "What should change?", "Choose what fits."),
        Field("request", "text", "Anything to add?", "Describe the workout you want."),
    ),
    form=workout_form,
    describe=workout_describe,
    context=("safety", "recovery", "week"),
    tools=frozenset(),
    checks=(),
    preview="",
    request="Make me a workout.",
)

# --- Name and public text of an activity (#665) -------------------------------------------

# The keys of the tone choice; what each asks of the writing is in the prompt article.
TEXT_TONES = {"short": "Short", "factual": "Factual", "upbeat": "Upbeat"}
TEXT_TONE_WORDS = {"short": "kort", "factual": "zakelijk", "upbeat": "opgewekt"}
TEXT_DAYS = 90  # the activities the form offers (the activity page's button follows it)
TEXT_LIMIT_ACTIVITIES = 100
TEXT_UNPUBLISHED_LOOK = 10  # how far back the default looks for one not yet published


def texts_form(rt, today: date) -> dict[str, Any]:
    """The recent activities and the tones; the default is the latest one not yet
    published."""
    from vibesynergy.query import views, workout_page

    since = (today - timedelta(days=TEXT_DAYS - 1)).isoformat()
    found = [
        a
        for a in views.feedback_activities(rt.engine, today, own_only=False)
        if str(a["local_date"]) >= since
    ][:TEXT_LIMIT_ACTIVITIES]
    prefill: dict[str, Any] = {"request": ""}
    for a in found[:TEXT_UNPUBLISHED_LOOK]:
        if workout_page.publish_state(rt, a["group_id"])["state"] not in ("published", "busy"):
            prefill["activity_id"] = a["group_id"]
            break
    return {
        "options": {
            "activity_id": [
                {"value": a["group_id"], "name": a["name"] or a["sport"], "date": a["local_date"]}
                for a in found
            ],
            "tone": [{"value": key, "label": label} for key, label in TEXT_TONES.items()],
        },
        "prefill": prefill,
    }


def texts_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    parts = []
    activity = _option(form, "activity_id", answers.get("activity_id"))
    if activity:
        parts.append(
            f"activiteit: {activity['name']} op {activity['date']} (id {activity['value']})"
        )
    if answers.get("tone"):
        parts.append(f"toon: {TEXT_TONE_WORDS[answers['tone']]}")
    return "; ".join(parts)


TEXTS = Function(
    id="texts",
    title="Texts",
    goal=(
        "Met de atleet de naam en de publieke tekst van één activiteit maken of bijschaven, "
        "met geschiedenis en ongedaan maken; publiceren doet hij zelf."
    ),
    prompt="texts-chat",
    fields=(
        Field("activity_id", "one", "Which activity?", "Choose a completed activity."),
        Field("tone", "one", "Which tone?", "Choose what fits."),
        Field(
            "request",
            "text",
            "Anything to add?",
            "In your own words, for example: mention the headwind.",
        ),
    ),
    form=texts_form,
    describe=texts_describe,
    context=("activity", "safety"),
    tools=frozenset(
        {
            "vibesynergy_activity_texts",
            "vibesynergy_activity_set_texts",
            "vibesynergy_activity_restore_text",
            "vibesynergy_activity_publication_preview",
        }
    ),
    checks=(),
    preview="activity_texts",
    request="Write a name and public text for this activity.",
)

FUNCTIONS: dict[str, Function] = {
    f.id: f for f in (PLAN, DAILY, SESSION, ACTIVITY, WEEK, THRESHOLD, DIARY, RACE, WORKOUT, TEXTS)
}


class FormError(ValueError):
    """The form's answers cannot be taken; plain English. ``cleared``: the choices that do
    not fit, each with its label and reason, for the page to name them."""

    def __init__(self, message: str, cleared: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.cleared = cleared or []


def get(function_id: Any) -> Function:
    found = FUNCTIONS.get(str(function_id or ""))
    if found is None:
        raise FormError(f"There is no function {function_id!r}.")
    return found


def form(rt, function_id: str, today: date) -> dict[str, Any]:
    """The form as the portal draws it: the function, its fields with their options, and
    the prefill."""
    fn = get(function_id)
    built = fn.form(rt, today)
    return {
        "function": {"id": fn.id, "title": fn.title},
        "fields": [
            {
                "id": f.id,
                "kind": f.kind,
                "label": f.label,
                "hint": f.hint,
                "min": f.min,
                "when": dict(f.when),
                "group": f.group,
                "options": built["options"].get(f.id, []),
            }
            for f in fn.fields
        ],
        "groups": [{"id": k, "title": v} for k, v in fn.groups],
        "prefill": built["prefill"],
        # The option state of the prefill (#417): what is greyed and why, and a stored
        # choice that no longer fits, cleared with its reason.
        "fit": fit(fn, built, built["prefill"], today),
    }


def _asked(f: Field, answers: dict[str, Any]) -> bool:
    return all(answers.get(key) == value for key, value in f.when)


def fit(
    fn: Function,
    built: dict[str, Any],
    answers: Any,
    today: date,
    before: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The option state of the whole form for these answers (#417), one call for every field:
    per field whether it is asked, per option that does not fit why (``states``), the answers
    that stand (``answers``) and the ones cleared because an earlier answer changed what fits
    (``cleared``: ``{"field", "value", "reason"}``). Field by field in the form's order: an
    option is weighed against the answers before it, so an answer never greys an earlier
    field, and a later answer that no longer fits is cleared. On opening the form that is all:
    the saved choice shows as not chosen, greyed with its reason. After his own change
    (``before``: the answers the form showed before it), a single choice that no longer fits
    moves to the nearest one that does (``fn.fallback``; ``fallbacks``: ``{"field", "from",
    "to", "reason"}``, ``to`` None: left open), so the form says it in one line by that
    field."""
    given = answers if isinstance(answers, dict) else {}
    options = built["options"]
    kept: dict[str, Any] = {}
    asked: dict[str, bool] = {}
    states: dict[str, dict[str, dict[str, Any]]] = {}
    cleared: list[dict[str, Any]] = []
    fallbacks: list[dict[str, Any]] = []
    notes: dict[str, list[dict[str, Any]]] = {}

    def gone(field: Field, value: str, reason: dict[str, Any]) -> None:
        option = next((o for o in options.get(field.id, []) if o["value"] == value), {})
        label = option.get("name") or option.get("label") or value
        cleared.append({"field": field.id, "value": value, "label": label, "reason": reason})

    for f in fn.fields:
        asked[f.id] = _asked(f, kept)
        if f.kind in ("text", "settings"):
            if f.id in given:
                kept[f.id] = given[f.id]
            continue
        reasons = fn.reasons(f.id, built, kept, today) if fn.reasons else {}
        states[f.id] = reasons
        if asked[f.id] and f.id in given and given[f.id] not in (None, "", []):
            raw = given[f.id]
            if f.kind == "many":
                picked = [str(v) for v in raw] if isinstance(raw, list) else []
                for value in picked:
                    if value in reasons:
                        gone(f, value, reasons[value])
                kept[f.id] = [v for v in picked if v not in reasons]
            elif str(raw) in reasons:
                gone(f, str(raw), reasons[str(raw)])
                if before is not None and fn.fallback is not None:
                    to = fn.fallback(f.id, built, kept, str(raw), reasons, before, today)
                    if to is not None and to not in reasons:
                        kept[f.id] = to
                    fallbacks.append(
                        {
                            "field": f.id,
                            "from": str(raw),
                            "to": kept.get(f.id),
                            "reason": reasons[str(raw)],
                        }
                    )
            else:
                kept[f.id] = str(raw)
        lines = fn.notes(f.id, built, kept) if fn.notes else []
        if lines:
            notes[f.id] = lines
    return {
        "asked": asked,
        "states": states,
        "notes": notes,
        "answers": kept,
        "cleared": cleared,
        "fallbacks": fallbacks,
    }


def clean_answers(
    fn: Function, answers: Any, built: dict[str, Any], today: date | None = None
) -> dict[str, Any]:
    """The answers as given, kept only where they are one of the field's options (the free
    text: at most ``TEXT_LIMIT`` characters). A field left out stays out: the coach works it
    out. A ``many`` field with fewer than its ``min`` is refused. With ``today``, a choice
    the form greys with these answers (``fit``) is refused too, as the form never lets it be
    chosen (#417)."""
    if not isinstance(answers, dict):
        raise FormError("The answers are an object.")
    out: dict[str, Any] = {}
    for f in fn.fields:
        if f.id not in answers or answers[f.id] in (None, ""):
            continue
        raw = answers[f.id]
        values = {o["value"] for o in built["options"].get(f.id, [])}
        if f.kind == "settings":
            found = clean_details(raw)
            if found:
                out[f.id] = found
            continue
        if f.kind == "text":
            text = " ".join(str(raw).split())
            if len(text) > TEXT_LIMIT:
                raise FormError(f"Keep {f.label.lower()} within {TEXT_LIMIT} characters.")
            if text:
                out[f.id] = text
        elif f.kind == "many":
            picked = [str(v) for v in raw] if isinstance(raw, list) else []
            kept = [v for v in dict.fromkeys(picked) if v in values]
            alone = {o["value"] for o in built["options"].get(f.id, []) if o.get("alone")}
            if len(kept) > 1:  # a choice that stands alone ("nothing extra") goes with others
                kept = [v for v in kept if v not in alone]
            if not kept:
                continue  # left open: the coach works it out
            if len(kept) < f.min:
                raise FormError(f"{f.label} Pick at least {f.min}.")
            out[f.id] = kept
        elif str(raw) in values or (f.id == "goal" and _block(raw)):
            out[f.id] = str(raw)
        elif f.id == "activity_id":
            raise FormError("Choose a completed activity.")
        elif f.id == "note_id":
            raise FormError("Choose a diary note.")
        elif f.id == "race_id":
            raise FormError("Choose a race or event.")
    for f in fn.fields:
        for key, value in f.when:
            if key in out and out[key] != value:
                out.pop(f.id, None)  # not asked with this answer: it follows from it
    settings = (out.get("details") or {}).get("settings") or {}
    if "distance" in settings:
        goals = {o["value"]: o for o in built["options"].get("goal", [])}
        if not is_ride_kind(goals.get(out.get("goal")), settings["distance"]):
            raise FormError("Only a cycling race has a kind of race to choose.")
    if today is not None:
        found = fit(fn, built, out, today)["cleared"]
        if found:
            raise FormError(
                "These choices do not fit together: "
                + "; ".join(f"{c['label']} ({c['reason']['text']})" for c in found),
                found,
            )
    elif out.get("period") == "race" and (
        out.get("goal") in (None, "none") or _block(out.get("goal"))
    ):
        out.pop("period")  # "up to the race" without one: the coach works the period out
    return out


# The builder settings the plan form's settings groups send (#433); the rest are its choices.
DETAIL_KEYS = (
    "tests",
    "recent",
    "calm_start",
    "rhythm",
    "taper_weeks",
    "preferences",
    "block_sports",
    "sport_methods",
    "equipment",
)
# What the plan form with the wizard (#1189) sends besides, while plan templates are on.
# ``distance``: the kind of race, where the race itself does not say it (a ride).
WIZARD_KEYS = ("builder", "starting_point", "hours_max", "strength", "short_of_goal", "distance")


def is_ride_kind(race: dict[str, Any] | None, distance: Any) -> bool:
    """Whether ``distance`` is a kind of race this race can be: it is a ride."""
    from vibesynergy.query import plan_builder

    kinds = [d for d in plan_builder.SPORTS["ride"]["distances"] if d != "custom"]
    return bool(race) and (race or {}).get("sport") == "ride" and distance in kinds


# Next to those: ``long_days``, per sport the days of the long session he changed (his other day
# preferences stay as they are when it is saved), and ``cleared``, the settings he took back.
WIZARD_DETAILS = ("long_days", "cleared")
PRIORITIES = ("A", "B", "C", "")


def detail_keys() -> tuple[str, ...]:
    from vibesynergy.query import template_season

    return (*DETAIL_KEYS, *WIZARD_KEYS) if template_season.enabled() else DETAIL_KEYS


def clean_details(raw: Any) -> dict[str, Any]:
    """The plan settings sent with the form, checked as the builder checks them
    (``plan_builder.validate``): ``settings`` with only ``DETAIL_KEYS``, and ``races``, a race
    priority by race id. Anything else is refused."""
    from vibesynergy.query import plan_builder, template_season

    more = WIZARD_DETAILS if template_season.enabled() else ()
    if not isinstance(raw, dict) or set(raw) - {"settings", "races", *more}:
        raise FormError("The plan settings are an object with settings and races.")
    settings = raw.get("settings") or {}
    races = raw.get("races") or {}
    if not isinstance(settings, dict) or set(settings) - set(detail_keys()):
        raise FormError("These plan settings are not part of the form.")
    if not isinstance(races, dict) or any(
        not isinstance(k, str) or v not in PRIORITIES for k, v in races.items()
    ):
        raise FormError("A race priority is A, B, C or none.")
    try:
        checked = plan_builder.validate(settings)
    except ValueError as exc:
        raise FormError(f"These plan settings cannot be taken: {exc}") from exc
    out: dict[str, Any] = {}
    if checked:
        out["settings"] = checked
    if races:
        out["races"] = dict(races)
    return out | _wizard_details(raw)


def _wizard_details(raw: dict[str, Any]) -> dict[str, Any]:
    from vibesynergy.query import plan_builder, plan_preferences

    long_days, cleared = raw.get("long_days") or {}, raw.get("cleared") or []
    if not isinstance(long_days, dict) or set(long_days) - {"run", "ride"}:
        raise FormError("The days of the long session go per sport: run or ride.")
    if not isinstance(cleared, list) or not all(k in plan_builder.CLEARED for k in cleared):
        raise FormError("These plan settings are not part of the form.")
    try:
        plan_preferences.validate({f"long_{s}_days": days for s, days in long_days.items()})
    except ValueError as exc:
        raise FormError(f"These plan settings cannot be taken: {exc}") from exc
    out: dict[str, Any] = {}
    if long_days:
        out["long_days"] = {s: list(days) for s, days in long_days.items()}
    if cleared:
        out["cleared"] = list(cleared)
    return out


def request_text(fn: Function, answers: dict[str, Any]) -> str:
    """The message the form sends: the athlete's own words, else the function's line."""
    return str(answers.get("request") or "").strip() or fn.request


def describe(rt, function_id: str, answers: dict[str, Any], today: date) -> str:
    """The answers of a form in words, for the AI coach."""
    fn = get(function_id)
    try:
        built = fn.form(rt, today)
    except Exception:  # the words fall back to the stored values
        built = {"options": {}, "prefill": {}}
    return fn.describe(answers, built)
