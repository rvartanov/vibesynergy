"""The replan builder as a tool (#643): the same deterministic step the built-in AI coach's
replan task starts with, for an AI agent over MCP.

The built-in replan task (``coach_runner.replan``) first runs the season engine
(``plan_builder.apply``) from the first affected week, as one plan revision with its cause,
notice and undo, and only then lets the model fine-tune that revision. This module is that
first step on its own, without a pending change and without a model:

- ``preview``: a dry run of the engine from a day on (``vibesynergy_plan_replan_preview``).
  Nothing is written. It answers like the builder preview (``plan_changes.preview``): per week
  phase, kind and hours before and after, the sessions added, moved, changed or taken out, and
  the warnings.
- ``apply``: the same run for real (``vibesynergy_plan_replan_apply``), as one plan revision.
  The tool goes through the plan gate like every plan write (``plan_proposals``): the athlete's
  own agent writes, the primary AI coach needs ``approval_id``, an advisory one proposes. A
  whole-season rebuild is never applied from a chat agreement.

Both take ``release_agreed`` (default false). A settings change does not reach weeks the
athlete agreed to (``plan_builder.merge``); when he says he wants them adapted, this builds
those weeks again too: the weeks agreed through a plan revision. His own single edits and
hand-made sessions stay. The preview lists the agreed weeks that would change (``released``).
The primary AI coach writes it at once only with ``requested_by_athlete`` and ``request_ref``
(his words), like a settings change; anything else is a proposal.

The engine reads the builder settings, the races, the limits and the recent training; it
changes no setting and no race. The AI agent fine-tunes the revision afterwards with the plan
tools. The once-a-day batching of the built-in runner (``replan.due``) is a cost rule for API
runs: it decides when a ``coach.due`` of the task ``replan`` appears in the trigger inbox
(``trigger_inbox``), not whether an agent may apply.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy import Engine

log = logging.getLogger(__name__)

CAUSE_KIND = "disruption"  # a clear cause: the agent's own reason is the text
LIST_KEPT = 40


def first_day(today: date, from_day: date | None) -> date:
    """The day the engine rebuilds from: ``from_day``, else next Monday (the rule of a
    settings change). Never in the past."""
    from vibesynergy.query import plan_changes

    if from_day is None:
        return plan_changes.next_monday(today)
    if from_day < today:
        raise ValueError("from_date is in the past: the plan is rebuilt from today on")
    return from_day


def last_day(first: date, to_day: date | None) -> date | None:
    """The last day of a local replan (#807): ``to_day``, never before ``first``; None builds
    on to the end of the season. Sessions after it stay as stored."""
    if to_day is None:
        return None
    if to_day < first:
        raise ValueError("to_date is before the day the replan starts from")
    return to_day


def cause(reason: str, request: str | None = None) -> dict[str, Any]:
    """The revision's cause: the reason given, as a disruption."""
    text = " ".join((reason or "").split())
    if not text:
        raise ValueError("a reason is required")
    return {
        "kind": CAUSE_KIND,
        "kinds": [CAUSE_KIND],
        "text": text[:300],
        "items": [{"kind": CAUSE_KIND, "text": text[:300]}],
        **({"request": request} if request else {}),
    }


def preview(
    engine: Engine,
    data_dir: Any,
    today: date,
    *,
    from_day: date | None = None,
    release_agreed: bool = False,
    to_day: date | None = None,
    lighter: bool = False,
) -> dict[str, Any]:
    """What a replan from ``from_day`` would do to the season plan: a dry run of the one
    engine, nothing written. ``to_day`` (#807): a local replan; later sessions stay as stored
    and what the build would change there is named. ``error`` says why there is nothing to
    show (no plan, no race)."""
    from vibesynergy.query import horizon, plan_builder, plan_changes, plan_goal, plan_model

    first = first_day(today, from_day)
    until = last_day(first, to_day)
    horizon_end = horizon.window(data_dir, today)[1]
    out: dict[str, Any] = {
        "plan": plan_model.current_plan_id(engine) is not None,
        "error": None,
        "blocked": None,  # what falls short of the goal: such a plan is not stored
        "from_day": first.isoformat(),
        "to_day": until.isoformat() if until else None,
        "horizon_end": horizon_end.isoformat(),
        "release_agreed": release_agreed,
        "released": [],
        "counts": {"weeks": 0, "targets": 0, "sessions": 0},
        "sessions": {"added": 0, "moved": 0, "changed": 0, "removed": 0},
        "weeks": [],
        "warnings": [],
        "start_point": None,
        "blocks": [],
    }
    if not out["plan"]:
        out["error"] = "there is no plan yet: create one with `vibesynergy plan create`"
        return out
    try:
        done = plan_builder.apply(
            engine,
            data_dir,
            today,
            reason="preview",
            author="preview",
            cause={"kind": CAUSE_KIND},
            from_day=first,
            horizon_end=horizon_end,
            dry_run=True,
            release_agreed=release_agreed,
            until=until,
            whole=until is None,
            lighter=lighter,
        )
    except ValueError as exc:  # no race chosen: nothing to build; or no whole plan
        out["error"] = str(exc)
        if isinstance(exc, plan_goal.NotWhole):
            out["blocked"] = exc.public()
        return out
    season = done.get("season") or {}
    out["start_point"] = season.get("start_point")
    out["blocks"] = season.get("blocks") or []
    plan_changes._summarise(engine, today, out, done)  # pyright: ignore[reportPrivateUsage]
    out["warnings"] = plan_changes._warnings(  # pyright: ignore[reportPrivateUsage]
        done["flags"], plan_changes.plan_language(data_dir)
    )
    out["released"] = _released(done.get("released"), out["weeks"])
    return out


def _released(released: list[dict[str, Any]] | None, weeks: list[dict[str, Any]]) -> list[Any]:
    """The agreed weeks a release would change: the lines of ``weeks`` of those weeks (an
    agreed week the build leaves as it is, is not listed)."""
    mondays = {r["monday"] for r in released or []}
    return [w for w in weeks if w["monday"] in mondays]


def apply(
    engine: Engine,
    data_dir: Any,
    today: date,
    *,
    reason: str,
    author: str,
    from_day: date | None = None,
    request: str | None = None,
    release_agreed: bool = False,
    to_day: date | None = None,
    lighter: bool = False,
) -> dict[str, Any]:
    """Run the engine from ``from_day`` (to ``to_day`` when given, #807) for real: one plan
    revision with the reason as its cause, its notice and its undo. Raises ``ValueError`` (no
    plan, no race, a past day). ``lighter``: the athlete chose the weeks that follow on what
    was done, also when the goal is then out of reach (``plan_builder.apply``)."""
    from vibesynergy.query import horizon, plan_builder, plan_changes

    first = first_day(today, from_day)
    until = last_day(first, to_day)
    done = plan_builder.apply(
        engine,
        data_dir,
        today,
        reason=reason,
        author=author,
        cause=cause(reason, request),
        from_day=first,
        horizon_end=horizon.window(data_dir, today)[1],
        release_agreed=release_agreed,
        until=until,
        whole=until is None,
        lighter=lighter,
    )
    out: dict[str, Any] = {
        "written": True,
        "revision": done.get("revision"),
        "version": done.get("version"),
        "from_day": first.isoformat(),
        "to_day": until.isoformat() if until else None,
        "counts": done.get("counts"),
        "warnings": plan_changes._warnings(  # pyright: ignore[reportPrivateUsage]
            done.get("flags") or [], plan_changes.plan_language(data_dir)
        ),
        "kept": (done.get("kept") or [])[:LIST_KEPT],
        "release_agreed": release_agreed,
        "released": [r["monday"] for r in done.get("released") or []],
        "season": done.get("season"),
        # Weeks whose note describes another week now: the AI coach rewrites them (#755).
        "stale_notes": sorted(
            {
                str(w)
                for flag in done.get("flags") or []
                if flag.get("kind") == "week_note_stale"
                for w in flag.get("weeks") or []
            }
        ),
    }
    if out["revision"]:
        out["findings"] = _findings(engine, data_dir, int(out["revision"]))
    return out


def _findings(engine: Engine, data_dir: Any, revision: int) -> dict[str, Any]:
    """The plan checks on the weeks the revision touched: information for the agent to
    weigh, never a refusal. Never raises."""
    from vibesynergy.query import plan_checks

    try:
        found = plan_checks.check(engine, data_dir, revision=revision)
    except Exception as exc:  # findings inform; they never stand in the way of a write
        log.warning("replan: the plan checks did not run", exc_info=True)
        return {"findings": [], "error": f"the plan checks did not run: {type(exc).__name__}"}
    return {"findings": found["findings"], "counts": found.get("counts"), "weeks": found["weeks"]}
