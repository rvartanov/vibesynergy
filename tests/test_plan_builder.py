"""The plan builder's settings: defaults from the plan, choices checked, saved in prefs."""

from __future__ import annotations

from datetime import date

import pytest
from tests_helpers import fixed_moments_as_events

from vibesynergy.query import plan_builder


def test_sport_guess_from_the_race_title() -> None:
    assert plan_builder._guess_sport("Hometown hele afstand") == {
        "sport": "triathlon",
        "distance": "full",
        "type": "road",
    }
    assert plan_builder._guess_sport("Cross triathlon")["type"] == "cross"
    assert plan_builder._guess_sport("Trail Ardennen")["distance"] == "ultra"
    assert plan_builder._guess_sport("Rotterdam")["sport"] == "run"
    # A name that says nothing: the race's distance decides.
    km = {"unit": "kilometer", "unitType": "distance", "value": 226.34}
    assert plan_builder._guess_sport("Hometown 2027", km)["distance"] == "full"
    half = {"unit": "meter", "unitType": "distance", "value": 113000}
    assert plan_builder._guess_sport("Hometown 2027", half)["distance"] == "middle"
    trail = {"unit": "kilometer", "unitType": "distance", "value": 110}
    assert plan_builder._guess_sport("Hometown trail", trail)["sport"] == "run"


def test_validate_takes_every_sport_distance_and_type() -> None:
    for sport, spec in plan_builder.SPORTS.items():
        for distance in spec["distances"]:
            for kind in spec["types"]:
                assert plan_builder.validate({"sport": sport, "distance": distance, "type": kind})
    value = plan_builder.validate(
        {
            "goal": {"new": {"name": " Autumn marathon ", "date": "2027-10-02", "priority": "B"}},
            "distance": "custom",
            "sport": "run",
            "custom": {"run_km": "42.2", "bike_km": 0},
            "hours_min": "5",
            "taper_weeks": "3",
        }
    )
    assert value["goal"] == {
        "new": {"name": "Autumn marathon", "date": "2027-10-02", "priority": "B"}
    }
    assert value["custom"] == {"run_km": 42.2}
    assert value["hours_min"] == 5.0 and value["taper_weeks"] == 3


@pytest.mark.parametrize(
    "bad",
    [
        [],
        {"sport": "skate"},
        {"sport": "run", "distance": "olympic"},
        {"sport": "triathlon", "type": "trail"},
        {"method": "Block Periodisation!"},
        {"sport_methods": {"run": "x y"}},
        {"hours_max": 60},
        {"rhythm": "4:1"},
        {"taper_weeks": 0},
        {"goal": {"new": {"name": "", "date": "2027-01-01"}}},
        {"goal": {"new": {"name": "X", "date": "soon"}}},
        {"colour": "red"},
    ],
)
def test_validate_refuses_bad_settings(bad) -> None:
    with pytest.raises(ValueError):
        plan_builder.validate(bad)


def test_draft_phases_and_hours() -> None:
    weeks = plan_builder._phases(12, 2, "3:1")
    assert weeks[-1] == ("race", "race") and weeks[-3:-1] == [("taper", "taper")] * 2
    assert weeks[-5:-3] == [("peak", "load")] * 2
    assert ("base", "recovery") in weeks  # the 3:1 rhythm puts in a recovery week
    hours = plan_builder._hours(weeks, 6.0, 10.0)
    loads = [h for (p, k), h in zip(weeks, hours, strict=True) if k == "load" and p != "peak"]
    assert loads[0] == 6.0 and loads[-1] == 10.0 and loads == sorted(loads)
    assert hours[-1] == 4.0  # race week: 40 % of the maximum


def test_recovery_week_follows_the_planned_hours_before_it() -> None:
    """Recovery = recovery_share x the planned (rounded) hours of the load week right before it,
    the peak week included (#679 P06)."""
    values = {
        "recovery_share": 0.5,
        "taper_shares": [0.7],
        "race_share": 0.4,
        "peak_share": 0.9,
    }
    weeks = [
        ("base", "load"),
        ("base", "load"),
        ("base", "recovery"),
        ("build", "load"),
        ("peak", "load"),
        ("peak", "recovery"),
        ("taper", "taper"),
        ("race", "race"),
    ]
    hours = plan_builder._hours(weeks, 6.0, 10.0, values)
    assert hours[:2] == [6.0, 8.0]
    assert hours[2] == 4.0  # half of the last base week
    assert hours[3] == 10.0
    assert hours[4] == 9.0  # peak week: 90 % of the maximum
    assert hours[5] == 4.5  # half of the peak week, not of the last build week (10 h)


def test_recovery_week_uses_the_rounded_planned_hours() -> None:
    values = {"recovery_share": 0.75, "taper_shares": [0.7], "race_share": 0.4, "peak_share": 1.0}
    weeks = [("base", "load"), ("base", "load"), ("base", "load"), ("base", "recovery")]
    hours = plan_builder._hours(weeks, 6.1, 9.1, values)
    assert hours[2] == 9.0
    assert hours[3] == 6.75  # 0.75 x 9.0 planned, not 0.75 x 9.1


def test_recovery_week_after_a_ramp_limited_load_week() -> None:
    """With a ramp limit the recovery week follows the hours actually planned."""
    values = {"recovery_share": 0.5, "taper_shares": [0.7], "race_share": 0.4, "peak_share": 1.0}
    begin = {"first_hours": 4.0, "ramp": 0.1, "block_ramp": None}
    weeks = [("base", "load"), ("base", "load"), ("base", "recovery")]
    hours = plan_builder._hours(weeks, 4.0, 12.0, values, begin)
    assert hours[1] == 4.5  # 4.0 x 1.1 = 4.4, rounded to the quarter
    assert hours[2] == 2.25


def test_load_weeks_rise_at_most_the_kb_ramp_without_a_recent_start() -> None:
    """Base and build load weeks are at most max_ramp above the load week before; the peak
    week is peak_share x the maximum and is not limited by it (#679 P06)."""
    values = {
        "recovery_share": 0.5,
        "taper_shares": [0.7],
        "race_share": 0.4,
        "peak_share": 0.9,
        "max_ramp": 0.1,
    }
    weeks = [("base", "load"), ("build", "load"), ("base", "recovery"), ("build", "load")]
    weeks += [("peak", "load")]
    hours = plan_builder._hours(weeks, 6.0, 12.0, values)
    assert hours[:2] == [6.0, 6.5]  # 6.0 x 1.1 = 6.6, rounded to the quarter
    assert hours[2] == 3.25  # half of the planned 6.5
    assert hours[3] == 7.25  # the ramp is counted from the load week before the recovery
    assert hours[4] == 10.75  # peak: 90 % of the maximum, not ramp-limited


def test_draft_for_a_new_race(runtime) -> None:
    from datetime import date

    from vibesynergy.portal import prefs

    prefs.save(
        runtime.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Test 70.3", "date": "2027-03-07", "priority": "A"}},
                "sport": "triathlon",
                "distance": "middle",
                "type": "road",
                "hours_min": 6,
                "hours_max": 10,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": True,
                "tests": True,
            }
        },
    )
    out = plan_builder.draft(runtime.engine, runtime.settings.data_dir, date(2026, 11, 9))
    assert out["start"] == "2026-11-16" and out["race_date"] == "2027-03-07"
    weeks = out["weeks"]
    assert len(weeks) == 16 and weeks[-1]["phase"] == "race"
    assert all(w["sessions"] for w in weeks)
    assert any(s["template"] == "run_brick" for w in weeks for s in w["sessions"])
    assert any(s["template"].endswith("_test") for w in weeks for s in w["sessions"])
    assert set(weeks[0]["sports"]) == {"swim", "ride", "run"}


def test_rest_days_and_fixed_moments_shape_the_draft(runtime) -> None:
    """when you train is part of building the plan, and editable later."""
    from datetime import date

    from vibesynergy.portal import prefs

    group = {"day": 1, "sport": "run", "name": "Loopgroep Stad", "minutes": 90}
    prefs.save(
        runtime.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Test 70.3", "date": "2027-03-07", "priority": "A"}},
                "sport": "triathlon",
                "distance": "middle",
                "type": "road",
                "rest_days": [5],
                "fixed": [group],
            }
        },
    )
    fixed_moments_as_events(runtime, date(2026, 11, 9))
    weeks = plan_builder.draft(runtime.engine, runtime.settings.data_dir, date(2026, 11, 9))[
        "weeks"
    ]
    for w in weeks:
        monday = date.fromisoformat(w["start"])
        friday = monday.toordinal() + 4
        assert all(date.fromisoformat(s["date"]).toordinal() != friday for s in w["sessions"])
        tuesday = [s for s in w["sessions"] if date.fromisoformat(s["date"]).weekday() == 1]
        if w["kind"] == "race":
            assert not any(s.get("fixed") for s in w["sessions"])
        else:
            # A moment from before #249 reads as a run moment that replaces an easy run (#249).
            assert [s["name"] for s in tuesday if s.get("fixed")] == ["Loopgroep Stad"]
            assert not [s for s in tuesday if s["sport"] == "run" and s.get("load") == "easy"]
    assert any(s.get("moved") for w in weeks for s in w["sessions"])


@pytest.mark.parametrize(
    "bad",
    [
        {"rest_days": [7]},
        {"rest_days": [0, 1, 2, 3, 4, 5]},
        {"fixed": [{"day": 1, "sport": "yoga", "name": "x", "minutes": 60}]},
        {"fixed": [{"day": 1, "sport": "run", "name": "", "minutes": 60}]},
        {"fixed": [{"day": 1, "kind": "pilates", "name": "x", "minutes": 60, "load": "max"}]},
        {"fixed": [{"day": 1, "sport": "run", "name": "x", "minutes": 5}]},
    ],
)
def test_when_you_train_is_checked(bad) -> None:
    with pytest.raises(ValueError):
        plan_builder.validate(bad)


def test_draft_weeks_show_the_current_plan_to_compare(runtime, monkeypatch) -> None:
    from datetime import date

    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_model

    prefs.save(
        runtime.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Test 70.3", "date": "2027-03-07", "priority": "A"}},
                "sport": "triathlon",
                "distance": "middle",
                "type": "road",
            }
        },
    )
    weeks = [
        {
            "monday": "2026-11-16",
            "phase": "Base 1",
            "kind": "load",
            "targets": [{"time_s": 3600 * 5}, {"time_s": 3600 * 3}],
        }
    ]
    monkeypatch.setattr(plan_model, "view", lambda engine, start, end: {"weeks": weeks})
    out = plan_builder.draft(runtime.engine, runtime.settings.data_dir, date(2026, 11, 9))
    first, second = out["weeks"][:2]
    assert first["current"] == {"phase": "Base 1", "kind": "load", "hours": 8.0}
    assert second["current"] is None


def test_defaults_take_the_hours_from_load_weeks_by_kind(runtime, monkeypatch) -> None:
    """The hours range comes from the weeks' kind and hours label, not from a word in a title."""
    from vibesynergy.query import training_plan

    weeks = [
        {"title": "Wk 1 · Base · load · ~6u45", "kind": "load", "hours_label": "~6u45"},
        {"title": "Wk 2 · Base · load · ~8u", "kind": "load", "hours_label": "~8u"},
        {"title": "Wk 3 · Base · recovery · ~4u", "kind": "recovery", "hours_label": "~4u"},
    ]
    monkeypatch.setattr(training_plan, "overview", lambda *_: {"races": [], "weeks": weeks})
    out = plan_builder.defaults(runtime.engine, date(2026, 11, 12))
    assert (out["hours_min"], out["hours_max"]) == (6.0, 8.0)


@pytest.mark.parametrize(
    ("sport", "distance", "low", "high"), [("triathlon", "full", 4, 7), ("run", "marathon", 4, 6)]
)
def test_draft_weeks_stay_within_their_hours(runtime, sport, distance, low, high) -> None:
    """Strength, tests and intervals count against the week's hours (#34)."""
    from datetime import date

    from vibesynergy.portal import prefs

    prefs.save(
        runtime.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Test race", "date": "2027-03-07", "priority": "A"}},
                "sport": sport,
                "distance": distance,
                "hours_min": low,
                "hours_max": high,
                "strength": True,
                "tests": True,
            }
        },
    )
    out = plan_builder.draft(runtime.engine, runtime.settings.data_dir, date(2026, 11, 9))
    for week in out["weeks"]:
        if week["kind"] in ("load", "recovery"):
            total = sum(s["minutes"] for s in week["sessions"]) / 60
            assert total <= week["hours"] + 0.25, (week["start"], total, week["hours"])


def test_each_sport_has_a_default_distance() -> None:
    for sport in plan_builder.SPORTS.values():
        assert sport["default"] in sport["distances"]


def test_light_session_templates_depend_on_the_week_only() -> None:
    """#679 P05: dropping a core or mobility session in one week leaves the templates of the
    later weeks as they were."""
    from datetime import date, timedelta

    light = {"per_week": 2}
    start = date(2027, 1, 4)  # a Monday
    weeks = [start + timedelta(days=7 * i) for i in range(6)]
    full = [[plan_builder._template_turn(m, light, k) for k in range(2)] for m in weeks]
    # the third week holds only one session: later weeks keep their templates
    short = [
        [plan_builder._template_turn(m, light, k) for k in range(1 if i == 2 else 2)]
        for i, m in enumerate(weeks)
    ]
    assert short[3:] == full[3:] and short[:2] == full[:2]
    assert full[0][0] != full[0][1]  # two in one week differ when there are several templates


@pytest.mark.parametrize("rhythm,cycle", [("3:1", 4), ("2:1", 3)])
@pytest.mark.parametrize("weeks", [16, 20, 24])
def test_recovery_rhythm_runs_on_over_the_base_to_build_change(rhythm, cycle, weeks) -> None:
    """#679 P03: no more than ``cycle - 1`` load weeks in a row, also over the phase change."""
    laid = plan_builder._phases(weeks, 2, rhythm)
    run = 0
    for phase, kind in laid:
        if phase not in ("base", "build"):
            break
        run = 0 if kind == "recovery" else run + 1
        assert run <= cycle - 1


@pytest.mark.parametrize("position", [0, 1, 2, 3])
def test_recovery_rhythm_start_position_carries_into_build(position) -> None:
    begin = {"base_done": 4, "build_done": 0, "phase": "base", "position": position}
    laid = plan_builder._phases(14, 2, "3:1", begin=begin)
    run = position
    for phase, kind in laid:
        if phase not in ("base", "build"):
            break
        run = 0 if kind == "recovery" else run + 1
        assert run <= 3 + 0
