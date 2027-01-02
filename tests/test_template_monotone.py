"""More never gives less (#1182): more hours for a plan without a race, and a little training now
beside none. All data is synthetic."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from test_template_life import switch_on
from test_template_season import MONDAY, TODAY, _answer, _apply, _plan, _record, _settings

from vibesynergy.portal import prefs
from vibesynergy.query import plan_blocks, template_season, thresholds

STATES = template_season.STATES
LATER = MONDAY + timedelta(weeks=3, days=-1)
LENGTHS = ("longest", "week", "quality")


@pytest.fixture(autouse=True)
def on(monkeypatch, runtime):
    switch_on(monkeypatch, runtime)


def _now(sport: str, *minutes: float) -> dict[str, Any]:
    said = dict(zip(LENGTHS, minutes, strict=True))
    return {"starting_point": {"day": TODAY.isoformat(), sport: said}}


def _change(rt, **settings: Any) -> None:
    now = prefs.load(rt.settings.data_dir)["plan_builder"]
    prefs.save(rt.settings.data_dir, {"plan_builder": {**now, **settings}})


def _minutes(season: dict[str, Any], sport: str) -> float:
    return sum(s["minutes"] for w in season["weeks"] for s in w["sessions"] if s["sport"] == sport)


# --- more hours -------------------------------------------------------------------------------


def _block(rt, kind: str, sport: str, method: str, now: tuple[float, ...], **more: Any) -> None:
    goal = {"none": True, "block": kind, "until": (MONDAY + timedelta(days=83)).isoformat()}
    chosen = {"sport": sport, "method": method, "goal": goal, "hours_min": "", "strength": False}
    _settings(rt, 12, **{**chosen, "distance": "", "type": "", **_now(sport, *now), **more})


HOURS = [
    # The larger size did fit, in less: with these hours a smaller one fits as it is.
    ("base", "ride", "friel", (192, 672, 64), (10.5, 10.75, 11)),
    ("base", "swim", "css", (120, 420, 40), (4, 4.25, 4.5, 4.75)),
    ("base", "run", "pyramidal", (120, 420, 40), (7.25, 7.5)),
    # A little more room for a week, and its workouts came out shorter.
    ("base", "run", "8020", (75, 240, 20), (1, 1.25, 1.5)),
    ("base", "ride", "coggan", (72, 208, 0), (1.75, 2, 2.25)),
    ("fit", "ride", "stayfit", (120, 384, 32), (4.75, 5, 5.5)),
]


@pytest.mark.parametrize(
    ("kind", "sport", "method", "now", "hours"), HOURS, ids=["-".join(h[:3]) for h in HOURS]
)
def test_more_hours_never_give_less_training(runtime, kind, sport, method, now, hours):
    _block(runtime, kind, sport, method, now)
    found = []
    for most in hours:
        _change(runtime, hours_max=most)
        season = _answer(runtime).season
        found.append(_minutes(season, sport))
        fits = max(w["hours"] for w in season["weeks"]) <= most + plan_blocks.ROUNDING
        assert fits or "template_hours" in {n["kind"] for n in season["notes"]}
    assert found == sorted(found)


def test_a_block_under_way_stays_as_it_was_made(runtime, monkeypatch):
    """Made before this rule: a rebuild gives the weeks it has."""
    _block(runtime, "base", "run", "8020", (75, 240, 20), hours_max=1.25)
    with monkeypatch.context() as before:
        before.setattr(plan_blocks, "_trained", lambda maker: (0, 0.0))
        _apply(runtime)
    made = _plan(runtime)
    _apply(runtime, LATER, whole=True)
    assert _plan(runtime) == made


# --- a little training now --------------------------------------------------------------------

RUN = {"sport": "run", "hours_max": 20, "hours_min": ""}
SWIM = {**RUN, "sport": "swim", "type": "open_water", "method": "css", "distance": "750m"}
LITTLE: list[tuple[str, int, int | None, dict[str, Any]]] = [
    ("ten miles", 20, None, {**RUN, "method": "8020", "distance": "custom"}),
    ("half", 12, None, {**RUN, "method": "pyramidal", "distance": "half"}),
    ("marathon", 30, None, {**RUN, "method": "polarised", "distance": "marathon"}),
    ("750m", 10, 240, SWIM),
    ("750m in less weeks", 8, 180, SWIM),
]


def _little(rt, weeks: int, css: int | None, chosen: dict[str, Any]) -> None:
    if css:
        thresholds.set_value(rt.engine, sport="swim", metric="css", value=css, today=TODAY)
    more = {"custom": {"run_km": 16.1}} if chosen["distance"] == "custom" else {}
    race = _settings(rt, weeks, **chosen, **more)
    now = prefs.load(rt.settings.data_dir)["plan_builder"]
    _change(rt, short_of_goal=template_season._key(now, race))  # also made short of the goal


def _brings(season: dict[str, Any], sport: str) -> tuple[int, float, dict[str, float]]:
    outlook = season["outlook"]
    reached = {r["code"]: r["reached"] / r["wanted"] for r in outlook["reasons"] if r.get("wanted")}
    return STATES.index(outlook["state"]), _minutes(season, sport), reached


@pytest.mark.parametrize(
    ("weeks", "css", "chosen"), [x[1:] for x in LITTLE], ids=[x[0] for x in LITTLE]
)
def test_a_little_training_gives_no_less_than_none(runtime, weeks, css, chosen):
    _little(runtime, weeks, css, chosen)
    sport = chosen["sport"]
    _change(runtime, **_now(sport, 0, 0, 0))
    state, minutes, reached = _brings(_answer(runtime).season, sport)
    for now in (5, 20, 40):
        _change(runtime, **_now(sport, now, now, 0))
        season = _answer(runtime).season
        mine = _brings(season, sport)
        assert mine[0] >= state, now
        assert mine[1] >= 0.97 * minutes, now  # hard work takes the place of some easy minutes
        assert all(share >= reached.get(code, 1) for code, share in mine[2].items()), now
        assert "from_nothing" not in {r["code"] for r in season["outlook"]["reasons"]}
        assert season["builder"]["sports"][sport]["week"] == now  # what the preview says


@pytest.mark.parametrize("strength", [True, False], ids=["with strength", "without"])
def test_a_little_training_gives_a_block_no_less_than_none(runtime, strength):
    _block(runtime, "base", "ride", "coggan", (0, 0, 0), hours_max=2.5, strength=strength)
    nothing = _minutes(_answer(runtime).season, "ride")
    _change(runtime, **_now("ride", 72, 208, 0))
    assert _minutes(_answer(runtime).season, "ride") >= 0.97 * nothing


def test_a_triathlon_from_little_training_is_made_and_on_course(runtime):
    """Thirty weeks for a sprint by a slow swimmer who does a little of all: there was no time."""
    thresholds.set_value(runtime.engine, sport="swim", metric="css", value=240, today=TODAY)
    now = {"swim": (5, 5, 0), "ride": (60, 110, 0), "run": (35, 90, 0)}
    start = {sport: dict(zip(LENGTHS, x, strict=True)) for sport, x in now.items()}
    chosen = {"sport": "triathlon", "method": "friel", "distance": "sprint", "type": ""}
    _settings(runtime, 30, **chosen, hours_min="", hours_max=20)
    _change(runtime, starting_point={"day": TODAY.isoformat(), **start})
    assert _answer(runtime).season["outlook"]["state"] == "on_course"


def test_a_plan_that_begins_calmly_goes_on_so(runtime):
    _little(runtime, *LITTLE[3][1:])
    _change(runtime, **_now("swim", 20, 20, 0))
    _apply(runtime)
    calm = _record(runtime)["sports"]["swim"]
    assert calm["week"] == 20 and calm[template_season.BEGINS_CALM]
    _apply(runtime, LATER, whole=True)
    assert _record(runtime)["first"] == MONDAY.isoformat()  # the same season, under way
    assert _record(runtime)["sports"]["swim"] == calm


def test_a_plan_of_before_goes_on_as_it_was(runtime, monkeypatch):
    """Under way and laid out without this rule: a rebuild gives what it gave before."""
    _little(runtime, *LITTLE[3][1:])
    _change(runtime, **_now("swim", 20, 20, 0))
    with monkeypatch.context() as before:
        before.setattr(template_season, "less", lambda one, two: False)
        _apply(runtime)
        assert template_season.BEGINS_CALM not in _record(runtime)["sports"]["swim"]
        _apply(runtime, LATER, whole=True)
    made = _plan(runtime)
    _apply(runtime, LATER, whole=True)
    assert _plan(runtime) == made
    assert template_season.BEGINS_CALM not in _record(runtime)["sports"]["swim"]


def test_who_does_enough_begins_as_before(runtime, monkeypatch):
    _little(runtime, *LITTLE[1][1:])
    _change(runtime, **_now("run", 60, 180, 10))
    season = _answer(runtime).season
    monkeypatch.setattr(template_season._Maker, "_never_less", lambda self, size, athlete: athlete)
    assert _answer(runtime).season["weeks"] == season["weeks"]
