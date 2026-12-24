"""#1002: a run that only rewrites week notes after small plan changes is shown few tools and
reads only what a note needs; a rebuild keeps the full run. The model is a scripted fake; the
plan is synthetic."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import pytest
from test_coach_runner import FakeModel, done, tool_use
from test_replan_task import _next_monday, _season, _today, rt  # noqa: F401

from vibesynergy.coach_runner import replan, runner, task_tools
from vibesynergy.query import plan_model

NOTE = "# Rustige week\nHoud het rustig."


def _payload(monday: date, **extra: Any) -> dict[str, Any]:
    weeks = [monday.isoformat()]
    return {"changes": {"week_notes": {"weeks": weeks, **extra}}}


def _run(rt, model: FakeModel, payload: dict[str, Any]):  # noqa: F811
    result = runner.run(
        rt, "replan", "replan-notes", _today(rt), trigger="replan", payload=payload, client=model
    )
    assert result.status == "done", result.error
    return result


def _shown(model: FakeModel) -> set[str]:
    return {t["name"] for t in model.requests[0]["tools"]}


def test_a_note_rewrite_is_a_small_run_that_writes_the_note(rt) -> None:  # noqa: F811
    _season(rt)
    monday = _next_monday(_today(rt))
    tune = tool_use(
        "vibesynergy_revision_tune",
        {"reason": "Notitie klopt weer.", "weeks": [{"monday": monday.isoformat(), "note": NOTE}]},
    )
    model = FakeModel(tune, done("Klaar."))
    result = _run(rt, model, _payload(monday))
    assert _shown(model) == task_tools.FAMILY_TOOLS[task_tools.REPLAN_NOTES]
    week = plan_model.view(rt.engine, monday, monday + timedelta(days=6))["weeks"][0]
    assert week["note"] == NOTE
    first = model.requests[0]["messages"][0]["content"]
    assert "hours_detail" in first and "alleen coach-writing-style" in first
    cache = runner.get_run(rt, "replan", "replan-notes")["harness"]["cache"]
    assert result.run_id and cache["family"] == task_tools.REPLAN_NOTES


def test_after_a_rebuild_the_ai_coach_keeps_the_full_run(rt) -> None:  # noqa: F811
    _season(rt)
    monday = _next_monday(_today(rt))
    model = FakeModel(done("Klaar."))
    _run(rt, model, _payload(monday, rebuilt=[monday.isoformat()]))
    assert _shown(model) >= {"vibesynergy_workout_library", "vibesynergy_kb_search"}
    first = model.requests[0]["messages"][0]["content"]
    # How the totals add up is said here too; the method is still read.
    assert "hours_detail" in first and "alleen coach-writing-style" not in first


def test_the_small_run_starts_with_a_fraction_of_the_tool_text(rt) -> None:  # noqa: F811
    _season(rt)
    monday = _next_monday(_today(rt))
    sizes = []
    for n, extra in enumerate(({}, {"rebuilt": [monday.isoformat()]})):
        model = FakeModel(done("Klaar."))
        payload = _payload(monday, **extra)
        runner.run(rt, "replan", f"size-{n}", _today(rt), payload=payload, client=model)
        sizes.append(len(json.dumps(model.requests[0]["tools"])))
    assert sizes[0] * 4 < sizes[1], sizes


@pytest.mark.parametrize(
    ("weeks", "large", "rebuilt"),
    [(1, False, False), (2, False, False), (3, False, True), (1, True, True)],
)
def test_a_change_of_many_weeks_or_a_concept_keeps_the_full_run(
    rt,  # noqa: F811
    monkeypatch,
    weeks,
    large,
    rebuilt,
) -> None:
    from vibesynergy.query import plan_revision

    first = _next_monday(_today(rt))
    stale = [(first + timedelta(days=7 * n)).isoformat() for n in range(weeks)]
    monkeypatch.setattr(plan_revision, "stale_between", lambda before, after: stale)
    watch = replan.watch_notes(rt)
    assert watch is not None
    watch.finish(large=large)
    found = replan.state(rt)["pending"]["changes"]
    assert found["week_notes"]["weeks"] == stale and ("rebuilt" in found["week_notes"]) is rebuilt
    assert replan.notes_only({"cause": replan.cause_of(rt, found, {})}) is not rebuilt


@pytest.mark.parametrize(
    "more",
    [
        {"requests": ["Maak donderdag rustig."]},
        {"comments": [3]},
        {"interrupted": {"revision": 4}},
        {"builder": {"flags": []}},
        {"limits": {"revision": 5}},
    ],
)
def test_anything_else_to_do_is_a_full_run(more) -> None:
    item = {"kind": "week_note", "weeks": ["2030-01-07"], "rebuilt": False}
    prepared: dict[str, Any] = {"cause": {"kinds": ["week_note"], "items": [item]}}
    assert replan.notes_only(prepared)
    assert not replan.notes_only({**prepared, **more})
    trigger = {"kind": "trigger", "action": "tune"}
    assert not replan.notes_only({"cause": {"items": [item, trigger]}})
    assert not replan.notes_only(None)
