"""VibeSynergy's own MCP tools, called in-process for the model.

The tool box builds the same server as ``/mcp`` (``mcp/server.py``) and calls its
tools directly, so every call runs the same handler, goes through ``vibesynergy.query``, checks
the same scope and lands in the audit log (``actor="mcp"``, client ``coach-runner``) like a
call over HTTP, without leaving the process. The model only sees the tools its scopes allow:
the same as an AI app that coaches (read, coach.write with the knowledge base and the public
insight, plan.write for the plan). The insight run gets a smaller set without diary,
health or earlier coach entries, so private data never reaches a public line (INS-2).
"""

from __future__ import annotations

import inspect
import json
import logging
from collections.abc import Callable, Iterable
from typing import Any

import anyio

from vibesynergy.coach_runner import contract
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.query import private_quotes, public_health, publication_insight

log = logging.getLogger(__name__)

CLIENT_ID = "coach-runner"
LABEL = "AI coach (API)"
COACH_SCOPES = frozenset({"read", "coach.write", "plan.write"})
# ``publish`` because the insight run writes the one public line; its tools are limited to
# INSIGHT_TOOLS, so it cannot publish anything else.
INSIGHT_SCOPES = frozenset({"read", "coach.write", "publish"})
# The insight run reads the activity, the plan and the rules; nothing private. The plan is
# VibeSynergy's own (vibesynergy_plan, vibesynergy_week), never intervals.icu's copy (#111).
INSIGHT_TOOLS = frozenset(
    {
        "vibesynergy_kb_get",
        "vibesynergy_kb_search",
        "vibesynergy_activity_insights",
        "vibesynergy_activity",
        "vibesynergy_intervals",
        "vibesynergy_week",
        "vibesynergy_plan",
        "vibesynergy_thresholds",
        "vibesynergy_coach_write",
    }
)
# Not offered unless a caller asks for it (``ToolBox(also=…)``): fetching from the sources
# and writes outside the coach's role.
NEVER = frozenset(
    {
        "vibesynergy_refresh",
        "vibesynergy_sql",
        "vibesynergy_garmin_retry",
        # The built-in coach answers the chat and writes its summary itself (#643).
        "vibesynergy_chat_reply",
        "vibesynergy_chat_summary_write",
        # Its own chat shows parts itself (``chat_show``); these are for other AI apps (#1056).
        "vibesynergy_show",
        "vibesynergy_show_data",
    }
)
MAX_RESULT_CHARS = 200_000
WRITE_RESULT_CHARS = 20_000
LONG_READS = frozenset({"vibesynergy_chat_file"})
REPEATED_META = frozenset({"freshness", "timezone", "portal_url"})  # the same in every answer
Guard = Callable[[str, dict[str, Any]], str | None]


def _group(engine, activity_id: str) -> str:
    from vibesynergy.query import publication_insight

    try:
        return publication_insight.resolve_link(engine, activity_id)
    except (LookupError, ValueError):
        return activity_id


def insight_guard(
    engine, activity_ids: Iterable[str] | None = None, *, keys: Iterable[str] | None = None
) -> Guard:
    """Only activity assessments, only the event's activities, nothing private in public.
    ``keys``, when given (a redo, #158), are the only idempotency keys the run may use."""
    allowed = {_group(engine, str(a)) for a in activity_ids or ()}
    wanted = sorted(set(keys or ()))

    def check(name: str, arguments: dict[str, Any]) -> str | None:
        if name != "vibesynergy_coach_write":
            return None
        if arguments.get("entry_type") != "activity_assessment":
            return "In this run only entry_type activity_assessment may be written."
        if allowed and _group(engine, str(arguments.get("activity_id") or "")) not in allowed:
            return f"Only these activities belong to this run: {', '.join(sorted(allowed))}."
        if wanted and str(arguments.get("idempotency_key") or "") not in wanted:
            return (
                "This run replaces an existing insight: write it with idempotency_key "
                + " or ".join(f'"{k}"' for k in wanted)
                + "."
            )
        line = str(arguments.get("public_insight") or "")
        for group in sorted(allowed):
            why = private_quotes.refusal(engine, group, line)
            if why:
                return f"public_insight {why}"
        if publication_insight.private(line, engine):
            return (
                f"public_insight {public_health.REFUSED} Rewrite it about the session only, or "
                "leave the insight out."
            )
        return None

    return check


def kb_guard() -> Guard:
    """Knowledge-base care (task 18): changes only through vibesynergy_kb_propose_change,
    applied at once when grounded (#236), else a proposal the athlete approves."""

    def check(name: str, arguments: dict[str, Any]) -> str | None:
        if name == "vibesynergy_kb_upsert":
            return (
                "In this run the knowledge base is not written directly. Use "
                "vibesynergy_kb_propose_change: with requested_by_athlete and request_ref, or "
                "a basis, it applies at once with an entry the athlete can undo; without, the "
                "athlete approves it."
            )
        return None

    return check


# The replan task (#229 phase 3) may write only these: the tuning of its revision, and a KB
# rule that is missing, as a proposal the athlete approves.
REPLAN_WRITES = frozenset({"vibesynergy_revision_tune", "vibesynergy_kb_propose_change"})
# A builder setting, race or event the athlete asked for in a comment on a revision (#245):
# carried out at once, into this run's revision, with comment:<id> as the request.
REPLAN_ON_REQUEST = frozenset(
    {
        "vibesynergy_plan_settings_set",
        "vibesynergy_race_add",
        "vibesynergy_event_add",
        "vibesynergy_race_update",
        "vibesynergy_race_delete",
        "vibesynergy_race_set_priority",
    }
)


def replan_guard() -> Guard:
    """Schema herzien: the plan changes only through the run's revision (one entry, one
    notice, one undo); every other write tool is refused with what to use instead. A
    setting, race or event the athlete asked for in a comment goes into that same revision
    (#245)."""
    from vibesynergy.mcp.roles import WRITE_POLICY

    def check(name: str, arguments: dict[str, Any]) -> str | None:
        if name in REPLAN_ON_REQUEST:
            ref = str(arguments.get("request_ref") or "")
            if arguments.get("requested_by_athlete") and ref.startswith("comment:"):
                return None
            return (
                f"In this run {name} is used only for what the athlete asked in a comment: "
                "pass requested_by_athlete=true and request_ref comment:<id>. Never change his "
                "settings, races or events on your own."
            )
        if name in WRITE_POLICY and name not in REPLAN_WRITES:
            return (
                f"In this run {name} is not used. Change the plan with "
                "vibesynergy_revision_tune (sessions, weeks, targets, and answers to the "
                "athlete's comments); it goes into this run's revision, applied at once. "
                "Propose a missing KB rule with vibesynergy_kb_propose_change."
            )
        return None

    return check


def _compact(text: str) -> str:
    """Tool envelopes are pretty-printed JSON; the model reads compact JSON just as well."""
    try:
        return json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":"))
    except ValueError:
        return text


def _shrink_check(text: str, limit: int) -> str:
    """The plan check of a whole season is far longer than a tool result may be: cut as text
    it would no longer be JSON. Here it is made smaller without losing what the model needs
    to fix findings: the Dutch sentence goes (the English one says the same), and the rule
    text and its source, which repeat per finding, move to one ``rules`` map by id. When that
    is still too long, the findings that do not fit are counted per check and week
    (``more``), always as valid JSON."""
    try:
        env = json.loads(text)
    except ValueError:
        return text
    data = env.get("data") if isinstance(env, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        return text
    rules: dict[str, dict[str, Any]] = {}
    slim: list[dict[str, Any]] = []
    for f in data["findings"]:
        if not isinstance(f, dict):
            continue
        rule = rules.setdefault(str(f.get("id")), {})
        for key in ("check", "rests_on"):
            if f.get(key) is not None:
                rule.setdefault(key, f[key])
        found = f.get("found")
        item = {k: v for k, v in f.items() if k not in ("check", "rests_on", "found")}
        item["found"] = found.get("en") if isinstance(found, dict) else found
        slim.append(item)
    data["findings"], data["rules"] = slim, rules

    # The check's other long lists (what was not checked, and the like) give way first, to
    # a quarter of the limit, longest first, with what was left out counted; the findings are
    # what the model fixes.
    others: dict[str, int] = {}
    lists = sorted(
        (k for k, v in data.items() if isinstance(v, list) and k != "findings"),
        key=lambda k: -len(json.dumps(data[k], default=str)),
    )

    def dump() -> str:
        if others:
            data["more"] = {**(data.get("more") or {}), **others}
        return json.dumps(env, ensure_ascii=False, separators=(",", ":"))

    def shorten(budget: int) -> str:
        out = dump()
        for key in lists:
            items = list(data[key])
            keep = len(items)
            while len(out) > limit and keep > 0 and len(json.dumps(data[key])) > budget:
                keep = min(keep - 1, keep * 3 // 4)
                data[key] = items[:keep]
                others[f"{key}_not_shown"] = len(items) - keep
                out = dump()
        return out

    out = shorten(limit // 4)
    shown = len(slim)
    while len(out) > limit and shown > 0:
        shown = min(shown - 1, shown * 3 // 4)  # fewer until it fits
        left: dict[str, int] = {}
        for f in slim[shown:]:
            where = f.get("where") if isinstance(f.get("where"), dict) else {}
            key = f"{f.get('id')} week {where.get('week', '-')}"
            left[key] = left.get(key, 0) + 1
        data["findings"] = slim[:shown]
        data["more"] = {
            "findings_not_shown": len(slim) - shown,
            "per_check_and_week": left,
            "note": "Fix these first and check again; the rest then shows.",
        }
        ids = {f.get("id") for f in slim[:shown]}
        data["rules"] = {k: v for k, v in rules.items() if k in ids}
        out = dump()
    # Still too long (a small limit, such as the chat's): the count per check and week
    # becomes a count per check, and the other lists give way altogether.
    if len(out) > limit and isinstance(data.get("more"), dict):
        per_check: dict[str, int] = {}
        for key, n in (data["more"].get("per_check_and_week") or {}).items():
            name = key.split(" week ")[0]
            per_check[name] = per_check.get(name, 0) + n
        data["more"]["per_check_and_week"] = per_check
        out = dump()
    if len(out) > limit:
        out = shorten(0)
    return out


def slim_schema(schema: Any, *, required: bool = True) -> Any:
    """A tool's input schema without what only repeats itself (#913): the generated titles
    (a parameter's own name again), and the null form of an optional parameter whose default
    is null, which means the same as leaving it out. Names, types, enums, other defaults and
    the required list stay, and the server still takes null. ``required``: whether this
    parameter must be given."""
    if not isinstance(schema, dict):
        return schema
    out = {k: v for k, v in schema.items() if not (k == "title" and isinstance(v, str))}
    if isinstance(out.get("properties"), dict):
        needed = out.get("required") or []
        out["properties"] = {
            name: slim_schema(part, required=name in needed)
            for name, part in out["properties"].items()
        }
    if isinstance(out.get("$defs"), dict):
        out["$defs"] = {name: slim_schema(part) for name, part in out["$defs"].items()}
    for key in ("items", "additionalProperties"):
        if key in out:
            out[key] = slim_schema(out[key])
    if isinstance(out.get("anyOf"), list):
        forms = [slim_schema(part) for part in out["anyOf"]]
        if not required and out.get("default", "") is None:
            left = [part for part in forms if part != {"type": "null"}]
            if left and len(left) < len(forms):
                forms = left
                del out["default"]
        if len(forms) == 1:
            del out["anyOf"]
            out = {**forms[0], **out}
        else:
            out["anyOf"] = forms
    return out


COMPACT = {"vibesynergy_plan_concept_check": _shrink_check}


class ToolBox:
    def __init__(
        self,
        rt,
        scopes: frozenset[str],
        *,
        only: frozenset[str] | None = None,
        guard: Guard | None = None,
        run: dict[str, Any] | None = None,
        offer: frozenset[str] | None = None,
        role: str | None = None,
        max_result_chars: int = MAX_RESULT_CHARS,
        also: frozenset[str] = frozenset(),
        meta_once: bool = False,
    ) -> None:
        from vibesynergy.mcp.server import shared_server

        self._server = shared_server(rt)
        self._scopes = scopes
        self._guard = guard
        # The harness run these calls belong to (task, day, stamp): the write tools read it
        # to apply the task's contract and stamp the entry (coach_runner.contract).
        self._run = run
        # The connection's role for these calls (``mcp.roles``), when the caller fixes it:
        # the chat (#382) acts on the athlete's own request, so its writes run as his own
        # agent's. None: the stored role of the AI coach inside VibeSynergy.
        self._role = role
        self._max_result_chars = max(1000, int(max_result_chars))
        by_scope: dict[str, str] = self._server.vibesynergy_tool_scopes
        # ``also``: tools of ``NEVER`` this caller offers on purpose (the chat: fetching new
        # data now, when the athlete asks).
        never = NEVER - also
        self._allowed = {
            name
            for name, scope in by_scope.items()
            if scope in scopes and name not in never and (only is None or name in only)
        }
        # What the model is shown (#260): the tool definitions of the shared cached prefix,
        # the same for every task of a family (``caching.offer_scopes``), so a morning run
        # warms the cache for a check-in. A tool shown but outside this task's own scopes is
        # refused when called, exactly as an unknown one.
        offered = scopes | (offer or frozenset())
        self._offered = {
            name
            for name, scope in by_scope.items()
            if scope in offered and name not in never and (only is None or name in only)
        } | self._allowed
        # ``meta_once`` (every run and chat turn, #913): what every answer repeats
        # (``REPEATED_META``) is given the first time and again only when it changed.
        self._meta: dict[str, Any] | None = {} if meta_once else None
        self._given: dict[str, Any] = {}  # of the running call; kept once it is not cut
        self.calls: list[str] = []
        self.crashed: list[str] = []  # tools that crashed, for the failure warning

    def forget_meta(self) -> None:
        """The conversation was rebuilt without the earlier answers: give everything again."""
        if self._meta is not None:
            self._meta = {}

    def _compact(self, text: str) -> str:
        """``_compact``, without the part of ``meta`` this box already gave."""
        if self._meta is None:
            return _compact(text)
        try:
            found = json.loads(text)
        except ValueError:
            return text
        meta = found.get("meta") if isinstance(found, dict) else None
        if isinstance(meta, dict):
            for key in REPEATED_META & meta.keys():
                if key in self._meta and self._meta[key] == meta[key]:
                    del meta[key]
                else:
                    self._given[key] = meta[key]
        return json.dumps(found, ensure_ascii=False, separators=(",", ":"))

    @property
    def names(self) -> list[str]:
        return sorted(self._allowed)

    def is_write(self, name: str) -> bool:
        """Whether the tool changes state (its scope is not a read scope): the loop guard
        counts a new write as progress, a repeated one not (#382 step 3c)."""
        from vibesynergy.mcp.scopes import READ_SCOPES

        scope = self._server.vibesynergy_tool_scopes.get(name)
        return scope is not None and scope not in READ_SCOPES

    def definitions(self) -> list[dict[str, Any]]:
        """Tool definitions for the Messages API, sorted by name so the prefix (and the
        prompt cache) stays byte-identical between runs. The schemas are slimmed
        (``slim_schema``): every call pays for them. An AI app over MCP gets them whole."""
        tools = anyio.run(self._server.list_tools)
        out = []
        for item in sorted(tools, key=lambda t: t.name):
            if item.name not in self._offered:
                continue
            out.append(
                {
                    "name": item.name,
                    # Python 3.12 keeps the indentation of a docstring; nobody pays for it.
                    "description": inspect.cleandoc(item.description or item.name).strip(),
                    "input_schema": slim_schema(item.input_schema),
                }
            )
        return out

    def call(self, name: str, arguments: Any) -> tuple[str, bool]:
        """Run one tool. Returns (text for the model, is_error). Never raises."""
        from mcp.server.mcpserver.exceptions import ToolError

        self.calls.append(name)
        if name not in self._allowed:
            if name in self._offered:
                return f"The tool {name} is not available in this task.", True
            return f"Unknown tool {name!r}.", True
        if not isinstance(arguments, dict):
            return "Tool input must be a JSON object.", True
        if self._guard and (problem := self._guard(name, arguments)):
            return problem, True
        tokens = set_connection(CLIENT_ID, scopes=self._scopes, label=LABEL, role=self._role)
        under = contract.set_run(self._run)
        try:
            result = anyio.run(self._server.call_tool, name, arguments)
        except ToolError as exc:
            return str(exc), True
        except Exception as exc:  # a crash stays in the log; the model gets a short note
            log.exception("coach runner tool %s crashed", name)
            if name not in self.crashed:
                self.crashed.append(name)
            return f"The tool {name} failed ({type(exc).__name__}).", True
        finally:
            contract.reset_run(under)
            reset_connection(tokens)
        self._given = {}
        parts = [
            self._compact(str(getattr(block, "text", "")))
            for block in getattr(result, "content", ())
            if getattr(block, "type", "") == "text"
        ]
        text = "\n".join(parts) or "{}"
        limit = self._max_result_chars
        if self.is_write(name) or name in LONG_READS:
            # A write result is read back as JSON (its undo, its link, the findings): it keeps
            # the earlier, larger limit even when the chat's limit for reads is small. A file
            # comes in pieces that fit in it.
            limit = max(limit, WRITE_RESULT_CHARS)
        if name in COMPACT and len(text) > limit:
            text = COMPACT[name](text, limit)
        if len(text) > limit:
            text = (
                text[:limit]
                + "\n[cut: the result was longer; ask for a shorter period or fewer points]"
            )
        elif self._meta is not None:
            self._meta |= self._given
        return text, bool(getattr(result, "is_error", False))
