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

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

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
    preview: str  # how the result is shown in the chat: "plan_concept"
    request: str  # the message when the athlete sends the form without words (English)
    # The task whose model its turns run on when the athlete started it (#421): "chat", or
    # "plan_chat" ("Plan in the chat") from its first turn.
    task: str = "chat"


# --- "Make my plan" ------------------------------------------------------------------------

PLAN_TOOLS = frozenset(
    {
        "vibesynergy_plan_concept_open",
        "vibesynergy_plan_concept_write",
        "vibesynergy_plan_concept_discard",
    }
)
PERIODS = ("race", "4", "8", "12", "16", "24")
SPORTS = ("run", "ride", "swim", "strength", "mobility")
ENDURANCE = ("run", "ride", "swim")
HOURS = ("4", "6", "8", "10", "12", "13")  # up to that many hours a week; 13: more than 12
COACH_CHOOSES = "coach"
DAY_WORDS = ("ma", "di", "wo", "do", "vr", "za", "zo")
SPORT_WORDS = {
    "run": "lopen",
    "ride": "fietsen",
    "swim": "zwemmen",
    "strength": "kracht",
    "mobility": "mobiliteit en core",
}
# What the athlete reads (English; the portal translates it).
SPORT_LABELS = {
    "run": "Running",
    "ride": "Cycling",
    "swim": "Swimming",
    "strength": "Strength",
    "mobility": "Mobility & core",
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

PLAN_FIELDS = (
    Field("goal", "one", "What are you training for?", "A race from your season, or none."),
    Field(
        "period",
        "one",
        "For how long?",
        "From next week. Up to the race includes the taper and the race week.",
    ),
    # Asked only without a race: with a race, the sports follow from it.
    Field(
        "sports",
        "many",
        "Which sports do you want to stay fit in?",
        "One or more.",
        min=1,
        when=(("goal", "none"),),
    ),
    Field("days", "many", "On which days do you train?", "The other days are rest days.", min=2),
    Field("hours", "one", "How much time a week, roughly?", "Your AI coach builds up to it."),
    Field(
        "method",
        "one",
        "Which training method?",
        "Your AI coach can choose the one that fits you best.",
    ),
    Field(
        "request",
        "text",
        "Anything else?",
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
    """The sports in the athlete's own builder settings (only the keys he set)."""
    out: list[str] = []
    if "sport" in settings:
        sport = settings["sport"]
        out = list(ENDURANCE) if sport == "triathlon" else [sport] if sport in ENDURANCE else []
    if settings.get("strength"):
        out.append("strength")
    for key in ("mobility", "core"):
        found = settings.get(key)
        if isinstance(found, dict) and found.get("on") and "mobility" not in out:
            out.append("mobility")
    return out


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
    from vibesynergy.query import plan_builder, plan_methods, workout_method
    from vibesynergy.query import races as own_races

    found = plan_builder.settings(rt.engine, rt.settings.data_dir, today)
    # What the athlete stored with each race: the form shows it, he does not answer it again.
    stored_races = {r["source_id"]: r for r in own_races.rows(rt.engine, today, since=today)}
    settings = found["settings"]
    races = [r for r in found["races"] if str(r.get("date") or "") > today.isoformat()]
    methods = plan_methods.offered(
        rt.engine,
        settings.get("sport"),
        settings.get("distance"),
        workout_method.load(rt.engine),
    )
    # Only what the athlete set himself (``chosen``) fills the form: nothing the code picks
    # is shown as his choice; what is left open, the AI coach works out.
    chosen = set(found.get("chosen") or [])
    own = {k: v for k, v in settings.items() if k in chosen}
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
        "days": [{"value": str(d)} for d in range(7)],
        "hours": [{"value": h, "label": HOURS_LABELS[h]} for h in HOURS],
        "method": [{"value": COACH_CHOOSES, "label": "Let the AI coach choose"}]
        + [
            {
                "value": m["id"],
                "name": m["name"],
                "sports": m["sports"],
                "no_race": bool(m["no_race"]),
                # Not complete in the knowledge base: never chosen, the reason shown.
                **({"incomplete": True} if m["missing"] else {}),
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
    if days:
        prefill["days"] = [str(d) for d in sorted(days)]
    hours = _hours_bucket(own.get("hours_max"))
    if hours:
        prefill["hours"] = hours
    if own.get("method") and any(o["value"] == own["method"] for o in options["method"]):
        prefill["method"] = own["method"]
    return {"options": options, "prefill": prefill}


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
            facts.append(f"afstand {race['distance_km']} km")
        if race.get("goal_time"):
            facts.append(f"doeltijd {race['goal_time']}")
        if race.get("sports"):
            facts.append("sporten " + ", ".join(SPORT_WORDS.get(x, x) for x in race["sports"]))
        if facts:
            parts.append(f"{FROM_RACE}: " + ", ".join(facts))
    elif goal == "none":
        parts.append(f"doel ({_source('goal', answers, form)}): geen wedstrijd, fit blijven")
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
    return "; ".join(parts)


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
    task="plan_chat",  # building a plan: "Plan in the chat"
)

FUNCTIONS: dict[str, Function] = {f.id: f for f in (PLAN,)}


class FormError(ValueError):
    """The form's answers cannot be taken; plain English."""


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
                "options": built["options"].get(f.id, []),
            }
            for f in fn.fields
        ],
        "prefill": built["prefill"],
    }


def clean_answers(fn: Function, answers: Any, built: dict[str, Any]) -> dict[str, Any]:
    """The answers as given, kept only where they are one of the field's options (the free
    text: at most ``TEXT_LIMIT`` characters). A field left out stays out: the coach works it
    out. A ``many`` field with fewer than its ``min`` is refused."""
    if not isinstance(answers, dict):
        raise FormError("The answers are an object.")
    out: dict[str, Any] = {}
    for f in fn.fields:
        if f.id not in answers or answers[f.id] in (None, ""):
            continue
        raw = answers[f.id]
        values = {o["value"] for o in built["options"].get(f.id, [])}
        if f.kind == "text":
            text = " ".join(str(raw).split())
            if len(text) > TEXT_LIMIT:
                raise FormError(f"Keep {f.label.lower()} within {TEXT_LIMIT} characters.")
            if text:
                out[f.id] = text
        elif f.kind == "many":
            picked = [str(v) for v in raw] if isinstance(raw, list) else []
            kept = [v for v in dict.fromkeys(picked) if v in values]
            if not kept:
                continue  # left open: the coach works it out
            if len(kept) < f.min:
                raise FormError(f"{f.label} Pick at least {f.min}.")
            out[f.id] = kept
        elif str(raw) in values:
            out[f.id] = str(raw)
    for f in fn.fields:
        for key, value in f.when:
            if key in out and out[key] != value:
                out.pop(f.id, None)  # not asked with this answer: it follows from it
    if out.get("period") == "race" and out.get("goal") in (None, "none"):
        out.pop("period")  # "up to the race" without one: the coach works the period out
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
