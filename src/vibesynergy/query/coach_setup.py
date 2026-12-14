"""Set up the AI coach from one sentence (#463): the diff and its application.

The athlete types a sentence ("short and friendly advice, in English, no monthly report"); one
model call (``coach_runner.coach_setup``) turns it into a proposal: the profile, humour,
strictness, detail, language and which tasks are on. This module holds what protects the
settings:

- only known values pass; a value that equals the current one is not a change, so the diff
  lists what really moves;
- money, keys and safety are never part of a proposal: the provider, its key, the monthly
  limit, the contact window and the injury check are the athlete's own and are not offered to
  the model, and are refused here even if one is asked for;
- the diff carries the change in monthly cost for the tasks that switch, estimated from what
  the task cost in the last 30 days (unknown for a task that has not run yet);
- applying changes only the lines it is given, one by one, so each line has its own undo (the
  same call with the old value).

Policy changes are versioned in the coach's memory log; task switches are audited like any
setting.
"""

from __future__ import annotations

import json
import re
from typing import Any

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import coach_profiles, coach_tasks
from vibesynergy.store.schema import audit_log

POLICY_CHOICES: dict[str, tuple[str, ...]] = {
    "humour": ("profile", "none", "little", "often"),
    "strictness": ("profile", "gentle", "balanced", "strict"),
    "detail": ("concise", "standard", "detailed"),
    "language": ("auto", "en", "nl"),
}
POLICY_KEYS = ("profile", *POLICY_CHOICES)
TASK_PREFIX = "task:"
# Never switched from a sentence: the check that reacts to pain or an injury is safety.
NOT_BY_AI = ("injury",)

INSTRUCTION = (
    "You set up an AI coach for an athlete from one short message, Dutch or English. Answer with "
    "one JSON object and nothing else. Fields, each only when the message asks for it, else "
    "null: "
    '"profile" is one of the profile slugs below or "" for none; '
    '"humour" is one of: {humour}; "strictness" is one of: {strictness}; '
    '"detail" is one of: {detail}; "language" is one of: {language}; '
    '"tasks_on" and "tasks_off" are lists of task ids from the list below. '
    "Do not touch anything the message does not mention. Never mention or change money, "
    "keys, providers, limits or safety; they are not yours to set. Do not guess.\n"
    "Profiles (slug: name, what it is):\n{profiles}\n"
    "Tasks (id: name, now on or off):\n{tasks}\n"
    "Now: profile {profile}, humour {now_humour}, strictness {now_strictness}, detail "
    "{now_detail}, language {now_language}."
)


def switchable(task: dict[str, Any]) -> bool:
    """A task the athlete can switch: live, with a switch of its own, and not a safety check."""
    return task["status"] == "live" and task["id"] not in NOT_BY_AI and task["id"] != "reply"


def _tasks(rt) -> dict[str, dict[str, Any]]:
    cfg = runner_settings.load(rt)
    rows = coach_tasks.register(cfg.schedule, cfg.tasks)
    return {row["id"]: row for row in rows if switchable(row)}


def current(rt) -> dict[str, Any]:
    """The values a proposal can change, as they are now."""
    values = coach_profiles.policy_values(rt.engine)
    out: dict[str, Any] = {key: values.get(key, "") for key in POLICY_KEYS}
    for task_id, row in _tasks(rt).items():
        out[TASK_PREFIX + task_id] = bool(row["on"])
    return out


def instruction(rt, lang: str) -> str:
    listing = coach_profiles.listing(rt.engine, lang)
    now = current(rt)
    tasks = _tasks(rt)
    return INSTRUCTION.format(
        humour=", ".join(POLICY_CHOICES["humour"]),
        strictness=", ".join(POLICY_CHOICES["strictness"]),
        detail=", ".join(POLICY_CHOICES["detail"]),
        language=", ".join(POLICY_CHOICES["language"]),
        profiles="\n".join(f"- {p['slug']}: {p['name']}, {p['line']}" for p in listing["profiles"])
        or "- (none)",
        tasks="\n".join(
            f"- {task_id}: {row['title']}, {'on' if row['on'] else 'off'}"
            for task_id, row in tasks.items()
        ),
        profile=now["profile"] or "none",
        now_humour=now["humour"],
        now_strictness=now["strictness"],
        now_detail=now["detail"],
        now_language=now["language"],
    )


def _object(text: str) -> dict[str, Any] | None:
    found = re.search(r"\{.*\}", text or "", re.S)
    if not found:
        return None
    try:
        value = json.loads(found.group(0))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _task_ids(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _monthly_cost(report: dict[str, Any], task_id: str) -> float | None:
    """What the task cost per 30 days, from the cost report; None when it has not run."""
    rows = [r for r in report.get("jobs") or [] if r.get("job") == task_id]
    if not rows:
        return None
    days = report.get("days") or 30
    return sum(float(r.get("cost_usd") or 0) for r in rows) * 30 / days


def clean(answer: str, rt, report: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The proposal from the model's answer: ``{"changes": [{"key", "from", "to"}], ...}`` with
    only values that exist and differ from now; None when the answer holds no JSON object."""
    raw = _object(answer)
    if raw is None:
        return None
    now = current(rt)
    known = {p["slug"] for p in coach_profiles.listing(rt.engine)["profiles"]}
    changes: list[dict[str, Any]] = []

    def propose(key: str, value: Any) -> None:
        if key in now and value != now[key] and all(c["key"] != key for c in changes):
            changes.append({"key": key, "from": now[key], "to": value})

    profile = raw.get("profile")
    if isinstance(profile, str) and (profile == "" or profile in known):
        propose("profile", profile)
    for key, allowed in POLICY_CHOICES.items():
        value = raw.get(key)
        if isinstance(value, str) and value in allowed:
            propose(key, value)
    for wanted, ids in ((True, raw.get("tasks_on")), (False, raw.get("tasks_off"))):
        for task_id in _task_ids(ids):
            propose(TASK_PREFIX + task_id, wanted)
    # What the monthly cost does when these tasks switch: unknown for a task that never ran.
    delta = 0.0
    known_cost = True
    for change in changes:
        if not change["key"].startswith(TASK_PREFIX):
            continue
        cost = _monthly_cost(report or {}, change["key"][len(TASK_PREFIX) :])
        if cost is None:
            known_cost = known_cost and not change["to"]
            continue
        delta += cost if change["to"] else -cost
    return {
        "changes": changes,
        "cost_change_usd": round(delta, 2),
        "cost_known": known_cost,
    }


def _audit(rt, action: str, keys: list[str]) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="portal",
                action=action,
                detail={"fields": keys},
                target="coach_setup",
                outcome="ok",
            )
        )


def apply(rt, lines: list[dict[str, Any]], *, undo: bool = False) -> dict[str, Any]:
    """Apply the lines (``{"key", "to"}``) one by one; ``applied`` has each line as it was and
    as it is, so the page can undo exactly that line with the old value. Raises ValueError for
    a line that is not a known setting (money, keys and safety never are)."""
    if not isinstance(lines, list) or not lines:
        raise ValueError("nothing to apply")
    now = current(rt)
    tasks = _tasks(rt)
    policy: dict[str, Any] = {}
    switches: list[tuple[str, bool]] = []
    for line in lines:
        key = line.get("key") if isinstance(line, dict) else None
        to = line.get("to") if isinstance(line, dict) else None
        if not isinstance(key, str) or key not in now:
            raise ValueError(f"cannot set: {key}")
        if key in POLICY_CHOICES:
            if to not in POLICY_CHOICES[key]:
                raise ValueError(f"not a choice for {key}")
            policy[key] = to
        elif key == "profile":
            if not isinstance(to, str):
                raise ValueError("not a profile")
            policy[key] = to
        else:
            if not isinstance(to, bool) or key[len(TASK_PREFIX) :] not in tasks:
                raise ValueError(f"cannot switch: {key}")
            switches.append((key[len(TASK_PREFIX) :], to))
    if policy:
        coach_profiles.choose(rt.engine, policy, actor="portal")
    for task_id, on in switches:
        change = (
            {"schedule": {task_id: {"on": on}}}
            if _scheduled(task_id)
            else {"tasks": {task_id: {"on": on}}}
        )
        try:
            runner_settings.save(rt, change)
        except runner_settings.RunnerSettingsError as exc:
            raise ValueError(str(exc)) from exc
    keys = [line["key"] for line in lines]
    _audit(rt, "coach.setup.undo" if undo else "coach.setup.apply", keys)
    after = current(rt)
    return {"applied": [{"key": k, "from": now[k], "to": after[k]} for k in keys]}


def _scheduled(task_id: str) -> bool:
    return task_id in runner_settings.DEFAULT_SCHEDULE
