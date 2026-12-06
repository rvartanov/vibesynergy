"""#290 F19, F33, F29 (trimmed in #335): the builder's day choices.

The general "longest session" moves to the long-session days, on load and on save,
idempotent; the general "hard days" and the key-session days are no longer used since #335.
The form (and the plan notes) warn when a chosen day is a rest day. A key swim keeps to the
swim days: it takes the day of an easy swim rather than landing next to another sport's long
session or the day after a long session. "At most sessions a day" counts the builder's own
sessions: an easy or optional fixed moment takes no slot. The KB is the seed Friel method
with synthetic limits (``test_plan_complete``); all settings are made up."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import pytest
from test_plan_complete import _draft, _season_kb, _settings
from test_plan_methods import _method_kb, _workout_kb

from vibesynergy.portal import prefs
from vibesynergy.query import plan_builder, plan_invariants, plan_preferences


@pytest.fixture
def friel(runtime):
    _workout_kb(runtime)
    _method_kb(runtime, "friel")
    _season_kb(runtime)
    return runtime


def _weekday(s: dict[str, Any]) -> int:
    return date.fromisoformat(s["date"]).weekday()


def _load(season: dict[str, Any], phase: str) -> list[dict[str, Any]]:
    return [w for w in season["weeks"] if w["phase"] == phase and w["kind"] == "load"]


# --- F19: the old "longest session" moves to the long-session days ---------------------------

OLD = {
    "ride_days": [2, 5],
    "run_days": [1, 3, 6],
    "hard_days": [1, 4, 5],
    "easy_days": [4],
    "longest": "weekend",
    "key_time": ["morning"],
}


def test_the_old_longest_session_moves_to_the_long_session_days_once() -> None:
    new = plan_preferences.migrate(OLD, ("swim", "ride", "run"))
    assert "longest" not in new
    # The weekend for each sport with a long session; swimming has none.
    assert new["long_ride_days"] == [5, 6]
    assert new["long_run_days"] == [5, 6]
    assert "long_swim_days" not in new
    # The hard days no longer become key days (#335): they stay as they were, unused.
    assert new["hard_days"] == [1, 4, 5] and "key_run_days" not in new
    assert plan_preferences.migrate(new, ("swim", "ride", "run")) == new  # idempotent


def test_a_long_session_choice_already_there_wins() -> None:
    old = {"longest": "weekday", "long_run_days": [6]}
    assert plan_preferences.migrate(old, ("run",)) == {"long_run_days": [6]}


def test_stored_settings_read_the_new_way_on_load_and_save(runtime) -> None:
    """Settings stored before #290 F19 (written straight to the file, as an old version
    did) read with the longest session moved, for the plan's own sports only; the choices no
    longer used (#335) stay stored but the builder does not use them. The next save stores
    them so, and loading again changes nothing."""
    data_dir = runtime.settings.data_dir
    stored = prefs.load(data_dir)
    stored["plan_builder"] = {"sport": "run", "preferences": dict(OLD)}
    prefs.path(data_dir).parent.mkdir(parents=True, exist_ok=True)
    prefs.path(data_dir).write_text(json.dumps(stored))
    chosen = plan_builder.chosen_settings(data_dir)["preferences"]
    assert chosen == {
        "ride_days": [2, 5],
        "run_days": [1, 3, 6],
        "hard_days": [1, 4, 5],
        "easy_days": [4],
        "key_time": ["morning"],
        "long_run_days": [5, 6],
    }
    assert plan_preferences.stored({"sport": "run", "preferences": chosen}) == {
        "long_run_days": [5, 6]
    }
    plan_builder.switch_mobility(data_dir, True)  # any save of the builder settings
    again = prefs.load(data_dir)["plan_builder"]["preferences"]
    assert again == chosen
    assert plan_builder.chosen_settings(data_dir)["preferences"] == chosen


def test_validate_refuses_nothing_old_but_stores_it_the_new_way() -> None:
    out = plan_builder.validate({"sport": "ride", "preferences": {"longest": "weekend"}})
    assert out["preferences"] == {"long_ride_days": [5, 6]}
    with pytest.raises(ValueError, match="longest"):
        plan_builder.validate({"preferences": {"longest": "sunday"}})


def test_a_long_session_or_swim_day_on_a_rest_day_is_found() -> None:
    p = {
        "swim_days": [0, 2],
        "long_ride_days": [5],
        "long_run_days": [6, 0],
        "key_ride_days": [0],  # no longer used: not checked
        "easy_days": [5],
    }
    found = plan_preferences.conflicts(p, ("swim", "ride", "run"), [0])
    assert found == [
        {"kind": "swim_rest", "sport": "swim", "days": [0]},
        {"kind": "long_rest", "sport": "run", "days": [0]},
    ]
    (note,) = plan_preferences.conflict_notes(p, ("swim", "ride", "run"), [0])
    assert note["kind"] == "preference_conflict"
    assert "zwemmen: een zwemdag is een rustdag (ma)" in note["text"]
    assert "lopen: een dag voor de lange sessie is een rustdag (ma)" in note["text"]
    assert not plan_preferences.conflict_notes({"long_ride_days": [2]}, ("ride",), [0])


# --- F33: a key swim keeps to the swim days -----------------------------------------------------


def _at(monday: date, d: int, sport: str, role: str, load: str = "easy") -> dict[str, Any]:
    day = (monday + timedelta(days=d)).isoformat()
    return {"date": day, "sport": sport, "role": role, "load": load, "name": f"{sport} {role}"}


def test_a_key_swim_takes_the_swim_day_of_an_easy_swim() -> None:
    """Wednesday is the swim day and holds an easy swim; Saturday holds the long ride. The
    key swim (Monday, not a swim day) goes to Wednesday and the easy swim makes room, not the
    other way round."""
    monday = date(2027, 3, 1)
    week = plan_preferences.Week(monday, {"swim_days": [2]}, doubles=False, limit=2, gap=2)
    sessions = [
        _at(monday, 2, "swim", "easy"),
        _at(monday, 5, "ride", "long", "moderate"),
        _at(monday, 6, "run", "long", "moderate"),
        _at(monday, 0, "swim", "key1", "hard"),
        _at(monday, 0, "run", "easy"),
    ]
    out = plan_preferences.arrange(week, sessions)
    by_role = {(s["sport"], s["role"]): (date.fromisoformat(s["date"]) - monday).days for s in out}
    assert by_role[("swim", "key1")] == 2
    assert by_role[("swim", "easy")] != 2
    assert by_role[("ride", "long")] == 5


def test_the_key_day_invariant_sees_a_key_swim_after_the_long_ride() -> None:
    monday = date(2027, 3, 1)

    def at(d: int, sport: str, role: str, load: str = "easy") -> dict[str, Any]:
        return _at(monday, d, sport, role, load)

    week = {
        "start": monday.isoformat(),
        "kind": "load",
        "races": [],
        "sessions": [
            at(2, "swim", "easy"),
            at(5, "ride", "long", "moderate"),
            at(6, "run", "long", "moderate"),
            at(6, "swim", "key1", "hard"),
        ],
    }

    class Case:
        id = "made-up"

        def settings(self) -> dict[str, Any]:
            return {"sport": "triathlon", "preferences": {"swim_days": [2, 6]}}

    found = plan_invariants._key_day(None, Case(), {"weeks": [week]}, None, {})
    assert [f.invariant for f in found] == ["prefs.key_day"]
    week["sessions"][3] = at(2, "swim", "key1", "hard")
    week["sessions"][0] = at(6, "swim", "easy")
    assert not plan_invariants._key_day(None, Case(), {"weeks": [week]}, None, {})


# --- F29: at most a day counts the builder's own sessions ---------------------------------------


def test_an_easy_or_optional_fixed_moment_takes_no_place() -> None:
    """Tuesday holds an easy run and a key ride; a fixed moment that day: an easy group run
    takes the easy run's place and no place of its own, a moderate class takes one."""
    monday = date(2027, 3, 1)
    out = [_at(monday, 1, "run", "easy"), _at(monday, 1, "ride", "key1", "hard")]

    def count(*moments: tuple[int, str | None, str]) -> int:
        week = plan_preferences.Week(monday, {"max_per_day": 2}, moments=list(moments))
        return week.count(1, out)

    assert count() == 2
    assert count((1, "run", "easy")) == 1  # the group run replaces the easy run
    assert count((1, None, "easy")) == 2  # an easy class: no place
    assert count((1, None, "moderate")) == 3
    assert count((1, "run", "hard")) == 2  # a hard group run in place of the easy run
    week = plan_preferences.Week(monday, {"max_per_day": 2}, moments=[(1, None, "easy")])
    assert week.fit(_at(monday, 1, "swim", "easy"), 1, out) == "max_per_day"
    assert week.fit(_at(monday, 1, "swim", "easy"), 1, out[:1]) is None
    assert plan_preferences.takes_place({"sport": "run", "fixed": True, "load": "easy"}) is False
    assert plan_preferences.takes_place({"sport": "yoga", "fixed": True, "load": "moderate"})
    assert not plan_preferences.takes_place({"sport": "mobility"})


def test_most_a_day_holds_with_an_easy_fixed_moment(friel) -> None:
    """Two a day at most, with an easy class every Wednesday: the class takes no place, so
    Wednesday still holds two of the builder's sessions where the week needs them, and no
    day holds more than two that take a place."""
    yoga = {
        "day": 2,
        "kind": "yoga",
        "name": "Yoga class",
        "minutes": 60,
        "time": "evening",
        "load": "easy",
        "frequency": "weekly",
    }
    _settings(friel, fixed=[yoga], doubles=True, preferences={"max_per_day": 2})
    season = _draft(friel)

    class Case:
        id = "f29"
        fixed = (yoga,)

        def settings(self) -> dict[str, Any]:
            return plan_builder.chosen_settings(friel.settings.data_dir)

    assert not plan_invariants._max_per_day(None, Case(), season, None, {})
    wednesdays = [
        [s for s in w["sessions"] if _weekday(s) == 2 and plan_preferences.takes_place(s)]
        for w in _load(season, "build")
    ]
    assert any(len(day) == 2 for day in wednesdays), wednesdays
