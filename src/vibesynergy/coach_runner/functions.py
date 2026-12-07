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
function's tools, its prompt and its context, and higher ceilings
(``settings.DEFAULT_CHAT_FUNCTION_*``). It ends when the athlete applies or keeps the result,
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
    translated by the portal; the options come from the form builder."""

    id: str
    kind: str
    label: str
    hint: str
    min: int = 0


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
    Field("sports", "many", "Which sports belong in it?", "Pick at least one.", min=1),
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


def _hours_bucket(value: Any) -> str:
    try:
        hours = float(value)
    except (TypeError, ValueError):
        return "8"
    return next((h for h in HOURS if hours <= float(h)), "13")


def _sports_of(settings: dict[str, Any]) -> list[str]:
    sport = settings.get("sport")
    out = list(ENDURANCE) if sport == "triathlon" else [sport] if sport in ENDURANCE else []
    if settings.get("strength"):
        out.append("strength")
    for key in ("mobility", "core"):
        found = settings.get(key)
        if isinstance(found, dict) and found.get("on") and "mobility" not in out:
            out.append("mobility")
    return out or ["run"]


def plan_form(rt, today: date) -> dict[str, Any]:
    """The form of "make my plan": per field its options (greyed with the reason where one
    does not fit; ``needs`` says which earlier answer it depends on) and the prefill from
    the stored builder settings and races."""
    from vibesynergy.query import plan_builder, plan_methods, workout_method

    found = plan_builder.settings(rt.engine, rt.settings.data_dir, today)
    settings = found["settings"]
    races = [r for r in found["races"] if str(r.get("date") or "") > today.isoformat()]
    methods = plan_methods.offered(
        rt.engine,
        settings.get("sport"),
        settings.get("distance"),
        workout_method.load(rt.engine),
    )
    goal = (settings.get("goal") or {}).get("race")
    race_ids = {r["id"] for r in races}
    if goal not in race_ids:
        goal = next((r["id"] for r in races if r.get("priority") == "A"), None)
    days = [int(d) for d in settings.get("training_days") or [] if str(d).isdigit()]
    chosen = set(found.get("chosen") or [])
    options = {
        "goal": [
            {
                "value": r["id"],
                "name": r["title"],
                "date": r["date"],
                "priority": r.get("priority"),
                "sport": r.get("sport"),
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
    prefill = {
        "goal": goal or "none",
        "period": "race" if goal else "12",
        "sports": _sports_of(settings),
        "days": [str(d) for d in sorted(days)] or [str(d) for d in range(7)],
        "hours": _hours_bucket(settings.get("hours_max")),
        "method": settings.get("method")
        if "method" in chosen
        and any(o["value"] == settings.get("method") for o in options["method"])
        else COACH_CHOOSES,
        "request": "",
    }
    return {"options": options, "prefill": prefill}


def _option(form: dict[str, Any], field: str, value: Any) -> dict[str, Any] | None:
    return next((o for o in form["options"].get(field, []) if o["value"] == value), None)


def plan_describe(answers: dict[str, Any], form: dict[str, Any]) -> str:
    """The answers of "make my plan" in words, for the AI coach."""
    parts: list[str] = []
    goal = answers.get("goal")
    race = _option(form, "goal", goal) if goal and goal != "none" else None
    if race:
        prio = f", {race['priority']}-wedstrijd" if race.get("priority") else ""
        parts.append(f"doel: {race['name']} op {race['date']} (id {race['value']}{prio})")
    elif goal == "none":
        parts.append("doel: geen wedstrijd, fit blijven")
    period = answers.get("period")
    if period == "race":
        parts.append("periode: vanaf volgende week tot en met de wedstrijd")
    elif period:
        parts.append(f"periode: {period} weken vanaf volgende week")
    if answers.get("sports"):
        parts.append("sporten: " + ", ".join(SPORT_WORDS.get(s, s) for s in answers["sports"]))
    if answers.get("days"):
        parts.append("trainingsdagen: " + ", ".join(DAY_WORDS[int(d)] for d in answers["days"]))
    if answers.get("hours"):
        parts.append(f"tijd: {HOURS_WORDS.get(answers['hours'], answers['hours'])} per week")
    method = answers.get("method")
    if method == COACH_CHOOSES:
        parts.append("methode: laat de coach kiezen")
    elif method:
        found = _option(form, "method", method)
        parts.append(f"methode: {found['name'] if found else method} (id {method})")
    return "; ".join(parts)


PLAN = Function(
    id="plan",
    title="Make my plan",
    goal=(
        "Een trainingsschema maken of opnieuw maken dat past bij het verzoek en de keuzes "
        "van de atleet, als concept dat hij doorvoert of bewaart."
    ),
    prompt="chat-plan",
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
            if len(kept) < f.min:
                raise FormError(f"{f.label} Pick at least {f.min}.")
            out[f.id] = kept
        elif str(raw) in values:
            out[f.id] = str(raw)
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
