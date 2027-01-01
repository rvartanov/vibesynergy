"""A plan without a race (#1226): blocks of twelve weeks with a test at the end. Every goal with
every method that can serve it, for somebody who never trained to somebody who trains a lot.
All data is synthetic."""

from __future__ import annotations

from functools import cache
from itertools import product

import pytest

from vibesynergy.query import plan_blocks, plan_templates, workout_method
from vibesynergy.query.plan_templates import Start
from vibesynergy.query.template_events import Events

PAIRS = (
    ("fit_run", "stayfit"),
    ("fit_ride", "stayfit"),
    ("fit_swim", "stayfit"),
    ("base_run", "pyramidal"),
    ("base_run", "8020"),
    ("base_run", "polarised"),
    ("base_ride", "coggan"),
    ("base_ride", "friel"),
    ("base_ride", "pyramidal"),
    ("base_swim", "css"),
)
DAYS = {
    3: ("tue", "thu", "sat"),
    4: ("tue", "thu", "sat", "sun"),
    5: ("tue", "wed", "fri", "sat", "sun"),
    7: plan_templates.DAYS,
}
# Longest session, usual week, hard minutes in one session.
ATHLETES = {
    "nothing": (0, 0, 0),
    "a little": (30, 60, 0),
    "some": (45, 130, 0),
    "regular": (70, 200, 15),
    "much": (110, 380, 30),
}
EVERY = pytest.mark.parametrize(("goal", "method"), PAIRS)


@cache
def _tools():
    return plan_templates.load(), workout_method.load(None)


def _block(goal, method, **start):
    kb, base = _tools()
    kb = plan_blocks.into(kb, goal)
    given = Start(**start) if start else None
    size = plan_templates.size_for(kb, goal, given) if given else "small"
    return kb, base, plan_templates.season(kb, base, method, goal, size, start=given)


def test_the_article_says_which_methods_serve_a_block():
    found = plan_blocks.goals(_tools()[0])
    assert {(g, m) for g, x in found.items() for m in x["methods"]} == set(PAIRS)
    assert all(x["first_choice"] in x["methods"] for x in found.values())


@EVERY
def test_every_size_is_twelve_weeks_of_base_with_a_test_and_no_fault(goal, method):
    kb, base = _tools()
    kb = plan_blocks.into(kb, goal)
    for size in kb["goals"][goal]["sizes"]:
        found = plan_templates.season(kb, base, method, goal, size)
        assert plan_templates.faults(kb, base, found) == [], size
        weeks = found["weeks"]
        assert [w["kind"] for w in weeks] == ["load", "load", "load", "recovery"] * 3
        assert {w["phase"] for w in weeks} == {"base"}
        tests = [
            n for n, w in enumerate(weeks, 1) if any(s["role"] == "test" for s in w["sessions"])
        ]
        assert tests == [12], size
        rows = plan_templates.card(kb, base, found)
        assert not any(r["pace"] for r in rows)
        state = plan_templates.outlook(kb, base, found)["state"]
        # A small week of swimming alone is less than the 150 minutes of FIT-1, and says so.
        assert state == ("tight" if (goal, size) == ("fit_swim", "small") else "on_course"), size


@EVERY
@pytest.mark.parametrize("who", ATHLETES)
def test_every_start_gives_a_whole_block_without_a_fault(goal, method, who):
    longest, week, quality = ATHLETES[who]
    for n, css in product(DAYS, (None, 95.0, 150.0) if goal.endswith("swim") else (None,)):
        start = {"longest": longest, "week": week, "quality": quality, "days": DAYS[n], "css": css}
        kb, base, found = _block(goal, method, **start)
        assert plan_templates.faults(kb, base, found) == [], (n, css)
        assert len(found["weeks"]) == 12 and all(w["sessions"] for w in found["weeks"])
        seen = plan_templates.outlook(kb, base, found)
        assert seen["state"] in ("on_course", "tight"), (n, css, seen)


@EVERY
def test_who_trains_regularly_gets_the_test(goal, method):
    _, _, found = _block(goal, method, longest=70, week=200, quality=15, days=DAYS[4])
    assert [s["role"] for s in found["weeks"][-1]["sessions"]].count("test") == 1


@pytest.mark.parametrize("sport", ["run", "ride", "swim"])
def test_staying_fit_stays_level_and_changes_form(sport):
    kb, base, found = _block(
        f"fit_{sport}", "stayfit", longest=70, week=200, quality=15, days=DAYS[4]
    )
    rows = [r for r in plan_templates.card(kb, base, found) if r["kind"] == "load"]
    assert max(r["minutes"] for r in rows) <= 1.15 * 200
    assert all(len(r["hard_days"]) <= 1 and r["strength"] == 2 for r in rows)
    keys = [s for w in found["weeks"] for s in w["sessions"] if s["role"] == "key"]
    forms = {(s["template"], s["params"].get("metres", 0) >= 200) for s in keys}
    assert len(keys) == 9 and len(forms) >= 2


def test_a_goal_with_a_race_is_as_it_was():
    kb = _tools()[0]
    assert plan_blocks.into(kb, "10k") is kb
    assert not set(plan_blocks.goals(kb)) & set(kb["goals"])


@EVERY
@pytest.mark.parametrize("off", [1, 2, 3, 4])
def test_a_week_off_near_the_end_does_not_cost_the_test(goal, method, off):
    """A week off moves the recovery weeks around it; the block still ends calm with its test."""
    away = Events(off=frozenset(n - 7 * off for n in range(7)))
    given = {"longest": 70, "week": 200, "quality": 15, "days": DAYS[5], "events": away}
    kb, base, found = _block(goal, method, **given)
    last = found["weeks"][-1]
    assert last["kind"] == "recovery"
    tested = [s["role"] for s in last["sessions"]].count("test")
    if (goal, off) == ("fit_run", 2):  # right after it the week is too small: that is said
        said = plan_templates.outlook(kb, base, found)["reasons"]
        assert not tested and "no_test" in [r["code"] for r in said]
    else:
        assert tested == 1
