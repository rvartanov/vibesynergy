"""The week bar's planned total and the total row of "plan against done" are one figure
(#424 phase c): the week targets without optional sessions, else the required sessions;
calendar items (a training you give) add nothing a second time."""

from __future__ import annotations

from datetime import date

from test_plan_own import MONDAY, TUESDAY, _seed, _session

from vibesynergy.query import race_events, schedule, week_progress

SUNDAY = date(2026, 11, 8)


def _totals(runtime) -> tuple[int, float]:
    cal = schedule.calendar(runtime.engine, MONDAY, SUNDAY, TUESDAY)
    prog = week_progress.week_progress(runtime.engine, MONDAY, TUESDAY, raw=None)
    return cal["week_goal_s"][MONDAY.isoformat()], prog["totals"]["goal_s"]


def test_week_bar_total_equals_the_progress_total(runtime) -> None:
    _seed(runtime)  # ride target 3h15, a ride, a run and a swim, no target for run or swim
    # An optional ride (the target counts it in), and a training you give as a calendar item.
    _session(runtime, date(2026, 11, 7), "MTB rit (optioneel) 90'", "Ride", "- 90m Z2 HR")
    race_events.add(
        runtime.engine,
        {
            "kind": "coaching_session",
            "name": "Training geven",
            "date": date(2026, 11, 5),
            "start_time": "19:00",
            "session": {"sport": "run", "duration_min": 60},
        },
        reason="test",
        author="test",
    )
    bar, sigma = _totals(runtime)
    assert bar == round(sigma)
    prog = week_progress.week_progress(runtime.engine, MONDAY, TUESDAY, raw=None)
    by = {x["family"]: x["goal_s"] for x in prog["sports"]}
    # Ride: the target 11700 s minus the optional 5400 s; the run and the swim have no target.
    assert by["ride"] == 11_700 - 5_400
    assert bar == round(sum(v or 0 for v in by.values()))
    # The 60 minutes of the training you give are not added on top of the plan's run.
    assert by["run"] == 2_400
