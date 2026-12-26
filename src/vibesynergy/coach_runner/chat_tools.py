"""The tools a chat message pays for (#913): a fixed core, and the rest looked up.

The chat may use every tool in ``chat.function_tools``. Showing all their definitions was the
largest part of a short message, paid again whenever the prompt cache had expired. So the
model is shown the definitions of ``CORE`` (what most messages need and what the chat's prompt
and rules name), what the active function needs on top (``FUNCTION_SHOWN``), and two fixed
tools of the chat's own:

- ``chat_tool_find``: its description lists every other tool with one line; the call gives
  their definitions.
- ``chat_tool_call``: runs one of them. The call is unwrapped (``unwrap``) before anything
  else sees it, so the scopes, the guards, the undo, the log and the page treat it exactly as
  a direct call.

The list of tools never changes within a conversation because of a lookup: tools are the very
start of a request, so adding one would write the whole conversation to the cache again. It
works the same for every provider, as it is plain tool use. A tool outside
``chat.function_tools`` is neither listed nor run.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterable
from typing import Any

from vibesynergy.coach_runner.task_tools import _names

FIND_TOOL = "chat_tool_find"
CALL_TOOL = "chat_tool_call"
MAX_FIND = 5  # definitions in one lookup
LINE_CHARS = 90  # one line per tool in the list
PREFIX = "vibesynergy_"

CORE = _names(
    # the day, the plan and what was done
    "today",
    "day",
    "week",
    "plan",
    "plan_vs_done",
    "plan_check",
    "races",
    "activities",
    "activity",
    "intervals",
    "training_load",
    # the body and what the athlete said
    "recovery",
    "sleep",
    "injuries",
    "notes",
    "limits",
    # any metric, the thresholds, the weather
    "series",
    "thresholds",
    "weather",
    # the knowledge base and the workout library
    "kb_search",
    "kb_get",
    "workout_library",
    # what a message most often asks to do
    "plan_session_set",
    "plan_session_move",
    "plan_session_skip",
    "add_note",
    "log_injury",
    "coach_memory_write",
    "event_add",
    "activity_set_purpose",
    "activity_set_effort",
    # named by the chat's own index of its other sessions
    "chat_history",
)
# What a function's prompt names beyond the core, by function id; its own ``tools`` and
# ``checks`` are always shown.
FUNCTION_SHOWN: dict[str, frozenset[str]] = {
    "race": _names("plan_week_set", "race_add", "race_update"),
    "texts": _names("activity_texts", "activity_publication_preview", "coach_handbook"),
}
# The line in the list where a description's own first words say too little to choose by.
LINES = {
    "activity_publish": "Publish a previewed text on Strava or Garmin, only after his plain yes",
    "lab_results": "His stored lab results with reference ranges; private health data",
    "media_list": "The photos and videos of an activity",
    "media_show": "Look at one photo, or a frame of a video",
    "chat_file": "Look again at a photo or file from the chat, or list them all",
    "anomalies": "Unusual days, values far from the days before",
    "calendar": "Table of a few weeks, one row per day, one column per metric",
    "catalog": "Search the metrics there are: ids, units, coverage",
    "chat_function": "The brief of a chat message sent with a function's form",
    "coach_handbook": "Protocol for outside AI apps; here only for public text rules",
    "coach_state": "His coaching preferences, the coach memory and availability",
    "coach_threshold_propose": "Propose a new threshold (FTP, threshold heart rate, pace)",
    "correlate": "How two daily metrics go together, also with days in between",
    "data_quality": "Check for activities that are double or wrongly linked",
    "distribution": "Histogram and quantiles of a daily metric",
    "events": "New activities and the like, for AI coaches that poll",
    "fitness": "VO2max, fitness age, threshold heart rate and FTP over time",
    "harness_tasks": "The AI coach's own tasks: schedule, switch, model and last run",
    "kb_propose_change": "Change or add to the knowledge base, when he asks or on evidence",
    "manual_add": "Save a weight, blood pressure, girths or an activity he tells you",
    "overview": "What data there is, the last 7 days in short, sync problems",
    "plan_concept": "The concept plans, or one of them in full",
    "plan_concept_check": "Run the plan checks on an open concept",
    "plan_replan_preview": "What a replan by the plan builder would change, without doing it",
    "plan_revisions": "Earlier season plans and why they changed",
    "route_change": "Rename, delete or restore a route that has no workout",
    "route_make": "Make a route without a workout",
    "routes": "His routes and the places to start",
    "sync_status": "When each source last synced, and errors: is data missing or late",
}


def shown(active: Any, allowed: frozenset[str]) -> frozenset[str]:
    """The tools whose definitions the model gets now. ``active``: the active function."""
    if active is None:
        return CORE & allowed
    extra = FUNCTION_SHOWN.get(active.id, frozenset())
    return (CORE | extra | active.tools | frozenset(active.checks)) & allowed


def _line(definition: dict[str, Any]) -> str:
    short = definition["name"].removeprefix(PREFIX)
    if short in LINES:
        return f"- {short}: {LINES[short]}"
    text = " ".join(str(definition["description"]).split())
    text = re.split(r"(?<=[^.][.:;])\s", text, maxsplit=1)[0].rstrip(".:;")
    if len(text) > LINE_CHARS:
        text = text[:LINE_CHARS].rsplit(" ", 1)[0] + " …"
    return f"- {short}: {text}"


def definitions(rest: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The two fixed tools; ``rest``: the definitions that are not shown, sorted by name."""
    listed = "\n".join(_line(d) for d in rest)
    if not listed:
        return []
    return [
        {
            "name": FIND_TOOL,
            "description": (
                "You have more tools than the ones shown in full. This gives the full "
                "description and parameters of the ones you name, at most "
                f"{MAX_FIND} at once; then run them with {CALL_TOOL}, in this same turn. Look "
                "here before you say that something cannot be done or is not known. The "
                f"others (names without {PREFIX}):\n{listed}"
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "names": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_FIND}
                },
                "required": ["names"],
                "additionalProperties": False,
            },
        },
        {
            "name": CALL_TOOL,
            "description": (
                f"Run a tool from the list of {FIND_TOOL}. Read its parameters there first. "
                "name: the tool; arguments: its parameters as an object."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "arguments": {"type": "object", "additionalProperties": True},
                },
                "required": ["name", "arguments"],
                "additionalProperties": False,
            },
        },
    ]


# MCP tools whose short name looks like one of the chat's own tools (``chat_…``).
CHAT_NAMED = frozenset({"chat_file", "chat_function", "chat_history"})


def full_name(name: Any) -> str:
    text = str(name or "").strip()
    own = text.startswith("chat_") and text not in CHAT_NAMED
    return text if own or text.startswith(PREFIX) else PREFIX + text


def find(names: Any, every: Iterable[dict[str, Any]]) -> tuple[str, bool]:
    """``chat_tool_find``: the definitions of the named tools the chat may use."""
    by_name = {d["name"]: d for d in every}
    given = [names] if isinstance(names, str) else names
    wanted = list(dict.fromkeys(full_name(n) for n in given)) if isinstance(given, list) else []
    found = [by_name[n] for n in wanted if n in by_name]
    if not found:
        return "Name one or more tools from the list in this tool's description.", True
    out: dict[str, Any] = {
        "tools": [
            {
                "name": d["name"],
                "description": d["description"],
                "parameters": d["input_schema"],
            }
            for d in found[:MAX_FIND]
        ]
    }
    unknown = [n for n in wanted if n not in by_name]
    if unknown:
        out["unknown"] = unknown
    if found[MAX_FIND:]:
        out["ask_again_for"] = [d["name"] for d in found[MAX_FIND:]]
    return json.dumps(out, ensure_ascii=False, separators=(",", ":")), False


def unwrap(name: str, arguments: Any) -> tuple[str, Any]:
    """The tool a call really means: ``chat_tool_call`` names it, any other call is itself.
    Some models send ``arguments`` as JSON text; it is read as the object it holds."""
    if name != CALL_TOOL or not isinstance(arguments, dict):
        return name, arguments
    inner = arguments.get("arguments")
    if isinstance(inner, str):
        with contextlib.suppress(ValueError):  # the tool box refuses it with a plain line
            inner = json.loads(inner or "{}")
    return full_name(arguments.get("name")), {} if inner is None else inner
