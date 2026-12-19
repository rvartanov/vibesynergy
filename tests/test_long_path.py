"""#732: the long-session path of a season.

The longest long session so far carries over a race week, the long session's ``reach`` (a
share of the method maximum, in the KB) is where its build-up ends at least, the brick run
grows with the phase (``grow`` with ``phases`` in ``[limits.run.brick]``), and a sport does
not start far below its recent average (``[recent] sport_floor``). The plan audit checks each
(``long.reaches_max``, ``brick.grows``, ``sport.recent_floor``).

Synthetic data only: made-up activities, limits and settings."""

from __future__ import annotations

from datetime import timedelta
from itertools import pairwise
from types import SimpleNamespace
from typing import Any

from test_long_sessions import LIMITS, SPLIT, TODAY, _draft, _role, _season_kb, _settings
from test_long_sessions import kb as kb
from test_long_start import _notes, _weeks
from test_recent_start import RECENT

from vibesynergy.query import plan_builder, plan_invariants, season_method

FLOOR = RECENT.replace(
    "test_fresh_weeks = 6", "test_fresh_weeks = 6\nsport_floor = 0.8\nsport_floor_weeks = 4"
)


def _frame(kinds: list[tuple[str, int]]) -> list[dict[str, Any]]:
    return [
        {
            "monday": TODAY + timedelta(days=7 * i),
            "kind": kind,
            "phase": "build",
            "segment": segment,
        }
        for i, (kind, segment) in enumerate(kinds)
    ]


def test_the_step_counts_from_the_longest_one_across_a_race_week() -> None:
    table = season_method.parse(
        "```toml\n[limits.run.long]\nmin = 30\nmax = 200\ngrow = { step = 20 }\n```"
    )["limits"]
    frame = _frame([("load", 0)] * 3 + [("race", 0)] + [("load", 1)] * 2)
    longs = plan_builder.LongSessions(table, None, frame, None, {"run": 60})
    for i, minutes in ((0, 60), (1, 80), (2, 100)):
        longs.week(i)
        longs.bounds("run", "long", i)
        longs.done(i, [{"sport": "run", "role": "long", "minutes": minutes}])
    # After the race week the step still counts from 100, not from nothing.
    longs.week(4)
    _least, most = longs.bounds("run", "long", 4)
    assert most == 120


def test_reach_is_where_the_build_up_ends_at_least() -> None:
    def target(extra: str) -> float | None:
        table = season_method.parse(
            "```toml\n[limits.run.long]\nmin = 30\nmax = 200\n"
            f"grow = {{ weeks = 3, from = 0.5, to = 0.7 }}\n{extra}\n```"
        )["limits"]
        frame = _frame([("load", 0)] * 4)
        return plan_builder.grow_target(table, "run", "long", ["default"], None, frame, 3)

    assert target("") == 200 * 0.7
    assert target("reach = 0.9") == 200 * 0.9
    assert target("reach = 0.5") == 200 * 0.7  # never lowers the rule's own end


def test_the_brick_run_grows_with_the_phase(kb) -> None:
    _settings(kb, method="friel")
    season = _draft(kb)
    bricks = [
        found[0]["minutes"]
        for w in season["weeks"]
        if w["kind"] == "load" and (found := _role(w, "run", "brick"))
    ]
    assert len(bricks) >= 4
    assert bricks[-1] > bricks[0] and bricks[-1] <= 45
    assert all(b - a >= -5 for a, b in pairwise(bricks)), bricks
    ctx = SimpleNamespace(engine=kb.engine)
    case = SimpleNamespace(id="synthetic", distance="full", sport="triathlon")
    assert (
        plan_invariants._brick_grows(ctx, case, season, None, season_method.load(kb.engine)) == []
    )


def test_a_sport_floor_lifts_a_sport_that_starts_far_below_its_recent_average(kb) -> None:
    def build(body: str) -> dict[str, Any]:
        _season_kb(kb, body)
        _settings(kb, recent=True, strength=False, hours_min=6, hours_max=20)
        return _draft(kb)

    _weeks(kb, "running", [90] * 4, extra=150)  # four hours a week of running
    _weeks(kb, "cycling", [90] * 4, extra=30)
    _weeks(kb, "lap_swimming", [30] * 4)
    without = build(SPLIT + LIMITS + RECENT)
    first = next(w for w in without["weeks"] if w["kind"] == "load")
    run = sum(s["minutes"] for s in first["sessions"] if s["sport"] == "run")
    assert run < 0.8 * 240 - 15  # the method's split alone starts running far below

    ctx = SimpleNamespace(engine=kb.engine)
    case = SimpleNamespace(id="synthetic", distance="full", sport="triathlon")
    rule = {**season_method.load(kb.engine)}
    rule["recent"] = {**rule["recent"], "sport_floor": 0.8, "sport_floor_weeks": 4}
    found = plan_invariants._recent_floor(ctx, case, without, None, rule)
    assert found and {f.invariant for f in found} == {"sport.recent_floor"}

    lifted = build(SPLIT + LIMITS + FLOOR)
    first = next(w for w in lifted["weeks"] if w["kind"] == "load")
    run = sum(s["minutes"] for s in first["sessions"] if s["sport"] == "run")
    assert run >= 0.8 * 240 - 15
    ctx = SimpleNamespace(engine=kb.engine)
    # What the KB's other limits (the long run's step) hold back is named, not a failure.
    left = plan_invariants._recent_floor(ctx, case, lifted, None, season_method.load(kb.engine))
    assert all(f.severity == "warning" and f.where != first["start"] for f in left), left
    assert not _notes(lifted, "recent_floor")


def test_a_floor_the_hours_cannot_give_is_named(kb) -> None:
    _season_kb(kb, SPLIT + LIMITS + FLOOR)
    _settings(kb, recent=True, strength=False, hours_min=2, hours_max=3)
    _weeks(kb, "running", [120] * 4, extra=180)
    _weeks(kb, "cycling", [90] * 4, extra=30)
    season = _draft(kb)
    assert _notes(season, "recent_floor")


def test_the_pure_floor_keeps_the_total() -> None:
    minutes = {"run": 150.0, "ride": 250.0, "swim": 100.0}
    out, short = plan_builder._sport_floor(minutes, {"run": 300.0, "ride": 120.0}, 0.8)
    assert not short and round(sum(out.values())) == 500
    assert out["run"] == 240.0 and out["ride"] < 250 and out["swim"] < 100
    out, short = plan_builder._sport_floor({"run": 100.0, "ride": 100.0}, {"run": 400.0}, 0.8)
    assert short == {"run"} and round(sum(out.values())) == 200
