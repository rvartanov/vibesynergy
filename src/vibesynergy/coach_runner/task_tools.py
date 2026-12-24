"""The tools each task is shown (AI cost proposal, part B: a smaller fixed context).

Before this every coach task was shown every coach tool: about 125 tool definitions and some
160,000 characters, the largest part of each run's fixed context and of its cost. Now the
tasks are grouped into families by what they do, and each family is shown only the tools its
tasks need: what their prompts (``docs/coach-prompts``) and the harness rules
(``coach_runner.prompts``) name, plus a common core to read and to write the coach's own
entries. Tasks of one family share one cached prefix (``coach_runner.caching``), so the
morning run still warms the cache for a check-in.

A tool outside the family is not shown and is refused when called, like an unknown tool. The
insight keeps its own list (``tools.INSIGHT_TOOLS``) and the chat its own
(``chat.CHAT_TOOLS``). Knowledge-base articles are never part of the fixed context: a task
reads one when it needs it, with ``vibesynergy_kb_search`` and ``vibesynergy_kb_get``.
"""

from __future__ import annotations


def _names(*short: str) -> frozenset[str]:
    return frozenset(f"vibesynergy_{name}" for name in short)


# Every coach task: the day, the plan, the body and the coach's own memory, read; the coach's
# own entries, written. The knowledge base is read on request.
READ_CORE = _names(
    "athlete",
    "profile",
    "today",
    "day",
    "week",
    "plan",
    "plan_model",
    "plan_vs_done",
    "plan_check",
    "activities",
    "activity",
    "activity_assessment",
    "activity_texts",  # named by the recent_words block
    "intervals",
    "recovery",
    "sleep",
    "injuries",
    "limits",
    "notes",
    "thresholds",
    "races",
    "events",
    "weather",
    "training_load",
    "fitness",
    "series",
    "trend",
    "explain",
    "catalog",
    "coach_state",
    "coach_entries",
    "coach_handbook",
    "coach_prompt",
    "kb_get",
    "kb_search",
    "kb_rules",
    "changes",
)
WRITE_CORE = _names(
    "coach_write",
    "coach_memory_write",
    "coach_retract",
    "coach_log",
    "change_comment",
    "limit_from_memory",
)
# What the athlete may ask for in a reply or a comment, carried out at once (the harness
# rules): builder settings, races, events and a grounded knowledge-base change.
ON_REQUEST = _names(
    "plan_settings_set",
    "plan_preview",
    "race_add",
    "race_update",
    "race_delete",
    "race_set_priority",
    "event_add",
    "kb_propose_change",
)
# Changing the coming days of the plan (with the athlete's approval, or filling the horizon).
PLAN_DAYS = _names(
    "plan_session_set",
    "plan_session_move",
    "plan_session_skip",
    "plan_target_set",
    "plan_week_set",
    "workout_library",
)

CHAT_START = _names("chat_start")
REPLAN_NOTES = "replan_notes"  # a run's own family, not a task's: the runner picks it

FAMILY_TOOLS: dict[str, frozenset[str]] = {
    # The day's advice: morning, evening, injury, check-in, reply, catch-up.
    "coach": READ_CORE | WRITE_CORE | ON_REQUEST | PLAN_DAYS,
    # Reviews and reports: the week, the month, the block, the race brief.
    "report": READ_CORE
    | WRITE_CORE
    | ON_REQUEST
    | PLAN_DAYS
    | _names(
        "bests",
        "volume",
        "intensity_distribution",
        "prediction_scores",
        "race_predictions",
        "projection",
        "compare_periods",
        "distribution",
        "stats",
    ),
    # Tests and thresholds: the measurement and a threshold proposal.
    "measure": READ_CORE
    | WRITE_CORE
    | ON_REQUEST
    | _names(
        "activity_streams",
        "activity_analyze",
        "threshold_test",
        "coach_threshold_propose",
        "bests",
    ),
    # The plan revision (#229): its tuning, and what the athlete asked in a comment.
    "replan": READ_CORE
    | WRITE_CORE
    | ON_REQUEST
    | _names("revision_tune", "revision_comment", "plan_revisions", "workout_library"),
    # A plan revision that only rewrites week notes after small changes (#1002,
    # ``replan.notes_only``): the weeks, the writing style, the check, what the recent_words
    # block names, and the write.
    REPLAN_NOTES: _names(
        "plan_model",
        "plan_check",
        "kb_get",
        "notes",
        "injuries",
        "activity_texts",
        "revision_tune",
    ),
    # Knowledge-base care.
    "kb": READ_CORE
    | WRITE_CORE
    | ON_REQUEST
    | _names("kb_upsert", "kb_proposals", "kb_notes", "kb_note_add", "kb_note_edit"),
}

TASK_FAMILY: dict[str, str] = {
    "weekly": "report",
    "monthly": "report",
    "block": "report",
    "race": "report",
    "test": "measure",
    "thresholds": "measure",
    "replan": "replan",
    "kb": "kb",
    "insight": "insight",
    "chat": "chat",
}


def family(job: str) -> str:
    """The family of a task: its own tool list and cached prefix. Every other task (the day's
    advice, a reply, a catch-up) is ``coach``."""
    return TASK_FAMILY.get(job, "coach")


def only(fam: str, *, starts: bool = False) -> frozenset[str] | None:
    """The tools a family is shown; None for a family with its own list elsewhere.
    ``starts``: the AI coach inside VibeSynergy has full AI mode (#844), so the day's advice
    may also start a chat message."""
    found = FAMILY_TOOLS.get(fam)
    return found | CHAT_START if found is not None and starts and fam == "coach" else found
