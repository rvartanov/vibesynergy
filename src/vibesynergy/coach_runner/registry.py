"""The AI harness's task registry (docs/AI_HARNESS.md).

Every task the harness runs is declared here: its triggers, what it must deliver (the output
contract), which tools it may use and what it may write on its own, what needs the athlete's
approval, what a model must be able to do, its budget, its prompt and its context chain.
The registry is code (with tests); the portal makes the choices and texts editable
(on/off, trigger times, model, prompt, chain, budget) per task.

Tasks 1-5 of the task list are the ones running today (morning, evening, week review,
insight, reply). The others follow one by one, each switchable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# The fixed base every task gets before its own chain (decision 9-11).
BASE_CONTEXT = (
    "athlete",
    "communication_rule",
    "safety",
    "coach_memory",
    "race_calendar",
    "coach_profile",
)


@dataclass(frozen=True)
class Trigger:
    kind: str  # "schedule", "event" or "manual"
    # "daily", "weekly", "activity.published", "reply". A schedule's time and days are not
    # here: they are the settings (Coach → Settings, ``settings.DEFAULT_SCHEDULE``), and
    # ``when`` puts the two together (#119), so nothing states a time twice.
    detail: str = ""


@dataclass(frozen=True)
class Contract:
    entry_type: str | None  # the coach entry the task writes, or None (e.g. the insight)
    required: tuple[str, ...] = ()  # fields the entry must carry
    max_words: int | None = None  # the report's summary, for the communication rule
    # A daily advice carries the structured safety outcome (level, colour, reasons), checked
    # against the rules' floor when it is written (coach_runner.contract, #88; #89 reads it).
    safety: bool = False
    # The day the entry must be about: "today", "today_or_tomorrow", or "" (not checked).
    target: str = ""


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    triggers: tuple[Trigger, ...]
    contract: Contract
    prompt: str  # the KB prompt (coach-prompt-<prompt>)
    chain: tuple[str, ...]  # context blocks after BASE_CONTEXT, in order
    writes: tuple[str, ...]  # what the task may do on its own
    approval: tuple[str, ...]  # what waits for the athlete's yes
    requires: tuple[str, ...] = ("tool_use",)  # model capabilities (tool use always)
    # "model": a run with tools (the harness); "call": one model call without tools; "code": a
    # routine without a model (no provider).
    runs: str = "model"
    scopes: tuple[str, ...] = ()  # tool scopes beyond the coach's own (read, coach/plan write)
    default_on: bool = True
    status: str = "live"  # live, planned
    notes: str = field(default="", compare=False)


TASKS: tuple[Task, ...] = (
    Task(
        id="morning",
        title="Morning advice",
        # The fixed advice run (#90); new data after it makes a new version of today's.
        triggers=(
            Trigger("schedule", "daily"),
            Trigger("event", "new data for today's advice"),
            Trigger("manual", "test now"),
        ),
        contract=Contract(
            "morning", ("summary", "for_date"), max_words=70, safety=True, target="today"
        ),
        prompt="morning",
        chain=(
            "day_thread",
            "today",
            "recovery",
            "plan_horizon",
            "weather",
            "replies",
            "coach_team",
            "recent_reports",
            "recent_words",
        ),
        # The standing approval (#118): a new session in a free slot of a week that has
        # its note is written directly; every other plan write needs an approval reference.
        writes=("report", "fill the last day of the horizon"),
        approval=("change today or tomorrow",),
    ),
    Task(
        id="evening",
        title="Evening review",
        # Its advice is for tomorrow (#90); new data after it makes a new version of that.
        triggers=(
            Trigger("schedule", "daily"),
            Trigger("event", "new data for tomorrow's advice"),
            Trigger("manual", "test now"),
        ),
        contract=Contract(
            "evening",
            ("summary", "for_date"),
            max_words=70,
            safety=True,
            target="today_or_tomorrow",
        ),
        prompt="evening",
        chain=(
            "day_thread",
            "today",
            "done_laps",
            "week",
            "recovery",
            "plan_horizon",
            "weather",
            "replies",
            "coach_team",
            "recent_words",
        ),
        writes=("report", "predictions"),
        approval=("move sessions",),
    ),
    Task(
        id="weekly",
        title="Week review",
        triggers=(Trigger("schedule", "weekly"), Trigger("manual", "test now")),
        contract=Contract("note", ("summary", "for_date"), max_words=150),
        prompt="weekly",
        chain=(
            "week",
            "fitness",
            "plan_next_week",
            "replies",
            "coach_team",
            "recent_reports",
            "recent_words",
        ),
        writes=("report",),
        approval=("next week's changes",),
    ),
    Task(
        id="monthly",
        title="Month report",
        triggers=(Trigger("schedule", "monthly"), Trigger("manual", "test now")),
        contract=Contract("note", ("summary", "for_date"), max_words=150),
        prompt="monthly",
        chain=("month", "fitness", "races", "recent_reports", "replies"),
        writes=("report",),
        approval=(),
    ),
    Task(
        id="block",
        title="Block review",
        triggers=(
            Trigger("schedule", "the Sunday a plan phase ends"),
            Trigger("manual", "test now"),
        ),
        contract=Contract("note", ("summary", "for_date"), max_words=150),
        prompt="block",
        chain=("block", "fitness", "races", "recent_reports", "replies"),
        writes=("report",),
        approval=("the next block",),
    ),
    Task(
        id="race",
        title="Race brief",
        triggers=(Trigger("schedule", "7 and 1 days before a race"), Trigger("manual", "test now")),
        contract=Contract("note", ("summary", "for_date"), max_words=150),
        prompt="race",
        chain=("races", "plan_horizon", "recovery", "fitness", "weather", "replies"),
        writes=("report",),
        approval=("taper changes",),
    ),
    Task(
        id="test",
        title="Test evaluation",
        triggers=(Trigger("event", "planned test session done"), Trigger("manual", "test now")),
        contract=Contract("note", ("summary", "for_date"), max_words=100),
        prompt="test",
        chain=("activity", "test_result", "plan_match", "fitness", "replies"),
        writes=("report", "threshold proposal"),
        approval=("new thresholds",),
        scopes=("plan.propose",),
        notes="A planned session named test, FTP or CSS, with an activity of that sport that day. "
        "VibeSynergy computes the thresholds (test_result, #84); the task explains and judges.",
    ),
    Task(
        id="thresholds",
        title="Threshold check",
        triggers=(
            Trigger("schedule", "weekly, only on a new signal"),
            Trigger("manual", "test now"),
        ),
        contract=Contract("note", ("summary", "for_date"), max_words=70),
        prompt="thresholds",
        chain=("threshold_signals", "fitness", "replies"),
        writes=("report", "threshold proposal"),
        approval=("new thresholds",),
        scopes=("plan.propose",),
        notes="Each set of signals runs once; the same signal never comes back weekly.",
    ),
    Task(
        id="kb",
        title="Knowledge base care",
        triggers=(Trigger("schedule", "monthly"), Trigger("manual", "test now")),
        contract=Contract("note", ("summary", "for_date"), max_words=100),
        prompt="kb",
        chain=("kb_due", "kb_comments", "replies"),
        writes=(
            "report",
            "grounded KB change (asked for by the athlete, or with a basis), applied at once",
            "answers to comments on KB changes",
        ),
        approval=("KB changes without grounds",),
        scopes=("plan.propose",),
        notes="Five articles a month, oldest first; vibesynergy_kb_upsert is refused in this "
        "task. Open comments on KB changes are read here and marked read after a good run "
        "(#236).",
    ),
    Task(
        id="injury",
        title="Injury check",
        triggers=(Trigger("event", "pain or an injury logged"), Trigger("manual", "test now")),
        contract=Contract(
            "note", ("summary", "for_date"), max_words=70, safety=True, target="today"
        ),
        prompt="injury",
        chain=(
            "day_thread",
            "today",
            "recovery",
            "plan_horizon",
            "replies",
            "coach_team",
            "recent_words",
        ),
        writes=("report",),
        approval=("plan changes",),
        notes="Pain or an injury logged for today makes a new version of today's advice at "
        "once (#90), within the daily maximum of updates.",
    ),
    Task(
        id="checkin",
        title="Check-in reaction",
        triggers=(
            Trigger("event", "check-in saved after the fixed advice run"),
            Trigger("manual", "test now"),
        ),
        contract=Contract(
            "note", ("summary", "for_date"), max_words=70, safety=True, target="today"
        ),
        prompt="checkin",
        chain=(
            "day_thread",
            "today",
            "recovery",
            "plan_horizon",
            "replies",
            "coach_team",
            "recent_words",
        ),
        writes=("report",),
        approval=("swapping today's session",),
        notes="A check-in saved after the fixed advice run makes a new version of today's "
        "advice a few minutes later (#90), within the daily maximum of updates. One saved "
        "before it is read by the fixed run.",
    ),
    Task(
        id="insight",
        title="Line under a public activity",
        # The Publish tick, a text changed after the insight and the athlete's correction
        # start it too (#114, coach_runner.insight_rewrite).
        triggers=(
            Trigger("event", "activity.ready"),
            Trigger("event", "activity.published"),
            Trigger("event", "workout.published"),
            Trigger("event", "workout.texts_changed"),
            Trigger("event", "insight.correction"),
        ),
        contract=Contract("activity_assessment", ("summary",)),
        prompt="insight",
        chain=("activity", "plan_match", "insight_rewrite", "recent_words"),
        writes=("insight",),
        approval=(),
    ),
    Task(
        id="replan",
        title="Plan revision",
        # #229 phase 3: the season plan follows its inputs. Off until ``[coach_runner]
        # replan`` is switched on (phase 5); until then the trigger only logs.
        triggers=(
            Trigger(
                "event",
                "a race or event, the plan builder settings, a new injury or a missed week "
                "changed, or the athlete commented on a plan revision",
            ),
        ),
        contract=Contract(None),
        prompt="replan",
        chain=(
            "revision",
            "revision_comments",
            "races",
            "plan_horizon",
            "fitness",
            "recent_words",
        ),
        writes=(
            "plan revision from the first affected week (the builder)",
            "fine-tuning inside that revision",
            "answers to revision comments",
        ),
        approval=(),
        notes="Applied at once with a feed entry, a notice, undo and comments (the athlete's "
        "decision of 01-12-2026). Off unless [coach_runner] replan = true.",
    ),
    Task(
        id="chat",
        title="Chat with the AI coach",
        # #382 step 3a: the main chat session. Not a queued job: a message starts a turn in
        # its own lane and the answer streams back (coach_runner.chat).
        triggers=(Trigger("manual", "a message in the chat"),),
        # A chat answer is plain text to the athlete in the chat, not a report entry.
        contract=Contract(None),
        prompt="chat",
        # At hand with every message (#1053), so an ordinary question needs no look-up.
        chain=("day_thread", "today", "recovery", "week", "plan_next_week"),
        writes=(
            "an answer in the chat",
            "what the athlete asks in the chat, through the normal tools (log and undo)",
            "agreements in the AI coach's memory",
            "a knowledge-base change he asks for, applied with undo",
        ),
        approval=(),
        # Its tools are an explicit list (coach_runner.chat.CHAT_TOOLS): diary.write for
        # what the athlete tells about himself, sync to fetch new data when he asks.
        scopes=("plan.propose", "diary.write", "sync", "lab.read", "media.read", "publish"),
        notes="What the athlete asks in the chat is his own request: the writes run as his own "
        "agent's (mcp.roles OWN), so nothing waits in an approval queue; the tools' own "
        "checks stay. One turn at a time per session; a ceiling on tool rounds and output "
        "per turn; the monthly limit holds.",
    ),
    Task(
        id="catch_up",
        title="Catch up a missed report",
        triggers=(Trigger("event", "coach.run_missed"),),
        contract=Contract(None),
        prompt="",
        chain=(),
        writes=("queues today's report once",),
        approval=(),
        requires=(),
        runs="code",
        notes="Only when the window has passed and no run of the day exists.",
    ),
    Task(
        id="plan_review",
        title="Plan review",
        # #61: an independent look at the plan, after the morning advice and only when the
        # plan or the rules changed (coach_runner.plan_review). It reviews, it never coaches.
        triggers=(
            Trigger(
                "event",
                "after the morning advice, when the plan or the rules changed or a week passed",
            ),
        ),
        contract=Contract(None),
        prompt="plan-review",
        chain=(),
        writes=("findings under Waiting for you",),
        approval=(),
        # One call without tools: it can change nothing.
        scopes=(),
        requires=(),
        runs="call",
        notes="Findings are kept on the run and checked against the plan and the rules it was "
        "given; one that names neither is dropped.",
    ),
    Task(
        id="plan_panel",
        title="Internal review",
        # Several models judge a new or rebuilt season plan apart from each other and one
        # brings it together (coach_runner.plan_panel). It reviews, it never coaches.
        triggers=(
            Trigger("event", "after the season plan was built or rebuilt"),
            Trigger("manual", "the athlete asks for it"),
        ),
        contract=Contract(None),
        prompt="panel-chair",
        chain=(),
        writes=("the outcome on the plan page",),
        approval=("a change of the plan: one proposal",),
        scopes=(),
        requires=(),
        runs="call",
        notes="Each judge is a call and a run of its own; a finding that names no session or "
        "week of the plan is dropped, and the chair cannot add one.",
    ),
    Task(
        id="reply",
        title="Reply to a report",
        triggers=(Trigger("event", "reply"),),
        contract=Contract(None),
        prompt="evening",
        chain=("day_thread", "replies", "plan_horizon", "recent_words"),
        writes=("an answer in the thread of the report",),
        approval=(),
        # One call without tools (coach_runner.reply_answer): the model's reply is text only.
        scopes=(),
        requires=(),
        runs="call",
        notes="One short answer in the thread, from one call without tools. A reply also "
        "makes a new version of the current advice (#90), which carries out an approval or "
        "a change; the advice check of #602 never holds a reply back.",
    ),
)

BY_ID = {task.id: task for task in TASKS}


def chain_for(task_id: str) -> tuple[str, ...]:
    """The task's full context: the fixed base, then its own blocks."""
    task = BY_ID[task_id]
    return BASE_CONTEXT + tuple(b for b in task.chain if b not in BASE_CONTEXT)


def daily() -> tuple[str, ...]:
    """The daily advice tasks: their entry carries the structured safety outcome."""
    return tuple(t.id for t in TASKS if t.contract.safety)


def model_ok(task_id: str, capabilities: set[str]) -> bool:
    """A model may run the task only when it has every required capability (tool use)."""
    return set(BY_ID[task_id].requires) <= capabilities


def live() -> tuple[str, ...]:
    """The tasks the runner runs with a model, in registry order."""
    return tuple(t.id for t in TASKS if t.status == "live" and t.runs == "model")


def scheduled() -> tuple[str, ...]:
    """Live tasks on a clock: the reports (entry, mail, schedule settings)."""
    return tuple(
        t.id for t in TASKS if t.status == "live" and any(g.kind == "schedule" for g in t.triggers)
    )


def reports() -> tuple[str, ...]:
    """Live tasks that write a report (an entry that is mailed): on a clock or on an event."""
    return tuple(i for i in live() if "report" in BY_ID[i].writes)


DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def schedule_trigger(task_id: str) -> Trigger | None:
    return next((g for g in BY_ID[task_id].triggers if g.kind == "schedule"), None)


def when(task_id: str, spec: dict[str, Any]) -> str:
    """A scheduled task's moment in words, from its trigger and its settings (#119):
    "every day 07:00", "Sunday 19:44", "the Sunday a plan phase ends: Sunday 20:14"."""
    trigger = schedule_trigger(task_id)
    if "monthday" in spec:
        days = f"day {spec['monthday']} of the month"
    elif sorted(spec.get("days") or []) == list(range(7)):
        days = "every day"
    else:
        days = ", ".join(DAY_NAMES[d] for d in sorted(spec.get("days") or []))
    text = f"{days} {spec['time']}"
    if trigger is not None and trigger.detail not in ("daily", "weekly", "monthly"):
        text = f"{trigger.detail}: {text}"
    return text if spec.get("on", True) else f"{text} (switched off)"


def entry_types() -> dict[str, str]:
    return {i: BY_ID[i].contract.entry_type or i for i in reports()}
