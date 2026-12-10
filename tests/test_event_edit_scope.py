"""Editing events never adds a repeat by itself, and one date of a repeating event is changed
or deleted for "this event only" or "all future events", each with one undo (#424).
Synthetic data only."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from vibesynergy.query import race_events
from vibesynergy.store.schema import calendar_item

TUESDAY = date(2031, 1, 7)


def _add(runtime, **values):
    base = {"kind": "group_training", "name": "Run group", "date": TUESDAY, "start_time": "19:00"}
    return race_events.add(runtime.engine, {**base, **values}, reason="test", author="test")


def _row(runtime, ident: str) -> dict:
    with runtime.engine.connect() as conn:
        return dict(
            conn.execute(select(calendar_item).where(calendar_item.c.id == ident)).mappings().one()
        )


def _change(runtime, ident, values, scope=None):
    return race_events.change(
        runtime.engine, ident, values, reason="test", author="test", scope=scope
    )


def _delete(runtime, ident, scope=None):
    return race_events.delete(runtime.engine, ident, reason="test", author="test", scope=scope)


def _undo(runtime, audit_id):
    return race_events.revert(runtime.engine, audit_id, reason="undo", author="test")


@pytest.mark.parametrize(
    "rule",
    [{}, {"until": None}, {"freq": "WEEKLY", "interval": 1, "until": None}, {"exdates": []}],
)
def test_changing_a_single_event_never_makes_it_repeat(runtime, rule):
    # Four separate events on four Tuesdays; the kind of three of them changes.
    ids = [_add(runtime, date=TUESDAY + timedelta(weeks=n))["race"]["id"] for n in range(4)]
    for ident in ids[:3]:
        _change(runtime, ident, {"kind": "coaching_session", "repeat": rule})
        stored = _row(runtime, ident)
        assert stored["kind"] == "coaching_session"
        assert stored["repeat"] is None
    _change(runtime, ids[3], {"kind": "coaching_session"})
    assert _row(runtime, ids[3])["repeat"] is None


def test_a_change_that_names_the_days_makes_it_repeat(runtime):
    ident = _add(runtime)["race"]["id"]
    _change(runtime, ident, {"repeat": {"byday": ["TU"], "interval": 1}})
    assert _row(runtime, ident)["repeat"]["byday"] == ["TU"]


def test_a_partial_rule_changes_only_that_part_of_a_series(runtime):
    ident = _add(runtime, repeat={"byday": ["TU", "TH"], "exdates": ["2031-01-14"]})["race"]["id"]
    _change(runtime, ident, {"repeat": {"until": "2031-03-25"}})
    rule = _row(runtime, ident)["repeat"]
    assert rule["byday"] == ["TU", "TH"]
    assert rule["until"] == "2031-03-25"
    assert rule["exdates"] == ["2031-01-14"]
    # A change of another field keeps the rule as it is.
    _change(runtime, ident, {"kind": "coaching_session"})
    assert _row(runtime, ident)["repeat"] == rule


def _series(runtime) -> str:
    return _add(runtime, repeat={"byday": ["TU"]})["race"]["id"]


def test_this_event_only_edit_and_undo(runtime):
    series = _series(runtime)
    day = TUESDAY + timedelta(weeks=2)
    one = f"{series}@{day.isoformat()}"
    done = _change(runtime, one, {"start_time": "20:00", "kind": "coaching_session"}, "one")
    own = _row(runtime, one)
    assert own["series_id"] == series and own["occurrence"] == day
    assert own["start_time"] == "20:00" and own["repeat"] is None
    assert _row(runtime, series)["repeat"]["until"] is None  # the series runs on
    _undo(runtime, done["audit_id"])
    assert _row(runtime, one)["deleted_at"] is not None  # the date is the series' again


def test_all_future_events_edit_and_undo(runtime):
    series = _series(runtime)
    day = TUESDAY + timedelta(weeks=3)
    done = _change(runtime, f"{series}@{day.isoformat()}", {"start_time": "20:00"}, "following")
    old = _row(runtime, series)["repeat"]
    assert old["until"] == (day - timedelta(days=1)).isoformat()
    new = _row(runtime, done["race"]["id"])
    assert new["date"] == day and new["start_time"] == "20:00"
    assert new["repeat"]["byday"] == ["TU"] and new["repeat"]["until"] is None
    _undo(runtime, done["audit_id"])
    assert _row(runtime, series)["repeat"]["until"] is None
    assert _row(runtime, done["race"]["id"])["deleted_at"] is not None


def test_this_event_only_delete_and_undo(runtime):
    series = _series(runtime)
    day = TUESDAY + timedelta(weeks=1)
    done = _delete(runtime, f"{series}@{day.isoformat()}", "one")
    assert _row(runtime, series)["repeat"]["exdates"] == [day.isoformat()]
    assert _row(runtime, series)["deleted_at"] is None
    _undo(runtime, done["audit_id"])
    assert _row(runtime, series)["repeat"]["exdates"] == []


def test_all_future_events_delete_and_undo(runtime):
    series = _series(runtime)
    day = TUESDAY + timedelta(weeks=4)
    done = _delete(runtime, f"{series}@{day.isoformat()}", "following")
    assert _row(runtime, series)["repeat"]["until"] == (day - timedelta(days=1)).isoformat()
    _undo(runtime, done["audit_id"])
    assert _row(runtime, series)["repeat"]["until"] is None
