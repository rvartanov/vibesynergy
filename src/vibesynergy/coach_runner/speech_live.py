"""A live conversation (#1048): the speech service listens and talks, the AI coach thinks.

The service's voice model hands every question over; the page puts it in the chat as a message of
the athlete, and the AI coach answers there with its own memory, rules, tools and Undo. The voice
only tells that answer. Nothing it hears can publish something: that yes is typed.

The connection runs between the browser and the service; this module makes it, so the key stays
here. It costs money by the minute on the athlete's own account, so the minutes of a month are
kept and there is a monthly maximum, which can be turned off.

The page ends a conversation after a silence, too long in the background or at the maximum. A
phone can stop a page that nobody looks at, so this side has a last moment as well: every report
of the page moves it, and when it passes the conversation is ended from here (``overdue``).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime
from typing import Any

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner import speech
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import chat as chat_q

log = logging.getLogger(__name__)

# {"cap_on", "cap_usd", "month", "sessions": {id: seconds}, "open": {id: {"began", "until"}}}
DOC = "speech_live"
USD_PER_MINUTE = 0.05  # the service's price for a live conversation, for the estimate
CAP_USD = 5.0  # until the athlete chooses another amount
MAX_CAP_USD = 1000.0
FIRST_S = 15  # billed as soon as a conversation starts
HISTORY = 8  # messages of the chat the voice knows when it starts
HISTORY_CHARS = 1500  # of each: the service takes a limited start, the whole is with the AI coach
REPORT_S = 90  # a page reports every 15 seconds, one in the background at least every minute
LATE_S = 30  # on top of what the page says it still has: it is the first to end it
RETRY_S = 30  # the service did not answer when it had to end
LOOK_S = 5  # how often the last moments are looked at
MAX_WAIT_S = 600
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
        # One that runs into the new month counts on there.
        kept |= {"month": month, "sessions": dict.fromkeys(kept.get("open") or {}, 0)}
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


def used(
    rt,
    session: str,
    seconds: int,
    *,
    hang_up: bool = False,
    over: bool = False,
    stop_in: int | None = None,
) -> dict[str, Any]:
    """How long a conversation lasts so far, as the page counts it; it never goes down. One this
    server did not start is not counted. ``hang_up``: the page left without the service's own
    goodbye, so it is asked to end. ``over``: the service said that it ended. ``stop_in``: the
    seconds until the page ends it when nobody says anything; ``overdue`` ends it after that."""
    with _LOCK:
        kept = _doc(rt)
        before = kept["sessions"].get(session)
        if before is not None:
            kept["sessions"][session] = max(before, seconds)
            runs = kept.setdefault("open", {})
            if over:
                runs.pop(session, None)
            elif session in runs:
                wait = REPORT_S if stop_in is None else min(stop_in, MAX_WAIT_S) + LATE_S
                left = _left_s(kept)
                now = time.time()
                until = now if hang_up else now + (wait if left is None else min(wait, left))
                runs[session]["until"] = until
            runner_settings.store(rt).set(DOC, kept)
    if hang_up and before is not None and not over:
        overdue(rt)
    return state(rt)


def overdue(rt) -> None:
    """End every conversation whose last moment passed."""
    now = time.time()
    with _LOCK:
        runs = _doc(rt).get("open") or {}
        late = {ident: run for ident, run in runs.items() if run["until"] <= now}
    for ident, run in late.items():
        gone, ended = True, False
        if _IDENT.fullmatch(ident):
            try:
                speech.hang_up(rt, ident)
                ended = True
            except speech.SpeechError as exc:  # over already, or out of reach: then once more
                gone = run.get("tries", 0) >= 5 or exc.code == "refused"
        with _LOCK:
            kept = _doc(rt)
            runs = kept.get("open") or {}
            if ident not in runs or runs[ident]["until"] > now:
                continue  # it ended, or was heard of, meanwhile
            if gone:
                runs.pop(ident)
                if ended:
                    lasted = round(now - run["began"])
                    kept["sessions"][ident] = max(kept["sessions"].get(ident, 0), lasted)
                    log.info("speech: a live conversation was ended from here")
            else:
                runs[ident] |= {"until": now + RETRY_S, "tries": run.get("tries", 0) + 1}
            runner_settings.store(rt).set(DOC, kept)


_watched: set[str] = set()  # the installs whose last moments a thread keeps


def _watch(rt) -> None:
    """Keep the last moments in the background while a conversation runs."""
    where = str(rt.settings.secrets_dir)
    with _LOCK:
        if where in _watched:
            return
        _watched.add(where)

    def go() -> None:
        while True:
            try:
                overdue(rt)
            except Exception:
                log.exception("speech: the last moment of a live conversation was not looked at")
            with _LOCK:
                if not _doc(rt).get("open"):
                    _watched.discard(where)
                    return
            time.sleep(LOOK_S)

    threading.Thread(target=go, name="speech-live", daemon=True).start()


def resume(rt) -> None:
    """After a restart: a page that still talks reports soon, any other is ended."""
    with _LOCK:
        kept = _doc(rt)
        runs = kept.get("open") or {}
        for run in runs.values():
            run["until"] = max(run["until"], time.time() + REPORT_S)
        if runs:
            runner_settings.store(rt).set(DOC, kept)
    if runs:
        _watch(rt)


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
        now = time.time()
        kept.setdefault("open", {})[ident] = {"began": now, "until": now + REPORT_S}
        runner_settings.store(rt).set(DOC, kept)
    _watch(rt)
    return {"id": ident, "sdp": answer, **state(rt)}
