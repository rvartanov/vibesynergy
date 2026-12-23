"""The plan follows the row "What you can use" (#256): the coming 14 days, one revision, one
undo for the sessions and the choice, and the sessions that come near later on."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest

from vibesynergy.query import (
    equipment_plan,
    plan_builder,
    plan_model,
    plan_revision,
    workout_library,
    workout_method,
)

TODAY = date(2027, 1, 4)  # a Monday


def _day(n: int) -> date:
    return TODAY + timedelta(days=n)


@pytest.fixture
def rt(runtime):
    plan_revision.apply(
        runtime.engine,
        reason="made-up plan",
        author="athlete",
        cause={"kind": "build"},
        today=TODAY - timedelta(days=1),
        horizon_end=_day(13),
        plan_id="made-up",
        new_plan={"name": "Made up", "start": TODAY, "end": _day(41)},
        sessions=[_session(n) for n in (0, 2, 9, 20)] + [_session(5, "mobility_ankle")],
    )
    return runtime


def _session(n: int, template: str = "strength_ms", choice: dict | None = None) -> dict:
    from vibesynergy.query import workout_rerender

    method = replace(workout_method.load(None), equipment=choice or {})
    done = workout_library.render(template, "en", method, on=_day(n))
    return {
        "date": _day(n),
        "name": done["name"],
        "sport": done["type"],
        "description": done["text"],
        "slot": template.split("_")[0],
        "template": workout_rerender.stamp(done, method, "en"),
        "layer": "season",
    }


def _texts(rt) -> dict[int, str]:
    rows = equipment_plan._rows(rt.engine, "made-up", TODAY, _day(41))
    return {(r["date"] - TODAY).days: plan_model.session_text(r) for r in rows.values()}


def _choice(rt) -> dict:
    return plan_builder.chosen_settings(rt.settings.data_dir).get("equipment") or {}


def test_saving_adapts_the_coming_14_days_only(rt) -> None:
    done = equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert (done["changed"], done["by_hand"], done["error"]) == (2, 0, None)
    texts = _texts(rt)
    fitted = {n for n, text in texts.items() if "BARBELL_BACK_SQUAT" not in text}
    assert fitted == {2, 9, 5}  # not today, not day 20; the mobility session never had one
    assert "Fits what you can use" not in texts[5]


def test_undo_puts_the_sessions_and_the_ticks_back(rt) -> None:
    before = _texts(rt)
    plan_builder_settings = {"equipment": {"off": ["fins"], "weights": {"plate": 2.5}}}
    from vibesynergy.portal import prefs

    prefs.save(rt.settings.data_dir, {"plan_builder": plan_builder_settings})
    done = equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert _choice(rt)["weights"] == {"plate": 2.5}
    plan_revision.revert(rt.engine, done["revision"], author="portal", today=TODAY)
    assert equipment_plan.restore(rt.engine, rt.settings.data_dir, done["revision"])
    assert _texts(rt) == before
    assert _choice(rt) == plan_builder_settings["equipment"]
    # The same choice again works again.
    assert equipment_plan.save(rt, ["barbell"], [], TODAY)["changed"] == 2


def test_an_undo_keeps_a_later_choice(rt) -> None:
    done = equipment_plan.save(rt, ["barbell"], [], TODAY)
    equipment_plan.save(rt, ["barbell", "band"], [], TODAY)
    assert not equipment_plan.restore(rt.engine, rt.settings.data_dir, done["revision"])
    assert _choice(rt)["off"] == ["barbell", "band"]


def test_ticking_again_brings_the_exercise_back_and_no_change_does_nothing(rt) -> None:
    before = _texts(rt)
    equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert equipment_plan.save(rt, ["barbell"], [], TODAY)["revision"] is None
    assert equipment_plan.save(rt, [], [], TODAY)["changed"] == 2
    assert _texts(rt) == before


def test_a_period_changes_only_its_own_days(rt) -> None:
    away = [{"item": "barbell", "from": _day(8).isoformat(), "to": _day(10).isoformat()}]
    assert equipment_plan.save(rt, [], away, TODAY)["changed"] == 1
    assert [n for n, t in _texts(rt).items() if "Fits what you can use" in t] == [9]
    page = equipment_plan.page(rt.engine, rt.settings.data_dir, _day(11))
    assert page["away"] == []  # over
    with pytest.raises(ValueError):
        equipment_plan.save(rt, [], [{**away[0], "to": TODAY.isoformat()}], TODAY)


def test_a_session_with_its_own_text_stays_and_is_counted(rt) -> None:
    text = _texts(rt)[2].replace("sets=", "weight=60kg src=recent sets=", 1)
    ident = next(i for i, r in equipment_plan._rows(rt.engine, "made-up", _day(2), _day(2)).items())
    plan_model.set_session(
        rt.engine,
        session_id=ident,
        day=_day(2),
        name="Own strength",
        sport="WeightTraining",
        description=text,
        reason="own",
        author="portal",
    )
    done = equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert (done["changed"], done["by_hand"]) == (1, 1)
    assert _texts(rt)[2] == text


def test_later_sessions_follow_when_they_come_near(rt) -> None:
    equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert equipment_plan.keep(rt, _day(1))["changed"] == 0
    assert equipment_plan.keep(rt, _day(12))["changed"] == 0  # in the window, not near
    done = equipment_plan.keep(rt, _day(13))
    assert done["changed"] == 1
    # The athlete puts it back: it stays.
    plan_revision.revert(rt.engine, done["revision"], author="portal", today=_day(13))
    assert not equipment_plan.restore(rt.engine, rt.settings.data_dir, done["revision"])
    assert equipment_plan.keep(rt, _day(14))["changed"] == 0
    assert "BARBELL_BACK_SQUAT" in _texts(rt)[20]


def test_a_technique_swim_follows_the_swim_gear(rt) -> None:
    from vibesynergy.query import swim_drills

    method = workout_method.load(None)
    plan = method.settings[workout_method.SWIM_DRILLS]
    n = 2
    focus = swim_drills.focus_for_week(plan, _day(n).isocalendar()[1])
    item = next(k for d in plan["focus"][focus]["drills"] for k in d["equipment"])
    swim = workout_library.render(
        "swim_technique", "en", method, on=_day(n), week=_day(n).isocalendar()[1]
    )
    from vibesynergy.query import workout_rerender

    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_day(n),
        name=swim["name"],
        sport="Swim",
        description=swim["text"],
        reason="made up",
        author="mcp",
        template=workout_rerender.stamp(swim, method, "en"),
    )
    assert equipment_plan.save(rt, [item], [], TODAY)["changed"] == 1
    assert equipment_plan.save(rt, [], [], TODAY)["changed"] == 1


def test_a_change_of_only_the_equipment_does_not_rebuild_the_season(rt) -> None:
    from vibesynergy.coach_runner import replan

    before = replan._settings(rt)
    old = {"settings": {**before, "equipment": "a-hash-from-before"}}
    equipment_plan.save(rt, ["barbell"], [], TODAY)
    after = replan.fingerprint(rt, TODAY)
    assert after["settings"] == before
    full = {**after, **old}
    assert "settings" not in replan.changes(full, after)


def test_an_approved_equipment_change_is_carried_out_at_once(rt, monkeypatch) -> None:
    from vibesynergy.core import timeutil
    from vibesynergy.query import plan_proposals

    monkeypatch.setattr(timeutil, "today_in", lambda zone: TODAY)
    done = plan_proposals.execute(
        rt.engine,
        plan_proposals.SETTINGS_TOOL,
        {"settings": {"equipment": {"off": ["barbell"]}}},
        author="mcp",
        reason="no barbell",
        data_dir=rt.settings.data_dir,
        rt=rt,
    )
    assert done["revision"]
    assert "Fits what you can use" in _texts(rt)[2]
