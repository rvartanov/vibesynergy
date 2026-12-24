"""#755: after a rebuild the week hours follow what the sessions can hold, a fixed coaching
moment counts its slot (not its steps), and stale week notes are queued for the AI coach.
Synthetic data only."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from test_fixed_honoured_events import _event, _honoured, _plan
from test_replan_task import _season, _today
from test_replan_task import rt as replan_rt  # noqa: F401  (the fixture)

from vibesynergy.coach_runner import replan
from vibesynergy.query import plan_model

MONDAY = date(2031, 1, 6)
THURSDAY = MONDAY + timedelta(days=3)
STEPS_45 = "Group.\n\nMain set\n- 45m Z2 HR"


def _stamped(rt, day: date, steps: str, **stamp) -> None:
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name="Run group",
        sport="Run",
        description=steps,
        reason="made-up",
        author="athlete",
        template={"id": "fixed", "kind": "coaching_session", "moment": None, "counts": False},
    )


def test_a_fixed_moment_counts_its_slot_not_its_steps(runtime) -> None:
    _plan(runtime)
    _event(runtime, repeat=None)
    _stamped(runtime, THURSDAY, STEPS_45)
    findings, _ = _honoured(runtime, {})
    assert findings == []  # the slot is 60 min: the group's steps are shorter


def test_a_session_that_is_no_fixed_moment_keeps_its_own_length(runtime) -> None:
    _plan(runtime)
    _event(runtime, repeat=None)
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=THURSDAY,
        name="Run group",
        sport="Run",
        description=STEPS_45,
        reason="made-up",
        author="athlete",
    )
    findings, _ = _honoured(runtime, {})
    assert len(findings) == 1 and "45 min for 60 min" in findings[0]["seen"]


def test_sessions_follow_the_week_hours_they_can_hold() -> None:
    """Every built week's counted minutes are within the slack of its hours (the hours were
    lowered to what the sessions hold, with the limits note naming it)."""
    import tempfile
    from pathlib import Path

    from test_plan_audit import FAST, SYNTHETIC

    from vibesynergy.query import plan_audit

    case = next(c for c in FAST if c.method == "8020" and not c.expect and c.sport == "run")
    with plan_audit.fresh_install(Path(tempfile.mkdtemp(dir="/tmp")), missing=SYNTHETIC) as rt:
        season, refused, error = plan_audit.build(rt, case)
    assert season is not None, refused or error
    lowered = 0
    for w in season["weeks"]:
        if w["races"] or w["kind"] == "race":
            continue
        detail = w["hours_detail"]
        assert detail["reason"] != "maxima_below_target"
        slack = 5 * max(len(w["sessions"]), 1)
        assert abs(detail["counted_min"] - detail["target_min"]) <= slack + 0.5 or (
            detail["counted_min"] > detail["target_min"]
        )
        lowered += w["hours"] < w["planned_hours"] - 0.1
    assert lowered, "this case has weeks the sessions cannot fill"
    assert any(n["kind"] == "limits" for n in season["notes"])


def test_a_rebuild_queues_the_rewrite_of_stale_week_notes(replan_rt) -> None:  # noqa: F811
    _season(replan_rt)
    monday = _today(replan_rt) + timedelta(days=7 - _today(replan_rt).weekday())
    asked = replan.queue_stale_notes(replan_rt, revision=None, weeks=[monday.isoformat()])
    assert "queued" in asked
    pending = replan.state(replan_rt)["pending"]["changes"]
    # Marked as a rebuild's: that run also checks the rebuilt weeks (#1002).
    assert pending["week_notes"] == {
        "weeks": [monday.isoformat()],
        "rebuilt": [monday.isoformat()],
    }


def test_no_stale_weeks_queue_nothing(replan_rt) -> None:  # noqa: F811
    assert replan.queue_stale_notes(replan_rt, revision=None, weeks=[]) == {
        "queued": False,
        "why": "no_change",
    }
    assert "week_notes" not in (replan.state(replan_rt).get("pending") or {}).get("changes", {})


@pytest.mark.parametrize("kind", ["week_note"])
def test_the_week_note_cause_is_clear(kind) -> None:
    from vibesynergy.query import plan_revision

    assert kind in plan_revision.CLEAR_CAUSES


# --- #788: every change to a week reaches its note --------------------------------------------


def _noted_week(rt) -> date:
    """A plan whose second week has a note; returns that week's Monday."""
    from test_replan_task import _next_monday

    today = _today(rt)
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=today,
        end=today + timedelta(days=7 * 6),
        reason="new season",
        author="athlete",
    )
    monday = _next_monday(today)
    plan_model.set_week(
        rt.engine, week=2, note="# Week\n\nAlleen rustig.", reason="made-up", author="coach"
    )
    return monday


def test_a_hand_edit_queues_the_rewrite_of_the_weeks_note(replan_rt) -> None:  # noqa: F811
    from vibesynergy.query import plan_proposals

    monday = _noted_week(replan_rt)
    out = plan_proposals.execute(
        replan_rt.engine,
        "vibesynergy_plan_session_set",
        {
            "date": (monday + timedelta(days=2)).isoformat(),
            "name": "Easy run",
            "sport": "Run",
            "description": "Main set\n- 30m Z2 HR",
        },
        author="athlete",
        reason="made-up",
        rt=replan_rt,
    )
    assert out["stale_notes"] == [monday.isoformat()]
    pending = replan.state(replan_rt)["pending"]["changes"]
    assert pending["week_notes"] == {"weeks": [monday.isoformat()]}


@pytest.fixture
def batched(replan_rt, monkeypatch):  # noqa: F811
    """The usual rules (the evening moment, one run a day); gives the queued runs."""
    from vibesynergy.coach_runner import schedule

    replan_rt.settings.coach_runner.update(replan_batch=True, replans_per_day=1)
    replan.check(replan_rt)
    queued: list[dict] = []
    monkeypatch.setattr(schedule, "enqueue_item", lambda rt, item: queued.append(item) or 1)
    return queued


def _ready(rt, at: datetime) -> bool:
    from vibesynergy.coach_runner import settings as runner_settings

    return replan.ready(rt, runner_settings.load(rt), at) is not None


def test_small_changes_shortly_after_each_other_start_no_run_each(replan_rt, batched) -> None:  # noqa: F811
    """#942: each hand edit started its own AI run about the same note."""
    from vibesynergy.query import plan_proposals

    monday = _noted_week(replan_rt)
    for offset in (2, 4):
        out = plan_proposals.execute(
            replan_rt.engine,
            "vibesynergy_plan_session_set",
            {
                "date": (monday + timedelta(days=offset)).isoformat(),
                "name": "Easy run",
                "sport": "Run",
                "description": "Main set\n- 30m Z2 HR",
            },
            author="athlete",
            reason="made-up",
            rt=replan_rt,
        )
        assert out["stale_notes"] == [monday.isoformat()]
        assert out["queued"] == {"queued": False, "why": "waits"}
    assert batched == []
    pending = replan.state(replan_rt)["pending"]
    assert pending["changes"]["week_notes"] == {"weeks": [monday.isoformat()]}
    assert not pending.get("now")


# A Wednesday at noon in Amsterdam, and the evening of that day.
NOON = datetime(2031, 1, 8, 11, 0, tzinfo=UTC)
EVENING = datetime(2031, 1, 8, 21, 30, tzinfo=UTC)


def _left_behind(rt, monday: str, at: datetime) -> None:
    replan.queue_stale_notes(rt, revision=None, weeks=[monday], at_once=False, now=at)


def test_this_weeks_note_follows_when_the_changes_are_done(replan_rt, batched) -> None:  # noqa: F811
    """The daily advice reads this note, so it is new before the advice's own wait is over."""
    from vibesynergy.coach_runner import triggers

    _left_behind(replan_rt, "2031-01-06", NOON)
    assert not _ready(replan_rt, NOON + timedelta(minutes=10))
    _left_behind(replan_rt, "2031-01-06", NOON + timedelta(minutes=10))
    assert not _ready(replan_rt, NOON + timedelta(minutes=22))
    assert _ready(replan_rt, NOON + timedelta(minutes=25))  # the longest wait
    assert replan.NOTE_QUIET < replan.NOTE_MAX_WAIT < triggers.MAX_WAIT
    assert batched == []


def test_a_later_weeks_note_waits_for_the_evening(replan_rt, batched) -> None:  # noqa: F811
    _left_behind(replan_rt, "2031-01-13", NOON)
    assert not _ready(replan_rt, NOON + timedelta(hours=2))
    assert _ready(replan_rt, EVENING)
    # On Sunday that week holds tomorrow.
    assert _ready(replan_rt, datetime(2031, 1, 12, 9, 0, tzinfo=UTC))
    assert batched == []


def test_a_week_whose_note_changes_with_it_is_not_stale(replan_rt) -> None:  # noqa: F811
    from vibesynergy.query import plan_proposals

    monday = _noted_week(replan_rt)
    out = plan_proposals.execute(
        replan_rt.engine,
        "vibesynergy_plan_week_set",
        {"week": 2, "note": "# Week\n\nNieuw."},
        author="coach",
        reason="made-up",
        rt=replan_rt,
    )
    assert "stale_notes" not in out
    assert "week_notes" not in (replan.state(replan_rt).get("pending") or {}).get("changes", {})
    assert monday


def test_stale_between_needs_a_note_that_stayed() -> None:
    from vibesynergy.query import plan_revision

    before = {"a": ("note", 5.0, ()), "b": ("note", 5.0, ()), "c": ("", 5.0, ())}
    after = {
        "a": ("note", 5.0, (("2031-01-07", "Run", "run", "x"),)),
        "b": ("new note", 6.0, ()),
        "c": ("", 6.0, ()),
        "d": ("note", 1.0, ()),
    }
    assert plan_revision.stale_between(before, after) == ["a"]
