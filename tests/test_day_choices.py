"""#290 F19, F33, F29: the builder's day choices per sport.

The general "hard days" and "longest session" are gone: their wish moves to the per-sport
key and long-session days, on load and on save, idempotent. The form (and the plan notes)
warn when chosen days contradict each other. A key session keeps to its sport's own days:
it takes the day of an easy session of its sport rather than landing next to another
sport's long session or the day after a long session. "At most sessions a day" counts the
builder's own sessions: an easy or optional fixed moment takes no slot. The KB is the seed
Friel method with synthetic limits (``test_plan_complete``); all settings are made up."""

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


# --- F19: the old choices move to the per-sport days --------------------------------------------

OLD = {
    "ride_days": [2, 5],
    "run_days": [1, 3, 6],
    "hard_days": [1, 4, 5],
    "easy_days": [4],
    "longest": "weekend",
    "key_time": ["morning"],
}


def test_old_choices_move_to_the_per_sport_days_once() -> None:
    new = plan_preferences.migrate(OLD, ("swim", "ride", "run"))
    assert "hard_days" not in new and "longest" not in new
    # Hard days within the sport's own days (Friday stays easy, so it goes when others remain).
    assert new["key_ride_days"] == [5]
    assert new["key_run_days"] == [1]
    assert new["key_swim_days"] == [1, 5]  # no swim days: the hard days, without the easy one
    # The weekend within the sport's own days; swimming has no long-session day.
    assert new["long_ride_days"] == [5]
    assert new["long_run_days"] == [6]
    assert "long_swim_days" not in new
    assert new["key_time"] == ["morning"] and new["easy_days"] == [4]
    assert plan_preferences.migrate(new, ("swim", "ride", "run")) == new  # idempotent


def test_a_per_sport_choice_already_there_wins() -> None:
    old = {"hard_days": [1], "longest": "weekday", "key_run_days": [3], "long_run_days": [6]}
    new = plan_preferences.migrate(old, ("run",))
    assert new == {"key_run_days": [3], "long_run_days": [6]}


def test_stored_settings_read_the_new_way_on_load_and_save(runtime) -> None:
    """Settings stored before #290 F19 (written straight to the file, as an old version
    did) read without the old keys, for the plan's own sports only; the next save stores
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
        "easy_days": [4],
        "key_time": ["morning"],
        "key_run_days": [1],
        "long_run_days": [6],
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


def test_contradicting_day_choices_are_found() -> None:
    p = {
        "ride_days": [2, 5],
        "key_ride_days": [4],
        "easy_days": [4],
        "run_days": [6],
        "long_run_days": [6],
    }
    found = plan_preferences.conflicts(p, ("ride", "run"), [0])
    assert found == [
        {"kind": "key_easy", "sport": "ride", "days": [4]},
        {"kind": "key_outside", "sport": "ride", "days": [4]},
        {"kind": "only_long", "sport": "run", "days": [6]},
    ]
    (note,) = plan_preferences.conflict_notes(p, ("ride", "run"), [0])
    assert note["kind"] == "preference_conflict"
    assert (
        "fietsen: een dag voor sleutelsessies is ook een dag die rustig blijft (vr)"
        in (note["text"])
    )
    assert not plan_preferences.conflict_notes({"ride_days": [2]}, ("ride",), [])


# --- F33: a key session keeps to its sport's days -----------------------------------------------


def test_the_key_ride_stays_off_the_day_after_the_long_ride(friel) -> None:
    """Ride days Wednesday and Saturday, the old hard days Tuesday, Friday and Saturday,
    Friday easy (the athlete's settings of before): after the move the key ride wants
    Saturday, which the long ride holds. Wednesday would break the method's hard-day
    spacing next to Tuesday's run key, so the key ride stays on Tuesday with the other key
    sessions; never Sunday next to the long run, the day after the long ride. The notes name
    the wish not kept, and the new invariant holds."""
    _settings(
        friel,
        fixed=[],
        preferences={
            "ride_days": [2, 5],
            "hard_days": [1, 4, 5],
            "easy_days": [4],
            "long_ride_days": [5],
            "long_run_days": [6],
        },
    )
    season = _draft(friel)
    build = _load(season, "build")
    assert build
    for w in build:
        keys = [s for s in w["sessions"] if s["sport"] == "ride" and s.get("role") == "key1"]
        assert keys
        for key in keys:
            assert _weekday(key) not in (0, 4, 6), (w["start"], key["date"])
    assert any(n.get("preference") == "key_ride_days" for n in season["notes"])
    assert not [n for n in season["notes"] if n.get("kind") == "preference_conflict"]

    class Case:
        id = "f33"
        fixed = ()

        def settings(self) -> dict[str, Any]:
            return plan_builder.chosen_settings(friel.settings.data_dir)

    assert not plan_invariants._key_day(None, Case(), season, None, {})


def _at(monday: date, d: int, sport: str, role: str, load: str = "easy") -> dict[str, Any]:
    day = (monday + timedelta(days=d)).isoformat()
    return {"date": day, "sport": sport, "role": role, "load": load, "name": f"{sport} {role}"}


def test_a_key_session_takes_the_day_of_an_easy_session_of_its_sport() -> None:
    """The key ride's chosen day (Saturday) holds the long ride; Wednesday, the other ride
    day, holds an easy ride: the key ride takes Wednesday and the easy ride goes to a day
    that fits it, not the other way round onto a day outside the ride days."""
    monday = date(2027, 3, 1)
    week = plan_preferences.Week(
        monday, {"ride_days": [2, 5], "key_ride_days": [5]}, doubles=False, limit=2, gap=2
    )
    sessions = [
        _at(monday, 2, "ride", "easy"),
        _at(monday, 5, "ride", "long", "moderate"),
        _at(monday, 6, "run", "long", "moderate"),
        _at(monday, 0, "ride", "key1", "hard"),
        _at(monday, 0, "run", "easy"),
    ]
    out = plan_preferences.arrange(week, sessions)
    by_role = {(s["sport"], s["role"]): (date.fromisoformat(s["date"]) - monday).days for s in out}
    assert by_role[("ride", "key1")] == 2
    assert by_role[("ride", "easy")] != 2
    assert by_role[("ride", "long")] == 5


def test_the_key_day_invariant_sees_a_key_after_the_long_ride() -> None:
    monday = date(2027, 3, 1)

    def at(d: int, sport: str, role: str, load: str = "easy") -> dict[str, Any]:
        return _at(monday, d, sport, role, load)

    week = {
        "start": monday.isoformat(),
        "kind": "load",
        "races": [],
        "sessions": [
            at(2, "ride", "easy"),
            at(5, "ride", "long", "moderate"),
            at(6, "run", "long", "moderate"),
            at(6, "ride", "key1", "hard"),
        ],
    }

    class Case:
        id = "made-up"

        def settings(self) -> dict[str, Any]:
            return {"sport": "triathlon", "preferences": {"ride_days": [2, 5]}}

    found = plan_invariants._key_day(None, Case(), {"weeks": [week]}, None, {})
    assert [f.invariant for f in found] == ["prefs.key_day"]
    week["sessions"][3] = at(2, "ride", "key1", "hard")
    week["sessions"][0] = at(6, "ride", "easy")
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
