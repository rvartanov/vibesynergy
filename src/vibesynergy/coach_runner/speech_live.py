"""A live conversation (#1048): the speech service listens and talks, the AI coach thinks.

The service's voice model hands every question over; the page puts it in the chat as a message of
the athlete, and the AI coach answers there with its own memory, rules, tools and Undo. The voice
only tells that answer. Nothing it hears can publish something: that yes is typed.

The connection runs between the browser and the service; this module makes it, so the key stays
here. It costs money by the minute on the athlete's own account, so the minutes of a month are
kept and there is a monthly maximum, which can be turned off.
"""

from __future__ import annotations

import contextlib
import re
import threading
from datetime import datetime
from typing import Any

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner import speech
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import chat as chat_q

DOC = "speech_live"  # {"cap_on", "cap_usd", "month", "sessions": {id: seconds}}
USD_PER_MINUTE = 0.05  # the service's price for a live conversation, for the estimate
CAP_USD = 5.0  # until the athlete chooses another amount
MAX_CAP_USD = 1000.0
FIRST_S = 15  # billed as soon as a conversation starts
HISTORY = 8  # messages of the chat the voice knows when it starts
HISTORY_CHARS = 1500  # of each: the service takes a limited start, the whole is with the AI coach
_LOCK = threading.Lock()
_IDENT = re.compile(r"[\w-]{1,200}")

INSTRUCTIONS = """You are the voice of the athlete's AI coach in a training app. The AI coach \
itself is the backend: it has the athlete's data, plan, knowledge base and tools. You listen, \
hand over, and tell what it answers. Speak {language}, unless the athlete speaks another \
language. Sound calm, warm and natural, in short plain sentences.

Delegation policy:
Delegate to the backend when:
- The athlete asks or tells anything about training, health, recovery, food, plans, races, data, \
the app or the coach, or wants something changed, noted, shown or looked up.
- The athlete corrects or adds to an earlier request.
Do not delegate when:
- The athlete greets you, thanks you, or asks you to repeat or say more simply what was just told.
- You cannot tell what is meant: ask one short question first.
Before a result comes, say at most that you are looking. Do not guess the result while waiting.
Never give training or health advice, a number or a fact of your own, and never say that something \
was changed before the backend says so.

Telling a result:
- Tell what the backend answers, the conclusion first. Keep every number, day, name and warning \
exactly as given. Leave nothing out that concerns pain, illness or safety.
- A long answer: tell the main points and say that the rest is on the screen.
- When the backend asks a question, ask it.
- When something needs a yes on the screen, say so. A spoken yes does not count for that.

Interruption policy:
- When the athlete interrupts, stop at once and listen until they are done.
- If they say stop or wait, stop without a word.
Backchannel policy: hardly any; never talk through the athlete.
Silence is no reason to talk: after you spoke, wait until the athlete speaks."""


def _month(rt) -> str:
    from vibesynergy.coach_runner import runner

    now: datetime = utc_now().astimezone(runner.zone(rt))
    return f"{now:%Y-%m}"


def _doc(rt) -> dict[str, Any]:
    """What is kept, with an empty list of conversations in a new month."""
    kept = dict(runner_settings.store(rt).get(DOC) or {})
    month = _month(rt)
    if kept.get("month") != month:
        kept |= {"month": month, "sessions": {}}
    return kept


def _cap(kept: dict[str, Any]) -> float | None:
    return float(kept.get("cap_usd") or CAP_USD) if kept.get("cap_on", True) else None


def _left_s(kept: dict[str, Any]) -> int | None:
    """Seconds left this month, or None without a maximum."""
    cap = _cap(kept)
    if cap is None:
        return None
    return max(0, round(cap / USD_PER_MINUTE * 60) - sum(kept["sessions"].values()))


def state(rt) -> dict[str, Any]:
    kept = _doc(rt)
    seconds = sum(kept["sessions"].values())
    return {
        "cap_on": kept.get("cap_on", True),
        "cap_usd": float(kept.get("cap_usd") or CAP_USD),
        "seconds": seconds,
        "usd": round(seconds / 60 * USD_PER_MINUTE, 2),
        "usd_per_minute": USD_PER_MINUTE,
        "left_s": _left_s(kept),
    }


def set_cap(rt, on: bool, usd: float | None) -> dict[str, Any]:
    if usd is not None and not 1 <= usd <= MAX_CAP_USD:
        raise speech.SpeechError("Choose an amount from 1 to 1000 dollars.", "cap", 400)
    with _LOCK:
        kept = _doc(rt) | {"cap_on": on}
        if usd is not None:
            kept["cap_usd"] = usd
        runner_settings.store(rt).set(DOC, kept)
    runner_settings.audit(rt, "speech.live_cap", ["cap"], "portal")
    return state(rt)


def used(rt, session: str, seconds: int, *, hang_up: bool = False) -> dict[str, Any]:
    """How long a conversation lasts so far, as the page counts it; it never goes down. One this
    server did not start is not counted. ``hang_up``: the page left without the service's own
    goodbye, so it is asked to end; when that fails it ends by the lost connection."""
    with _LOCK:
        kept = _doc(rt)
        before = kept["sessions"].get(session)
        if before is not None and seconds > before:
            kept["sessions"][session] = seconds
            runner_settings.store(rt).set(DOC, kept)
    if hang_up and before is not None and _IDENT.fullmatch(session):
        with contextlib.suppress(speech.SpeechError):  # logged there
            speech.hang_up(rt, session)
    return state(rt)


def _history(rt, session_id: int) -> list[dict[str, Any]]:
    """The last messages of the chat, so the conversation goes on where the text was."""
    found = chat_q.page(rt.engine, session_id, limit=HISTORY)["messages"]
    out = []
    for message in found:
        if not (text := str(message.get("text") or "").strip()) or message["status"] != "done":
            continue
        if chat_q.read_labs(message):
            continue  # lab results stay with the AI coach
        mine = message["role"] == "user"
        kind = "input_text" if mine else "output_text"
        out.append(
            {
                "type": "message",
                "role": "user" if mine else "assistant",
                "content": [{"type": kind, "text": text[:HISTORY_CHARS]}],
            }
        )
    return out


def start(
    rt, sdp: str, *, language: str = "", model: str = "", voice: str = "", session_id: Any = None
) -> dict[str, Any]:
    """Make the connection the browser offers: ``{"id", "sdp", "left_s", ...}``."""
    from vibesynergy.coach_runner import chat

    if not sdp.strip() or len(sdp) > speech.MAX_SDP:
        raise speech.SpeechError("The speech service could not do this.", "refused", 400)
    if _left_s(_doc(rt)) == 0:
        raise speech.SpeechError(
            "Live talking reached its monthly maximum. You can raise it in Settings.", "cap", 409
        )
    session = chat.session_for(rt.engine, session_id)
    body = speech.post(
        rt,
        "/live/sessions",
        json={
            "session": {
                "model": speech.model_for("live", model),
                "instructions": INSTRUCTIONS.format(
                    language=speech.LANGUAGES.get(language, "the language of the athlete")
                ),
                "input": _history(rt, session["id"]),
                "delegation": {"type": "client"},
                "audio": {"output": {"voice": voice if voice in speech.VOICES else "marin"}},
                "speech_eagerness": "low",
                "wake_policy": {"type": "speech"},
                "store": False,
            },
            "transport": {"type": "webrtc", "sdp": sdp},
        },
    )
    ident = (body.get("session") or {}).get("id")
    answer = (body.get("transport") or {}).get("sdp")
    if not isinstance(ident, str) or not isinstance(answer, str):
        raise speech.SpeechError("The speech service could not do this.", "refused")
    with _LOCK:
        kept = _doc(rt)
        kept["sessions"][ident] = FIRST_S
        runner_settings.store(rt).set(DOC, kept)
    return {"id": ident, "sdp": answer, **state(rt)}
