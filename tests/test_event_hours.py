"""Whether an event's workout counts toward the week's hours: the athlete's own switch on the
event, kept by every other change, read by the plan builder. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from vibesynergy.query import fixed_events, race_events

DAY = date(2027, 3, 4)


@pytest.fixture
def event(runtime):
    return race_events.add(
        runtime.engine,
        {
            "name": "Group run",
            "kind": "coaching_session",
            "date": DAY.isoformat(),
            "start_time": "19:00",
            "repeat": {"byday": ["TH"]},
            "session": {"sport": "run", "duration_min": 60},
        },
        reason="test",
        author="athlete",
    )["race"]["id"]


def _change(rt, ident, values, scope=None):
    return race_events.change(
        rt.engine, ident, values, reason="test", author="athlete", scope=scope
    )


def _counts(rt) -> list[bool]:
    found = fixed_events.moments(rt.engine, DAY, DAY + timedelta(days=14), DAY)
    return [m["counts_toward_hours"] for m in found]


def test_it_counts_until_he_switches_it_off_and_undo_brings_it_back(runtime, event):
    assert race_events.public(race_events.get(runtime.engine, event))["counts_toward_hours"]
    assert _counts(runtime) == [True] * 3
    off = {"sport": "run", "duration_min": 60, "counts_toward_hours": False}
    done = _change(runtime, event, {"session": off})
    assert done["race"]["counts_toward_hours"] is False
    assert _counts(runtime) == [False] * 3
    race_events.revert(runtime.engine, done["audit_id"], reason="undo", author="athlete")
    assert _counts(runtime) == [True] * 3


def test_the_choice_survives_other_changes_and_one_changed_date(runtime, event):
    off = {"sport": "run", "duration_min": 60, "counts_toward_hours": False}
    _change(runtime, event, {"session": off})
    _change(runtime, event, {"session": {"sport": "run", "duration_min": 75}})
    second = f"{event}@{(DAY + timedelta(days=7)).isoformat()}"
    _change(runtime, second, {"name": "Group run in the park"}, scope="one")
    assert _counts(runtime) == [False] * 3


def test_it_wins_from_what_a_converted_moment_said(runtime, event):
    moment = {"kind": "coaching", "load": "easy", "time": "evening", "counts_toward_hours": False}
    fixed_events._link(runtime.engine, event, moment)
    assert _counts(runtime) == [False] * 3
    on = {"sport": "run", "duration_min": 60, "counts_toward_hours": True}
    _change(runtime, event, {"session": on})
    assert _counts(runtime) == [True] * 3


def test_it_is_yes_or_no(runtime, event):
    bad = {"sport": "run", "duration_min": 60, "counts_toward_hours": "maybe"}
    with pytest.raises(race_events.RaceError, match="true or false"):
        _change(runtime, event, {"session": bad})
