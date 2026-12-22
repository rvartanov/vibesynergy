"""What the athlete cannot use shapes the swim drills (#256)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from vibesynergy.query import equipment, plan_builder, swim_drills, workout_library, workout_method

DAY = date(2027, 1, 6)
FINS_AWAY = {"away": [{"item": "fins", "from": "2027-01-04", "to": "2027-01-10"}]}


def _week_of(focus_item: str) -> int:
    """An ISO week whose drill focus names ``focus_item``."""
    plan = workout_method.load(None).settings[workout_method.SWIM_DRILLS]
    for week, focus in enumerate(plan["foci"], start=1):
        if any(focus_item in d["equipment"] for d in plan["focus"][focus]["drills"]):
            return week
    raise AssertionError(focus_item)


def _render(choice: dict, on: date) -> str:
    method = replace(workout_method.load(None), equipment=choice)
    return workout_library.render("swim_technique", "en", method, on=on, week=_week_of("fins"))[
        "text"
    ]


def test_an_item_switched_off_takes_the_plain_cue() -> None:
    method = workout_method.load(None)
    plan = method.settings[workout_method.SWIM_DRILLS]
    focus = swim_drills.focus_for_week(plan, _week_of("fins"))
    drill = next(d for d in plan["focus"][focus]["drills"] if d["equipment"] == ["fins"])
    full = _render({}, DAY)
    without = _render({"off": ["fins"]}, DAY)
    assert drill["cue"]["en"] in full
    assert drill["cue"]["en"] not in without
    assert drill["plain"]["en"] in without
    assert "fins" not in without.splitlines()[0].lower()  # the gear line


def test_a_period_applies_only_on_its_dates() -> None:
    off = _render({"off": ["fins"]}, DAY)
    assert _render(FINS_AWAY, DAY) == off
    assert _render(FINS_AWAY, date(2027, 1, 11)) == _render({}, DAY)


def test_the_setting_is_checked_and_stored() -> None:
    stored = plan_builder.validate({"equipment": {"off": ["fins", "fins"], **FINS_AWAY}})
    assert stored["equipment"] == {"off": ["fins"], **FINS_AWAY}
    for wrong in (
        {"off": "fins"},
        {"off": ["<script>"]},
        {"other": []},
        {"away": [{"item": "fins", "from": "2027-01-10", "to": "2027-01-04"}]},
    ):
        with pytest.raises(ValueError):
            plan_builder.validate({"equipment": wrong})


def test_a_method_without_data_dir_stays_as_it_is() -> None:
    method = workout_method.load(None)
    assert equipment.athlete(method, None) is method


def test_the_plan_form_saves_the_ticks() -> None:
    from vibesynergy.coach_runner import functions
    from vibesynergy.query import chat_results

    details = functions.clean_details({"settings": {"equipment": {"off": ["fins"]}}})
    change = chat_results.settings_change({"details": details}, {})
    assert change["equipment"] == {"off": ["fins"]}
