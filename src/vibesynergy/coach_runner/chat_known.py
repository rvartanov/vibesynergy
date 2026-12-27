"""Known parts the app shows by itself (#1053): the week, the month, a day, the last activities,
the last activity, last night, the check-in, the forms to add something, whole pages, and the
charts of sleep and recovery. A button names one, or a message that asks for nothing else ("show
my week", "what is planned tomorrow?"); no model runs, so it is free and there at once. The pair
of messages is kept in the conversation, so the AI coach knows what the athlete looked at."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine

from vibesynergy.coach_runner import chat_chart, chat_show
from vibesynergy.core.timeutil import Window
from vibesynergy.i18n import Translator
from vibesynergy.query import chat as chat_q
from vibesynergy.query import multisport, views

# Per known part: the line above it (i18n) and how the athlete names it in a message.
KNOWN: dict[str, tuple[str, str]] = {
    "week": ("This is your week.", "(deze )?week|weekoverzicht|(this )?week"),
    "next_week": ("This is your next week.", "volgende week|next week"),
    "last_week": ("This was your last week.", "vorige week|last week"),
    "month": (
        "This is your month.",
        "(deze )?maand|maandkalender|kalender|maandoverzicht|(this )?month|calendar",
    ),
    "today": (
        "This is today.",
        "dag|training van vandaag|workout van vandaag|day|today's workout",
    ),
    "tomorrow": (
        "This is tomorrow.",
        "training van morgen|workout van morgen|tomorrow's workout",
    ),
    "activities": (
        "This is what you did in the last 7 days.",
        "(laatste )?activiteiten|(laatste )?trainingen|(last |latest )?activities",
    ),
    "last_activity": (
        "This was your last activity.",
        "(laatste|vorige) (activiteit|training|workout)|(last|latest) (activity|workout)",
    ),
    "last_night": (
        "This was your last night.",
        "(laatste|afgelopen|vorige) nacht|nacht|last night|night",
    ),
    "checkin": (
        "This is your check-in of today.",
        "check-?in( van vandaag)?|(today's )?check-?in",
    ),
    "measurement": (
        "Fill in your measurement here.",
        "(?:ik wil )?(?:mijn |een )?(?:gewicht|bloeddruk|meting|maten|huidplooien) "
        "(?:invoeren|toevoegen|invullen|doorgeven)"
        "|voer (?:mijn|een) (?:gewicht|bloeddruk|meting|maten) in|voeg een meting toe"
        "|(?:add|log|enter) (?:my |a )?(?:weight|blood pressure|measurement|girths)",
    ),
    "add_activity": (
        "Fill in here what you did.",
        "(?:ik wil )?(?:een |mijn )?activiteit (?:invoeren|toevoegen|invullen)"
        "|voeg een activiteit toe|voer een activiteit in|(?:add|log|enter) an activity",
    ),
    "zones": (
        "These are your zones and thresholds.",
        "zones|drempels|zones en drempels|thresholds|zones and thresholds",
    ),
    "setup": (
        "These are the first steps.",
        "eerste stappen|instellingen om te beginnen|first steps|setup steps",
    ),
    "gear": (
        "This is your gear.",
        "materiaal|(?:hardloop)?schoenen|fietsen|gear|shoes|bikes",
    ),
    "lab": ("These are your lab results.", "labuitslagen|lab|bloeduitslagen|lab results"),
    "form": ("This is your form.", "vorm|fitheid|form|fitness"),
    "bests": (
        "These are your best efforts.",
        "prestaties|beste prestaties|records|(?:best )?performances?|bests|best efforts",
    ),
    "progress": ("This is your progress.", "voortgang|progress"),
    "events": ("These are your races.", "wedstrijden|races"),
    "sleep": (
        "This is your sleep of the last 4 weeks.",
        "slaap|slaapgrafiek|sleep",
    ),
    "recovery": (
        "This is your recovery of the last 4 weeks.",
        "herstel|herstelgrafiek|recovery",
    ),
}
# Alone, "my last workout" answers "which one do you mean?": these are known with a verb only.
WITH_VERB = {"last_activity", "last_night", "checkin", "setup", *chat_show.WHOLE}
ADD = ("measurement", "add_activity")  # their words are a whole request by themselves
CHARTS = {"sleep": ["sleep.duration"], "recovery": ["hrv.night_avg", "hr.resting"]}
# A request to show something and nothing more. "Morgen" or "deze week" alone can be the answer
# to a question of the AI coach, so a verb or "my" has to be there.
_ASK = re.compile(
    r"(?:(?P<verb>toon|open|laat|show|kan je|kun je)(?: me| mij)?(?: de| het| mijn| my| the)?"
    r"|mijn|my) (?P<what>.+?)(?: zien| tonen| laten zien)?",
    re.IGNORECASE,
)

# A plain question about what is planned, whole and nothing more: "what is planned tomorrow?".
# With a word extra ("and how do I prepare?") it is one for the AI coach.
_DAYS = {
    "today": ("vandaag", "today"),
    "tomorrow": ("morgen", "tomorrow"),
    "week": ("deze week", "this week"),
    "next_week": ("volgende week", "next week"),
}
_PLANNED = {
    known: re.compile(
        rf"wat staat er(?: voor)? {nl}(?: allemaal)?"
        r"(?: op (?:het|mijn|de) (?:schema|programma|plan|planning)| gepland)?"
        rf"|wat (?:heb ik|is er) {nl} (?:gepland|op (?:het|mijn) (?:schema|programma))"
        rf"|hoe ziet (?:mijn )?{nl.removeprefix('deze ')}(?: van mijn schema)? eruit"
        rf"|what(?: is|'s) (?:planned|on my plan|on my schedule)(?: for)? {en}"
        rf"|what does (?:my )?{en.removeprefix('this ')} look like",
        re.IGNORECASE,
    )
    for known, (nl, en) in _DAYS.items()
}


def asked(text: Any) -> str | None:
    """The known part a message asks for, when it asks for that and nothing else."""
    words = re.sub(r"\s+", " ", str(text or "")).strip(" .!?")
    for known in ADD:
        if re.fullmatch(KNOWN[known][1], words, re.IGNORECASE):
            return known
    plain = words.replace("\u2019", "'")
    for known, question in _PLANNED.items():
        if question.fullmatch(plain):
            return known
    found = _ASK.fullmatch(words)
    if not found:
        return None
    what = found["what"].lower().replace("\u2019", "'")
    known = next((k for k, (_, names) in KNOWN.items() if re.fullmatch(names, what)), None)
    return None if known in WITH_VERB and not found["verb"] else known


def _args(engine: Engine, known: str, today: date) -> tuple[str, dict[str, Any]]:
    if known in CHARTS:
        return chat_chart.TOOL, {"metrics": CHARTS[known]}
    if known == "activities":
        return chat_show.TOOL, {
            "part": known,
            "date": str(today - timedelta(days=6)),
            "end": str(today),
        }
    if known == "last_activity":
        done = views.feedback_activities(engine, today)
        if not done:
            raise ValueError("no activity to show")
        last = done[0]["group_id"]
        # The last leg of a triathlon or brick starts later than the whole: show the whole.
        family = multisport.relatives(engine, [last])
        whole = (
            a["group_id"]
            for a in done
            if a["group_id"] in family and multisport.is_multisport(a["sport"])
        )
        return chat_show.TOOL, {"part": "activity", "id": next(whole, last)}
    if known == "last_night":
        nights = views.sleep(engine, Window(today, today))["nights"]
        if not nights:
            raise ValueError("no night to show")
        return chat_show.TOOL, {"part": "night", "date": str(today)}
    if known in ("checkin", "setup", *ADD, *chat_show.WHOLE):
        return chat_show.TOOL, {"part": known}
    part = {"month": "month", "today": "day", "tomorrow": "day"}.get(known, "week")
    days = {"next_week": 7, "last_week": -7, "tomorrow": 1}.get(known, 0)
    return chat_show.TOOL, {"part": part, "date": str(today + timedelta(days=days))}


def show(
    rt, session: dict[str, Any], known: str, text: Any, page: Any, today: date, tr: Translator
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Store the athlete's message and the answer with the part, both done. None when there is
    nothing to draw (no nights measured, say): then the message goes to the AI coach."""
    if known not in KNOWN:
        raise chat_q.ChatError("This part is not known.")
    try:
        tool, args = _args(rt.engine, known, today)
        # ``app``: the app showed it by itself; the page offers to ask the AI coach about it.
        item: dict[str, Any] = {"tool": tool, "ok": True, "app": True}
        if tool == chat_chart.TOOL:
            chat_chart.show(rt.engine, args, item, today)
        else:
            chat_show.show(rt.engine, rt.settings.data_dir, args, item, today)
    except ValueError:
        return None
    user, answer = chat_q.start_turn(rt.engine, session["id"], text, page)
    chat_q.finish(
        rt.engine, answer["id"], text=str(tr(KNOWN[known][0])), tools=[item], status=chat_q.DONE
    )
    return user, chat_q.get_message(rt.engine, answer["id"]) or answer
