"""A restart under a running AI coach turn (#422): who is working, the graceful stop, and
what happens after the restart.

**Who is working.** A ``coach_run`` row says ``running`` while a chat turn, a chat function
or a scheduled run works. Every save of such a row stamps its owner (``harness.owner``,
``host:pid`` of the process that runs it, like a job's ``locked_by``, and
``harness.owner_since``, when it stamped). A row is live when that process still exists,
was started before its stamp (a pid used again after a restart is not the owner) and saved
the row in the last ``HUNG_MINUTES`` (a turn saves its row after every model call; one
silent longer hangs). A row without an owner on this host (an older version wrote it, or
another host) counts as live only while it was saved in the last ``STALE_MINUTES``. Anything
else is an orphan: it never blocks an update. ``vibesynergy update`` and the portal's Update
ask ``busy``.

**The graceful stop.** On SIGTERM the service calls ``request_stop``: a chat turn ends at
its next safe point (after the current model response and its tool round), stores what it
made and notes ``restart``; a scheduled run that wrote nothing yet ends to be retried, one
that wrote goes on to record its result. ``wait_for_turns`` gives them ``DRAIN_SECONDS``,
then stops what still runs at once (``HARD_SECONDS``), all inside systemd's stop timeout.

**After the restart.** At service start ``close_cut_off`` runs before anything else uses
the chat, and ``go_on`` once the service runs: an answer the
restart interrupted (or one still marked running, when the old process was killed) is
closed with a plain note of what was kept, and a function turn the athlete started
continues by itself once where that is safe (``_may_go_on``).
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import socket
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select, update

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query.chat import CHAT_FILE, LAB_RESULTS
from vibesynergy.query.publication_insight import LAB_TEST
from vibesynergy.store.schema import chat_message, coach_run

log = logging.getLogger(__name__)

OWNER_KEY = "owner"
SINCE_KEY = "owner_since"
# A running row with no owner on this host is live only while saved this recently.
STALE_MINUTES = 15
# A row of a live process not saved for this long hangs (a turn saves after every model
# call): it no longer blocks an update.
HUNG_MINUTES = 30
# What a stopped chat turn keeps of its tool calls for its continuation (#422).
KEPT_CALLS = 12
CALL_CHARS = 300
GO_ON_CHARS = 3800  # a message's room (``chat_q.MAX_CHARS``) with some to spare
DRAIN_SECONDS = 60.0  # a model response and its tool round, after SIGTERM
HARD_SECONDS = 8.0  # then the rest is stopped at once and recorded
WAIT_POLL_SECONDS = 5.0  # how often `vibesynergy update` looks again while it waits

# The chat answer's note (``NOTES`` in chat.js): interrupted by a restart; after the restart
# ``KEPT`` (what was made is kept; ask to go on) or ``RESUMED`` (it went on by itself).
NOTE = "restart"
KEPT = "restart_kept"
RESUMED = "restart_resumed"
# What the continuation sends the AI coach as the athlete's turn (the chat shows its own
# line for it); Dutch, like the other notes the AI coach reads.
GO_ON = (
    "(De app werd herstart terwijl je aan je vorige antwoord werkte. Wat je toen opsloeg is "
    "bewaard. Ga verder waar je was en maak de opdracht af, zonder opnieuw te beginnen.)"
)
GO_ON_CALLS = (
    "\n\nWat je in die beurt al deed, met de antwoorden van de tools (ook van de laatste "
    "ronde, die je nog niet zag). Dit is gedaan: doe het niet opnieuw.\n"
)

_DRAIN = threading.Event()
_RUNS: set[int] = set()  # scheduled coach_run rows that run in this process now
_RUNS_LOCK = threading.Lock()


# --- the owner ---------------------------------------------------------------------------------


def owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def stamp(harness: Any) -> dict[str, Any]:
    """A run row's harness with this process as its owner."""
    return {
        **(harness if isinstance(harness, dict) else {}),
        OWNER_KEY: owner(),
        SINCE_KEY: utc_now().isoformat(),
    }


def _process_started(pid: int) -> datetime | None:
    """When process ``pid`` started (Linux ``/proc``), or None when unknown."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        ticks = int(stat.rsplit(")", 1)[1].split()[19])  # field 22: starttime
        boot = next(
            int(line.split()[1])
            for line in Path("/proc/stat").read_text().splitlines()
            if line.startswith("btime ")
        )
    except (OSError, ValueError, IndexError, StopIteration):
        return None
    return datetime.fromtimestamp(boot + ticks / os.sysconf("SC_CLK_TCK"), UTC)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def alive(row: Any, now: datetime | None = None) -> bool:
    """Whether a ``running`` coach_run row belongs to a process that still runs it."""
    from vibesynergy.sync.worker import _owner_alive

    harness = row["harness"] if isinstance(row["harness"], dict) else {}
    found = harness.get(OWNER_KEY)
    state = _owner_alive(found) if isinstance(found, str) else None
    if state is False:
        return False
    silent = (now or utc_now()) - _aware(row["updated_at"])
    if state is True:
        if silent >= timedelta(minutes=HUNG_MINUTES):
            return False  # its process lives, but this turn hangs
        began = _process_started(int(str(found).rpartition(":")[2]))
        return began is None or began <= _stamped(harness, row) + timedelta(seconds=5)
    # No owner on this host: only a row saved lately counts.
    return silent < timedelta(minutes=STALE_MINUTES)


def _stamped(harness: dict[str, Any], row: Any) -> datetime:
    """When the owner stamped the row; a retry keeps the first attempt's ``started_at``."""
    try:
        return _aware(datetime.fromisoformat(str(harness[SINCE_KEY])))
    except (KeyError, ValueError):
        return _aware(row["started_at"])


def busy(engine) -> list[dict[str, Any]]:
    """The AI coach's turns and runs at work now, oldest first; orphans are left out."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(coach_run)
            .where(coach_run.c.status == "running")
            .order_by(coach_run.c.started_at)
        ).mappings()
        return [dict(r) for r in rows if alive(r)]


def describe(row: dict[str, Any], timezone: str) -> str:
    """What runs, in the CLI's words: ``a chat answer, running since 07-12-2026 14:03``."""
    from vibesynergy.coach_runner.chat import TASK
    from vibesynergy.coach_runner.runner import JOB_NAMES
    from vibesynergy.core.user_datetime import format_user_datetime

    harness = row["harness"] if isinstance(row["harness"], dict) else {}
    if row["job"] == TASK:
        what = "a chat answer (making your plan)" if harness.get("function") else "a chat answer"
    else:
        what = JOB_NAMES.get(row["job"], row["job"])
    return f"{what}, running since {format_user_datetime(row['started_at'], timezone)}"


def wait_idle(engine, seconds: float) -> bool:
    """Wait until the AI coach is not working, at most ``seconds``. True when it is idle."""
    deadline = time.monotonic() + seconds
    while busy(engine):
        if time.monotonic() >= deadline:
            return False
        time.sleep(WAIT_POLL_SECONDS)
    return True


# --- the graceful stop -------------------------------------------------------------------------


def request_stop() -> None:
    """The service stops: turns and runs end at their next safe point."""
    _DRAIN.set()


def draining() -> bool:
    return _DRAIN.is_set()


@contextlib.contextmanager
def running(run_id: int) -> Iterator[None]:
    """A scheduled run at work in this process (``wait_for_turns`` waits for it)."""
    with _RUNS_LOCK:
        _RUNS.add(run_id)
    try:
        yield
    finally:
        with _RUNS_LOCK:
            _RUNS.discard(run_id)


def _working() -> bool:
    from vibesynergy.coach_runner import chat

    with _RUNS_LOCK:
        return bool(_RUNS or chat._LANES)


def wait_for_turns(drain: float = DRAIN_SECONDS, hard: float = HARD_SECONDS) -> bool:
    """After ``request_stop``: wait until no turn or run works here, ``drain`` seconds for a
    safe point, then stop the chat's turns at once and give them ``hard`` seconds to record
    it. True when all ended. Returns at once when nothing runs."""
    from vibesynergy.coach_runner import chat

    request_stop()
    for limit, hard_stop in ((drain, False), (hard, True)):
        if hard_stop:
            log.warning("service stop: an AI coach turn is still running; stopping it now")
            for lane in list(chat._LANES.values()):
                lane.by_restart = True  # recorded as the restart, not as the athlete's Stop
                lane.stop.set()
        deadline = time.monotonic() + limit
        while _working():
            if time.monotonic() >= deadline:
                break
            time.sleep(0.2)
        else:
            return True
    return not _working()


def call_record(
    name: str, arguments: Any, text: str, is_error: bool, *, hidden: bool = False
) -> dict[str, Any]:
    """One tool call of a chat turn, compact, for a continuation after a restart. ``hidden``:
    the call may carry lab results, so what it said is left out."""
    import json

    args = json.dumps(arguments, ensure_ascii=False, default=str) if arguments else ""
    if name == "chat_file_make":
        args = "(what is in the file is not kept here)"
    if name in (LAB_RESULTS, CHAT_FILE) and not is_error:
        text = "(not kept here; read them again)"  # the run log is read without lab.read
    if hidden:
        args = "(not kept here)"
    # As the words stand in the call: JSON glues a line break to the word after it.
    if LAB_TEST.search(args) or LAB_TEST.search(re.sub(r"\\+[a-z]", " ", args)):
        args = "(names a lab test: not kept here)"
    return {
        "tool": name,
        "input": args[:CALL_CHARS],
        "result": str(text or "")[:CALL_CHARS],
        **({"error": True} if is_error else {}),
    }


def kept(rounds: int, tools: list, parts: list, calls: list[dict[str, Any]]) -> dict[str, Any]:
    """What a chat turn the restart stopped kept: its run row's ``harness.restart``."""
    return {
        "rounds": rounds,
        "tools": len(tools),
        "text": bool(parts),
        "calls": calls[-KEPT_CALLS:],
    }


def go_on_text(rt, answer: dict[str, Any]) -> str:
    """The continuation's note: go on, with the tool calls the stopped turn made and their
    answers, so it repeats no write (the model never saw the last round's answers)."""
    if not answer.get("run_id"):
        return GO_ON
    with rt.engine.connect() as conn:
        harness = conn.execute(
            select(coach_run.c.harness).where(coach_run.c.id == answer["run_id"])
        ).scalar()
    calls = ((harness or {}).get("restart") or {}).get("calls") or []
    if not calls:
        return GO_ON
    lines = []
    for call in calls:
        mark = " (fout)" if call.get("error") else ""
        lines.append(f"- {call['tool']}({call.get('input', '')}){mark}: {call.get('result', '')}")
    text = GO_ON + GO_ON_CALLS
    while lines and len(text) + len("\n".join(lines)) > GO_ON_CHARS:
        lines.pop(0)  # the newest calls matter most: the oldest go first
    return text + "\n".join(lines)


# --- after the restart -------------------------------------------------------------------------


def interrupted_note(note: Any) -> bool:
    """Whether an answer's note says a restart interrupted it and nothing followed yet."""
    return isinstance(note, str) and (note == NOTE or note.endswith(f":{NOTE}"))


def _with(note: str, base: str) -> str:
    """The note with its restart part replaced by ``base`` (``KEPT`` or ``RESUMED``)."""
    return f"{note[: -len(NOTE)]}{base}" if note.endswith(NOTE) else base


def _plan_note(rt, session: dict[str, Any] | None, day) -> str:
    """``plan_partial:<written>:<weeks>:restart`` when a plan function's concept is not
    whole, else ``restart``."""
    from vibesynergy.coach_runner import chat, functions
    from vibesynergy.query import chat as chat_q
    from vibesynergy.query import chat_results, horizon

    state = chat_q.active_function(session) if session else None
    if not state or state.get("id") != functions.PLAN.id or not state.get("concept_id"):
        return NOTE
    try:
        covered = chat_results.coverage(
            rt.engine,
            int(state["concept_id"]),
            today=day,
            horizon_end=horizon.window(rt.settings.data_dir, day)[1],
        )
    except Exception:
        log.exception("restart: reading concept %s failed", state.get("concept_id"))
        return NOTE
    if not covered["missing"]:
        return NOTE
    return f"{chat.NOTE_PLAN_PARTIAL}:{covered['written']}:{covered['weeks']}:{NOTE}"


def _may_go_on(rt, answer: dict[str, Any]) -> bool:
    """Whether an interrupted answer may continue by itself: a function the athlete started,
    still active and without its result shown, its concept still open, the answer the last
    in its session, not itself a continuation, and the AI coach available (switched on,
    within the monthly limit)."""
    from vibesynergy.coach_runner import chat
    from vibesynergy.query import chat as chat_q
    from vibesynergy.query import plan_concepts

    session = chat_q.get_session(rt.engine, answer["session_id"])
    if session is None or session.get("set_aside_at") is not None:
        return False
    state = chat_q.active_function(session)
    if not state or state.get("by") != chat_q.BY_ATHLETE or state.get("shown"):
        return False
    if state.get("concept_id"):
        try:
            if plan_concepts.get(rt.engine, int(state["concept_id"]))["status"] != (
                plan_concepts.OPEN
            ):
                return False
        except LookupError:
            return False
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(chat_message)
            .where(chat_message.c.session_id == answer["session_id"])
            .order_by(chat_message.c.seq.desc())
            .limit(2)
        ).mappings()
        last, asked = [*rows, None, None][:2]
    if last is None or last["id"] != answer["id"] or asked is None:
        return False
    form = asked["form"] if isinstance(asked["form"], dict) else {}
    if form.get("resume_of"):
        return False  # a continuation goes on once, never again
    return chat.unavailable(rt) is None


def close_cut_off(rt) -> list[dict[str, Any]]:
    """At service start, before anything else uses the chat: close what the last stop
    interrupted and mark each answer kept or to go on. Returns the answers to go on with
    (``go_on``)."""
    from vibesynergy.coach_runner import chat, runner
    from vibesynergy.query import chat as chat_q

    day = utc_now().astimezone(runner.zone(rt)).date()
    with rt.engine.connect() as conn:
        cut = [
            dict(r)
            for r in conn.execute(
                select(chat_message).where(
                    chat_message.c.role == chat_q.ASSISTANT,
                    or_(
                        chat_message.c.status == chat_q.RUNNING,
                        chat_message.c.note == NOTE,
                        chat_message.c.note.like(f"%:{NOTE}"),
                    ),
                )
            ).mappings()
        ]
    # Nothing runs in this process yet: every chat run row still open was cut off by the
    # stop; closed with what it spent.
    with rt.engine.begin() as conn:
        conn.execute(
            update(coach_run)
            .where(coach_run.c.job == chat.TASK, coach_run.c.status == "running")
            .values(
                status="failed",
                stop_reason=NOTE,
                error="the turn was cut off by a restart",
                finished_at=utc_now(),
                updated_at=utc_now(),
            )
        )
    pending = []
    for answer in cut:
        note = answer["note"]
        if answer["status"] == chat_q.RUNNING:
            # The old process was killed before it could record the stop.
            session = chat_q.get_session(rt.engine, answer["session_id"])
            note = _plan_note(rt, session, day)
            chat_q.finish(rt.engine, answer["id"], status=chat_q.LIMIT, note=note)
            log.info("restart: answer %s was cut off; closed", answer["id"])
        if not interrupted_note(note):
            continue
        ahead = _may_go_on(rt, answer)
        chat_q.finish(rt.engine, answer["id"], note=_with(note, RESUMED if ahead else KEPT))
        if ahead:
            pending.append({**answer, "note": note})
    return pending


def go_on(rt, pending: list[dict[str, Any]], client=None, *, background: bool = True) -> int:
    """Start the continuation of each answer ``close_cut_off`` found safe, once. Returns
    how many started; one that cannot start is noted as kept."""
    from vibesynergy.coach_runner import chat
    from vibesynergy.query import chat as chat_q

    started = 0
    for answer in pending:
        try:
            chat.send(
                rt,
                go_on_text(rt, answer),
                session_id=_session_arg(rt, answer["session_id"]),
                resume_of=answer["id"],
                client=client,
                background=background,
            )
            started += 1
        except Exception:
            log.exception("restart: continuing answer %s failed", answer["id"])
            chat_q.finish(rt.engine, answer["id"], note=_with(answer["note"], KEPT))
    return started


def _session_arg(rt, session_id: int) -> int | None:
    """``chat.send``'s session: None for the main session, else the extra one's id."""
    from vibesynergy.query import chat as chat_q

    main = chat_q.main_session(rt.engine, create=False)
    return None if main and main["id"] == session_id else session_id
