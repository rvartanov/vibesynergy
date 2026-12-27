"""#290 (F20, F6 and the reverse method): where a long session starts and how fast it grows.

A long session starts from the long session the athlete does now (the middle value of the
longest session per week over the KB's lookback weeks), never below it without a line in
the entry. From one load week to the next it gains at most the KB's step (``grow.step`` in
``[limits.<sport>.long]``), also across a phase boundary, and it starts growing early enough
to reach the KB's ``grow`` targets. What does not fit is named: a start below what the
athlete does now, a long session under the KB's build-up, and a KB without a step. In
reverse periodisation the volume phase names the limits it follows (``limits_as``) and a
long session is never planned in the recovery weeks only.

Synthetic data only: made-up activities, limits and settings."""

from __future__ import annotations

from datetime import timedelta
from itertools import pairwise
from typing import Any, cast

import pytest
from test_long_sessions import (
    LIMITS,
    SPLIT,
    TODAY,
    _draft,
    _load,
    _role,
    _season_kb,
    _settings,
    kb,  # noqa: F401  (the fixture)
)
from test_recent_start import RECENT, _activity

from vibesynergy.query import plan_builder, plan_methods, recent_start, season_method

STEP = {"run": 15, "ride": 30, "swim": 10}  # grow.step of the synthetic limits
ROUND = 5  # sessions are planned in whole five minutes


def _weeks(rt, sport: str, minutes: list[float], *, extra: float = 0.0) -> None:
    """One long session of ``sport`` in each of the last weeks (latest first), plus a
    shorter one of ``extra`` minutes in the same week."""
    for k, long in enumerate(minutes, start=1):
        monday = TODAY - timedelta(days=7 * k)
        _activity(rt, monday + timedelta(days=5), sport, long / 60)
        if extra:
            _activity(rt, monday + timedelta(days=2), sport, extra / 60)


def _longs(season: dict[str, Any], sport: str, weeks: list[dict[str, Any]] | None = None) -> list:
    """The long session's minutes in every load week that has one."""
    rows = weeks if weeks is not None else [w for w in season["weeks"] if w["kind"] == "load"]
    return [found[0]["minutes"] for w in rows if (found := _role(w, sport, "long"))]


def _notes(season: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [n for n in season["notes"] if n.get("kind") == kind]


# --- what the athlete does now ----------------------------------------------------------------


def test_the_long_session_now_is_the_middle_of_the_weeks_longest() -> None:
    """One race or one short week does not set it; a sport that was not done has none."""
    monday = TODAY - timedelta(days=7)
    by_week = {
        monday: {"run": 100.0, "ride": 150.0},
        monday - timedelta(days=7): {"run": 112.0, "ride": 150.0},
        monday - timedelta(days=14): {"run": 98.0},
        monday - timedelta(days=21): {"run": 240.0, "swim": 0.0},
    }
    assert recent_start.long_now(by_week) == {"ride": 150, "run": 105}
    assert recent_start.long_now({}) == {}


def test_the_long_run_starts_from_the_long_run_the_athlete_does_now(kb) -> None:  # noqa: F811
    _season_kb(kb, SPLIT + LIMITS + RECENT)
    _settings(kb, recent=True, strength=False)
    _weeks(kb, "running", [75, 80, 70, 75], extra=45)
    _weeks(kb, "cycling", [150, 150, 180, 150], extra=140)
    _weeks(kb, "lap_swimming", [45, 45, 45, 45])
    season = _draft(kb)
    point = season["start_point"]
    assert point["longest"] == {"ride": 150, "run": 75, "swim": 45}
    assert "je langste sessie nu: " in point["text"] and "hardlopen 75 min" in point["text"]
    first = next(w for w in season["weeks"] if w["kind"] == "load")
    assert _role(first, "run", "long")[0]["minutes"] >= 75 - ROUND
    assert _role(first, "ride", "long")[0]["minutes"] >= 150 - ROUND
    assert not _notes(season, "long_start")
    # Without the recent value the same week starts lower: the method's own share.
    _settings(kb, recent=False, strength=False, hours_min=8.5)
    plain = next(w for w in _draft(kb)["weeks"] if w["kind"] == "load")
    assert _role(plain, "run", "long")[0]["minutes"] < 75 - ROUND


def test_without_recent_training_the_method_sets_the_start(kb) -> None:  # noqa: F811
    """No recent value (the checkbox off, or nothing trained): the season is the method's
    own, and nothing is said about a start."""
    _season_kb(kb, SPLIT + LIMITS + RECENT)
    _settings(kb, recent=True)
    season = _draft(kb)
    assert not (season.get("start_point") or {}).get("longest")
    assert not _notes(season, "long_start")
    assert _longs(season, "run")


def test_a_start_below_what_the_athlete_does_now_is_named(kb) -> None:  # noqa: F811
    """The method's maximum for the distance is below his long run: the entry says so."""
    _season_kb(kb, SPLIT + LIMITS + RECENT)
    _settings(kb, recent=True, distance="olympic")
    _weeks(kb, "running", [160, 165, 160, 160], extra=45)
    _weeks(kb, "cycling", [180, 180, 180, 180], extra=170)
    season = _draft(kb)
    # The strength sessions take their real time (#1111), so the long ride is named as well.
    (note,) = [n for n in _notes(season, "long_start") if n["sport"] == "run"]
    assert note["now"] == 160
    assert note["planned"] <= 120  # [limits.run.long] max, default
    assert "ongeveer 160 minuten" in note["text"] and "hoogstens 120 minuten" in note["text"]


def test_a_start_the_hours_do_not_allow_is_named(kb) -> None:  # noqa: F811
    """Little training beside one long ride: the week's ride hours do not hold it."""
    _season_kb(kb, SPLIT + LIMITS + RECENT)
    _settings(kb, recent=True, hours_min=4, hours_max=10)
    _weeks(kb, "running", [60, 60, 60, 60], extra=30)
    _weeks(kb, "cycling", [200, 200, 200, 200])
    season = _draft(kb)
    notes = {n["sport"]: n for n in _notes(season, "long_start")}
    assert notes["ride"]["now"] == 200 and notes["ride"]["planned"] < 195
    assert "je uren voor fietsen laten in die week niet meer toe" in notes["ride"]["text"]


# --- the step from week to week ---------------------------------------------------------------


@pytest.mark.parametrize("method", ["friel", "8020", "polarised"])
def test_the_long_session_gains_at_most_the_kb_step_also_across_a_phase(kb, method) -> None:  # noqa: F811
    _settings(kb, method=method)
    season = _draft(kb)
    for sport, step in STEP.items():
        longs = _longs(season, sport)
        assert all(b - a <= step + ROUND for a, b in pairwise(longs)), (sport, longs)
    # It still reaches what the KB asks for the distance in the peak.
    assert max(_longs(season, "run")) >= 145
    assert max(_longs(season, "ride")) >= (325 if method == "friel" else 295)


def test_the_bounds_start_early_enough_to_reach_the_target_in_steps() -> None:
    """Twelve load weeks, the KB's ramp over the last four (from 0.5 to 1.0 of 200): with
    a step of 20 the session must be on its way before the ramp starts."""
    table = season_method.parse(
        "```toml\n[limits.run.long]\nmin = 30\nmax = 200\n"
        "grow = { weeks = 4, from = 0.5, to = 1.0, step = 20 }\n```"
    )["limits"]
    frame = [
        {"monday": TODAY + timedelta(days=7 * i), "kind": "load", "phase": "base", "segment": 0}
        for i in range(12)
    ]
    longs = plan_builder.LongSessions(table, None, frame, None, {"run": 60})
    got = []
    for i in range(12):
        least, most = longs.week(i)("run", "long"), longs.week(i).most("run", "long")
        minutes = int(least or 0)
        assert most is None or minutes <= most
        longs.done(i, [{"sport": "run", "role": "long", "minutes": minutes}])
        got.append(minutes)
    assert got[0] == 60  # what the athlete does now
    assert got[-1] == 200
    assert all(0 <= b - a <= 20 for a, b in pairwise(got)), got
    assert not longs.notes()


def test_the_step_counts_in_the_minutes_the_session_really_gets() -> None:
    """A fixed moment that counts toward the hours shortens a session after the limits:
    the step is counted in what is left, so such a week does not hold the build-up down."""
    specs: list[Any] = [
        (5, "ride", "ride_endurance", 0.6, "long"),
        (6, "ride", "ride_easy", 0.4, "easy"),
    ]
    caps = [(60, 180), (45, 120)]
    steps = [95.0, None]
    plain = plan_builder._stepped(specs, caps, steps, [120.0, 80.0], [None, None], {})
    assert plain == [(60, 95.0), (45, 120)]
    # 50 of the 200 minutes go to the counted moment: each session keeps three quarters.
    counted = plan_builder._stepped(specs, caps, steps, [120.0, 80.0], [None, None], {"ride": 50})
    assert counted[0] == (60, pytest.approx(95 / 0.75)) and counted[1] == (45, 120)
    # A session the KB lets grow this week keeps its minutes: its step is as it is.
    grown = plan_builder._stepped(specs, caps, steps, [120.0, 80.0], [110.0, None], {"ride": 50})
    assert grown[0] == (60, 95.0)


def test_a_kb_without_a_step_is_named_and_the_season_is_built(kb) -> None:  # noqa: F811
    """The installed KB may not have the key yet: the long sessions follow the hours and
    the build-up as before, and the entry names the missing rule."""
    body = SPLIT + LIMITS.replace("grow = { step = 30 }\n", "").replace(
        "grow = { step = 15 }\n", ""
    ).replace("grow = { step = 10 }\n", "")
    assert "step" not in body
    _season_kb(kb, body)
    _settings(kb)
    season = _draft(kb)
    rules = {n["rule"] for n in _notes(season, "kb_rule_missing")}
    assert {f"limits.{sport}.long.grow.step" for sport in STEP} <= rules
    last = _load(season, "peak")[-1]
    assert _role(last, "run", "long")[0]["minutes"] >= 145


# --- F6: a long session under the build-up is named ---------------------------------------------


def test_a_long_session_under_the_kb_build_up_is_named(kb) -> None:  # noqa: F811
    """Few hours for a long course: the long ride cannot follow the KB's build-up. The
    entry names the sport and the weeks, so it is never cut without a word."""
    _settings(kb, hours_min=6, hours_max=8)
    season = _draft(kb)
    notes = {n["sport"]: n for n in _notes(season, "grow")}
    assert "ride" in notes
    note = notes["ride"]
    by_start = {w["start"]: w for w in season["weeks"]}
    assert note["weeks"] and all(by_start[day]["kind"] == "load" for day in note["weeks"])
    assert "onder de opbouw uit de kennisbank" in note["text"]


# --- reverse periodisation ----------------------------------------------------------------------


def test_a_phase_names_the_limits_it_follows() -> None:
    plan = plan_methods.SeasonPlan(
        defn=cast(Any, None),
        sport_methods={},
        workout=None,
        data={
            "season": {
                "phases": [
                    {"id": "intensity", "maps_to": "build", "weeks": [4, 12], "share": 0.5},
                    {
                        "id": "volume",
                        "maps_to": "base",
                        "weeks": [4, 12],
                        "share": 0.5,
                        "limits_as": "peak",
                    },
                ]
            }
        },
    )
    assert plan.limits_as("volume") == "peak" and plan.limits_as("intensity") is None
    load = {"kind": "load", "phase": "base", "method_phase": "volume"}
    keys = plan_builder.week_keys(load, plan)
    assert keys.index("peak") < keys.index("base")
    # A recovery week keeps its own, lower limits.
    assert "peak" not in plan_builder.week_keys({**load, "kind": "recovery"}, plan)


def test_reverse_periodisation_has_its_long_sessions_in_the_load_weeks(kb) -> None:  # noqa: F811
    """The volume block builds the long sessions to the peak's limits, and no phase has a
    long session in its recovery weeks only."""
    _settings(kb, method="reverse")
    season = _draft(kb)
    volume = [w for w in season["weeks"] if w.get("method_phase") == "volume"]
    loads = [w for w in volume if w["kind"] == "load"]
    assert loads
    # Above the base's 240 minutes: the volume block follows the peak's limits.
    assert max(_longs(season, "ride", loads)) >= 300
    assert max(_longs(season, "run", loads)) >= 145
    for sport in ("run", "ride", "swim"):
        for phase in {w.get("method_phase") for w in season["weeks"]}:
            mine = [w for w in season["weeks"] if w.get("method_phase") == phase]
            if any(_role(w, sport, "long") for w in mine if w["kind"] == "recovery"):
                assert any(_role(w, sport, "long") for w in mine if w["kind"] == "load"), (
                    sport,
                    phase,
                )
