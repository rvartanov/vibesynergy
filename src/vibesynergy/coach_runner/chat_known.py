"""Known parts the app shows by itself (#1053): the week, the month, a day, the last activities,
and the charts of sleep and recovery. A button names one, or a message that asks for nothing
else ("show my week"); no model runs, so it is free and there at once. The pair of messages is
kept in the conversation, so the AI coach knows what the athlete looked at."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from vibesynergy.coach_runner import chat_chart, chat_show
from vibesynergy.i18n import Translator
from vibesynergy.query import chat as chat_q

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
    "sleep": (
        "This is your sleep of the last 4 weeks.",
        "slaap|slaapgrafiek|sleep",
    ),
    "recovery": (
        "This is your recovery of the last 4 weeks.",
        "herstel|herstelgrafiek|recovery",
    ),
}
CHARTS = {"sleep": ["sleep.duration"], "recovery": ["hrv.night_avg", "hr.resting"]}
# A request to show something and nothing more. "Morgen" or "deze week" alone can be the answer
# to a question of the AI coach, so a verb or "my" has to be there.
_ASK = re.compile(
    r"(?:(?:toon|open|laat|show|kan je|kun je)(?: me| mij)?(?: de| het| mijn| my| the)?"
    r"|mijn|my) (?P<what>.+?)(?: zien| tonen| laten zien)?",
    re.IGNORECASE,
)


def asked(text: Any) -> str | None:
    """The known part a message asks for, when it asks for that and nothing else."""
    words = re.sub(r"\s+", " ", str(text or "")).strip(" .!?")
    found = _ASK.fullmatch(words)
    if not found:
        return None
    what = found["what"].lower().replace("\u2019", "'")
    return next((k for k, (_, names) in KNOWN.items() if re.fullmatch(names, what)), None)


def _args(known: str, today: date) -> tuple[str, dict[str, Any]]:
    if known in CHARTS:
        return chat_chart.TOOL, {"metrics": CHARTS[known]}
    if known == "activities":
        return chat_show.TOOL, {
            "part": known,
            "date": str(today - timedelta(days=6)),
            "end": str(today),
        }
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
    tool, args = _args(known, today)
    # ``app``: the app showed it by itself; the page offers to ask the AI coach about it.
    item: dict[str, Any] = {"tool": tool, "ok": True, "app": True}
    try:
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
