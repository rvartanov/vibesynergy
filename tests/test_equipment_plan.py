"""The plan follows the row "What you can use" (#256): the coming 14 days, one revision, one
undo for the sessions and the choice, and the sessions that come near later on."""

from __future__ import annotations

import re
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
    workout_rerender,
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
    own = _texts(rt)[2]
    assert "weight=60kg src=recent" in own
    done = equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert (done["changed"], done["by_hand"]) == (1, 1)
    assert _texts(rt)[2] == own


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


def _rows(rt) -> dict[int, dict]:
    rows = equipment_plan._rows(rt.engine, "made-up", TODAY, _day(41))
    return {(r["date"] - TODAY).days: r for r in rows.values()}


def test_a_session_the_athlete_moved_stays_and_is_counted(rt) -> None:
    ident = _rows(rt)[2]["id"]
    plan_model.move_session(
        rt.engine, session_id=ident, day=_day(3), reason="moved", author="portal"
    )
    version = _rows(rt)[3]["version"]
    done = equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert (done["changed"], done["by_hand"]) == (1, 1)
    assert _rows(rt)[3]["version"] == version
    assert version in plan_builder.agreements(rt.engine, "made-up")


def test_a_session_from_outside_the_season_layer_keeps_its_place(rt) -> None:
    new = _session(12)
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_day(12),
        name=new["name"],
        sport="WeightTraining",
        description=new["description"],
        reason="made up",
        author="mcp",
        template=new["template"],
    )
    equipment_plan.save(rt, ["barbell"], [], TODAY)
    rows = _rows(rt)
    assert "Fits what you can use" in plan_model.session_text(rows[12])
    assert not plan_model.season_beyond(rows[12], _day(8))
    assert plan_model.season_beyond(rows[9], _day(8))


def test_the_undo_of_another_revision_stops_nothing(rt) -> None:
    other = plan_revision.apply(
        rt.engine,
        reason="another change",
        author="athlete",
        cause={"kind": "settings"},
        today=TODAY,
        horizon_end=_day(13),
        sessions=[{"id": _rows(rt)[20]["id"], "remove": True}],
    )
    plan_revision.revert(rt.engine, other["revision"], author="portal", today=TODAY)
    equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert equipment_plan.keep(rt, _day(14))["changed"] == 1


def test_an_undo_through_mcp_puts_the_ticks_back(rt) -> None:
    from vibesynergy.query import plan_proposals

    done = equipment_plan.save(rt, ["barbell"], [], TODAY)
    plan_proposals.execute(
        rt.engine,
        "vibesynergy_plan_revision_revert",
        {"revision_id": done["revision"]},
        author="mcp",
        reason="undo",
        rt=rt,
    )
    assert not _choice(rt).get("off")


def test_a_change_inside_a_replan_run_keeps_the_first_choice_for_the_undo(rt) -> None:
    from vibesynergy.portal import prefs

    data_dir = rt.settings.data_dir
    revision = plan_revision.apply(
        rt.engine,
        reason="a replan run",
        author="vibesynergy",
        cause={"kind": "settings"},
        today=TODAY,
        horizon_end=_day(13),
        sessions=[{"id": _rows(rt)[20]["id"], "remove": True}],
    )["revision"]
    for off in (["barbell"], ["barbell", "dumbbells"]):
        before = _choice(rt)
        prefs.save(data_dir, {"plan_builder": {"equipment": {"off": off}}})
        done = equipment_plan.fit(
            rt.engine,
            data_dir,
            TODAY,
            author="vibesynergy",
            reason="r",
            before=before,
            revision=revision,
        )
        assert done["changed"] == 2
    plan_revision.revert(rt.engine, revision, author="portal", today=TODAY)
    assert equipment_plan.restore(rt.engine, data_dir, revision)
    assert not _choice(rt).get("off")


def _new_method(monkeypatch, change) -> None:
    """The article is edited: the sessions in the plan were built with the version before."""
    from copy import deepcopy

    seed = workout_method.load(None)
    old, new = replace(seed, version=1), replace(deepcopy(seed), version=2)
    change(new)
    monkeypatch.setattr(workout_method, "load", lambda engine: new)
    monkeypatch.setattr(workout_method, "versions", lambda engine: [new, old])


def _stamped_with(monkeypatch, version: int) -> None:
    from vibesynergy.query import workout_rerender

    planned = workout_rerender._planned

    def rows(engine, start, also=frozenset()):
        out = [dict(r) for r in planned(engine, start, also)]
        for r in out:
            made = (r.get("workout") or {}).get("template")
            if made:
                r["workout"] = {**r["workout"], "template": {**made, "method_version": version}}
        return out

    monkeypatch.setattr(workout_rerender, "_planned", rows)


def test_a_change_of_only_the_method_is_no_equipment_revision(rt, monkeypatch) -> None:
    equipment_plan.save(rt, ["barbell"], [], TODAY)

    def change(method) -> None:
        for exercise in method.templates["strength_ms"]["exercises"]:
            exercise["rest_s"] = 77

    _new_method(monkeypatch, change)
    _stamped_with(monkeypatch, 1)
    assert equipment_plan.keep(rt, _day(1))["changed"] == 0
    assert equipment_plan.save(rt, [], [], TODAY)["changed"] == 2


def test_a_swim_built_with_an_older_method_follows_the_swim_gear(rt, monkeypatch) -> None:
    from vibesynergy.query import swim_drills, workout_rerender

    method = workout_method.load(None)
    plan = method.settings[workout_method.SWIM_DRILLS]
    week = _day(2).isocalendar()[1]
    drills = plan["focus"][swim_drills.focus_for_week(plan, week)]["drills"]
    item = next(k for d in drills for k in d["equipment"])
    swim = workout_library.render("swim_technique", "en", method, on=_day(2), week=week)
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_day(2),
        name=swim["name"],
        sport="Swim",
        description=swim["text"],
        reason="made up",
        author="mcp",
        template=workout_rerender.stamp(swim, method, "en"),
    )

    def change(new) -> None:
        for focus in new.settings[workout_method.SWIM_DRILLS]["focus"].values():
            for drill in focus["drills"]:
                for key in ("cue", "plain"):
                    if key in drill:
                        drill[key] = {lang: "Another cue" for lang in ("nl", "en")}

    _new_method(monkeypatch, change)
    _stamped_with(monkeypatch, 1)
    assert equipment_plan.save(rt, [item], [], TODAY)["changed"] == 1


def test_equipment_held_with_another_change_still_goes_on_its_own(rt, monkeypatch) -> None:
    from vibesynergy.coach_runner import replan
    from vibesynergy.query import plan_changes

    calls = []
    monkeypatch.setattr(plan_changes, "follow", lambda rt, **kw: calls.append(kw) or {})
    base = {"kind": "follow", "races": [], "limits": {}, "author": "athlete", "request": None}
    replan.hold(rt, {**base, "settings": ["equipment"], "equipment_before": {"off": []}})
    replan.hold(rt, {**base, "settings": ["days"], "equipment_before": None})
    replan.release(rt)
    assert [c["settings"] for c in calls] == [["equipment"], ["days"]]
    assert calls[0]["equipment_before"] == {"off": []}
    assert calls[0]["queue"] is False  # the days queue it
    calls.clear()
    replan.hold(rt, {**base, "settings": ["equipment"], "equipment_before": {"off": []}})
    replan.hold(rt, {**base, "settings": [], "races": [["race-a", None]]})
    replan.release(rt)
    assert [c["queue"] for c in calls if "queue" in c] == [True]


def test_an_own_session_put_back_by_an_undo_is_still_the_athletes(rt) -> None:
    ident = _rows(rt)[2]["id"]
    plan_model.move_session(
        rt.engine, session_id=ident, day=_day(3), reason="moved", author="portal"
    )
    revision = plan_revision.apply(
        rt.engine,
        reason="another change",
        author="athlete",
        cause={"kind": "settings"},
        today=TODAY,
        horizon_end=_day(13),
        sessions=[{"id": ident, "remove": True}],
    )["revision"]
    plan_revision.revert(rt.engine, revision, author="portal", today=TODAY)
    done = equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert (done["changed"], done["by_hand"]) == (1, 1)


def test_a_kept_session_that_asks_for_nothing_missing_is_not_counted(rt) -> None:
    equipment_plan.save(rt, ["barbell", "dumbbells", "band", "cable_machine"], [], TODAY)
    plan_model.move_session(
        rt.engine, session_id=_rows(rt)[2]["id"], day=_day(3), reason="moved", author="portal"
    )
    done = equipment_plan.save(rt, ["barbell"], [], TODAY)
    assert (done["changed"], done["by_hand"]) == (2, 0)  # the session on day 9 and the mobility


def test_what_still_asks_in_mobility_and_swimming() -> None:
    from vibesynergy.query import workout_method

    method = workout_method.load(None)
    for lang in ("nl", "en"):
        for template, item, extra in (
            ("mobility_ankle", "foam_roller", {}),
            ("mobility_focus_hips", "dumbbells", {}),
            ("swim_technique", "snorkel", {"week": 1}),
        ):
            for off in ([], [item]):
                fitted = replace(method, equipment={"off": off})
                text = workout_library.render(template, lang, fitted, on=_day(2), **extra)["text"]
                assert equipment_plan._asks(method, text, {item}) is not bool(off)


def test_what_was_stored_elsewhere_in_the_meantime_stays(rt) -> None:
    away = [{"item": "band", "from": _day(3).isoformat(), "to": _day(9).isoformat()}]
    equipment_plan.save(rt, ["fins"], away, TODAY)
    seen = {"off": [], "away": []}  # the form was opened before that
    done = equipment_plan.save(rt, ["barbell"], [], TODAY, seen)
    assert (done["off"], done["away"]) == (["fins", "barbell"], away)
    seen = {"off": ["fins", "barbell"], "away": away}
    done = equipment_plan.save(rt, ["fins"], [], TODAY, seen)
    assert (_choice(rt)["off"], _choice(rt)["away"]) == (["fins"], [])


def test_saving_again_tries_again(rt, monkeypatch) -> None:
    real = plan_revision.apply

    def fails(*args, **kw):
        raise ValueError("not now")

    monkeypatch.setattr(plan_revision, "apply", fails)
    assert equipment_plan.save(rt, ["barbell"], [], TODAY)["error"]
    monkeypatch.setattr(plan_revision, "apply", real)
    assert equipment_plan.save(rt, ["barbell"], [], TODAY)["changed"] == 2


def test_other_weights_still_go_to_the_replan(rt, monkeypatch) -> None:
    from vibesynergy.coach_runner import replan
    from vibesynergy.query import plan_changes

    before = replan.fingerprint(rt, TODAY)
    plan_changes.save_settings(
        rt.settings.data_dir, {"equipment": {"weights": {"dumbbells": [10, 20]}}}
    )
    after = replan.fingerprint(rt, TODAY)
    assert replan.changes(before, after)["settings"] == {"added": ["equipment"]}
    old = {**after, "settings": {**after["settings"], "equipment": "a-hash-from-before"}}
    assert "settings" not in replan.changes(old, after)
    queued = []
    monkeypatch.setattr(replan, "queue_now", lambda rt, **kw: queued.append(kw) or {})
    done = plan_changes.follow(
        rt, settings=["equipment"], author="mcp", today=TODAY, equipment_before={}
    )
    assert len(queued) == 1 and done["equipment"]["changed"] == 0


@pytest.mark.parametrize("drills", [2, 4, 8])
def test_a_short_technique_swim_from_before_follows_the_swim_gear(rt, drills) -> None:
    """Stored when its text still explained every drill of the focus."""
    from vibesynergy.query import swim_drills

    method = workout_method.load(rt.engine)
    before = replace(method, settings={**method.settings, swim_drills.EVERY: True})
    week = _day(3).isocalendar()[1]
    made = workout_library.render("swim_technique", "nl", before, week=week, drills=drills)
    assert made["text"].count("• ") == 4
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_day(3),
        name=made["name"],
        sport="Swim",
        description=made["text"],
        slot="swim",
        reason="made up",
        author="mcp",
        template=workout_rerender.stamp(made, method, "nl"),
    )
    gear = [x for x in equipment_plan.groups(method)["swim"] if x != "pool"]
    assert equipment_plan.save(rt, gear, [], TODAY)["changed"] >= 1
    text = _texts(rt)[3]
    assert "snorkel" not in text and "· boei" not in text and "· zoomers" not in text
    assert text.count("• ") == drills // 2


def test_the_hundreds_of_a_technique_swim_count_too() -> None:
    from vibesynergy.query import swim_drills

    method = workout_method.load(None)
    plan = method.settings[workout_method.SWIM_DRILLS]
    week = next(w for w in range(1, 9) if swim_drills.focus_for_week(plan, w) == "length")
    text = workout_library.render("swim_technique", "nl", method, on=_day(2), week=week)["text"]
    hundreds = text.split("5x")[-1]
    assert equipment_plan._asks(method, hundreds, {"pull_buoy"})
    assert not equipment_plan._asks(method, hundreds, {"fins"})


def test_rides_follow_a_power_meter_and_a_structured_template_too(rt) -> None:
    for n, template in ((3, "ride_endurance"), (4, "ride_tempo")):
        new = _session(n, template)
        plan_model.set_session(
            rt.engine,
            session_id=None,
            day=_day(n),
            name=new["name"],
            sport="Ride",
            description=new["description"],
            reason="made up",
            author="mcp",
            template=new["template"],
        )
    before = _texts(rt)
    done = equipment_plan.save(rt, ["power_meter"], [], TODAY)
    assert (done["changed"], done["by_hand"]) == (2, 0)
    assert all("LTHR" in _texts(rt)[n] for n in (3, 4))
    assert equipment_plan.save(rt, [], [], TODAY)["changed"] == 2
    assert _texts(rt) == before


def test_a_ride_with_its_own_power_target_is_counted() -> None:
    method = workout_method.load(None)
    off = {"power_meter"}
    assert equipment_plan._asks(method, "- 20m 85-90% 90rpm", off, "ride")
    assert equipment_plan._asks(method, "- 20m 200w", off, "ride")
    assert not equipment_plan._asks(method, "- 20m 85-90% LTHR", off, "ride")
    assert not equipment_plan._asks(method, "- 20m Z2 HR", off, "ride")
    assert not equipment_plan._asks(method, "- 20m 85-90%", set(), "ride")


def _put(rt, n: int, template: str, note: str = "", sport: str = "Ride") -> None:
    new = _session(n, template)
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_day(n),
        name=new["name"],
        sport=sport,
        description=note + new["description"],
        reason="made up",
        author="mcp",
        template=new["template"] | ({"optional": True, "time": "morning"} if note else {}),
    )


def test_a_planned_ftp_test_becomes_a_ride_of_the_same_length(rt) -> None:
    _put(rt, 3, "ride_ftp_test")
    before = _rows(rt)[3]
    done = equipment_plan.save(rt, ["power_meter"], [], TODAY)
    assert (done["changed"], done["by_hand"]) == (1, 0)
    after = _rows(rt)[3]
    assert after["workout"]["template"]["id"] == "ride_endurance"
    assert "FTP" not in after["name"]
    assert abs(after["duration_s"] - before["duration_s"]) <= 300
    equipment_plan.save(rt, [], [], TODAY)  # there again: the test is back
    back = _rows(rt)[3]
    assert back["workout"]["template"]["id"] == "ride_ftp_test"
    assert (back["name"], back["duration_s"]) == (before["name"], before["duration_s"])


def test_an_optional_ride_keeps_the_reason(rt) -> None:
    note = plan_builder.STREAK_REASON.format(n=7) + "\n"
    _put(rt, 3, "ride_endurance", note)
    before = _texts(rt)[3]
    equipment_plan.save(rt, ["power_meter"], [], TODAY)
    row = _rows(rt)[3]
    assert _texts(rt)[3].startswith(note) and "LTHR" in _texts(rt)[3]
    assert row["workout"]["template"]["optional"] is True
    assert row["workout"]["template"]["time"] == "morning"
    equipment_plan.save(rt, [], [], TODAY)
    assert _texts(rt)[3] == before


def test_a_fixed_ride_follows_the_power_meter(rt) -> None:
    moment = {
        "kind": "ride",
        "name": "Club",
        "time": "morning",
        "load": "easy",
        "minutes": 90,
        "counts_toward_hours": True,
        "day": 0,
        "frequency": "weekly",
    }
    method = replace(workout_method.load(None), lang="en")
    new = plan_builder._moment_session(moment, _day(3).isoformat(), method)
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_day(3),
        name=new["name"],
        sport="Ride",
        description=new["description"],
        reason="made up",
        author="mcp",
        template={"id": "fixed", "moment": "m", "built": new["built"]},
    )
    before = _texts(rt)[3]
    assert equipment_plan.save(rt, ["power_meter"], [], TODAY)["changed"] == 1
    row, text = _rows(rt)[3], _texts(rt)[3]
    assert text.splitlines()[0] == before.splitlines()[0] and "LTHR" in text
    assert row["workout"]["template"]["moment"] == "m" and row["name"] == new["name"]
    equipment_plan.save(rt, [], [], TODAY)
    assert _texts(rt)[3] == before


def test_a_hill_session_follows_the_hill_and_comes_back(rt) -> None:
    _put(rt, 3, "run_hills", sport="Run")
    before = _rows(rt)[3]
    assert equipment_plan.save(rt, ["hills"], [], TODAY)["changed"] == 1
    flat = _rows(rt)[3]
    assert flat["workout"]["template"]["id"] == "run_hills"  # so it keeps its role
    assert flat["name"] == "Flat intervals 8x1'" and flat["duration_s"] == before["duration_s"]
    assert equipment_plan.save(rt, ["hills"], [], TODAY)["changed"] == 0
    assert equipment_plan.save(rt, [], [], TODAY)["changed"] == 1
    back = _rows(rt)[3]
    assert (back["name"], plan_model.session_text(back)) == (
        before["name"],
        plan_model.session_text(before),
    )


def test_a_hill_session_of_a_training_method_gets_the_other_name() -> None:
    found = workout_method.load(None)
    own = {"own_hills": found.values("run_hills") | {"sport": "run"}}
    flat = {**found.settings["run_flat"], "templates": ["own_hills"]}
    current = replace(
        found,
        version=3,
        templates={**found.templates, **own},
        settings={**found.settings, "run_flat": flat},
    )
    older = replace(found, version=2)
    made = {"id": "own_hills", "method_version": 2}
    names = workout_rerender._template_names([older, current], made, "en", {})
    assert names == {"Hill repeats 8x1'", "Flat intervals 8x1'"}


def test_an_own_uphill_session_is_counted() -> None:
    method = workout_method.load(None)
    text = workout_library.render("run_hills", "en", method)["text"]
    assert equipment_plan._asks(method, text, {"hills"}, "run")
    assert not equipment_plan._asks(method, text, {"fins"}, "run")
    assert not equipment_plan._asks(method, "- Easy 30m Z2 HR", {"hills"}, "run")


def _status(rt, n: int) -> str:
    rows = equipment_plan._rows(rt.engine, "made-up", _day(n), _day(n), status=None)
    [row] = [r for r in rows.values() if r["slot"] == "swim"]
    return row["status"]


def _pool(first: int, last: int) -> list[dict]:
    return [{"item": "pool", "from": _day(first).isoformat(), "to": _day(last).isoformat()}]


def _swims(rt, *days: int) -> None:
    for n in days:
        new = _session(n, "swim_endurance")
        plan_model.set_session(
            rt.engine,
            session_id=None,
            day=_day(n),
            name=new["name"],
            sport="Swim",
            description=new["description"],
            slot="swim",
            reason="made up",
            author="mcp",
            template=new["template"],
        )


def test_swims_go_without_a_pool_and_come_back_with_it(rt) -> None:
    _swims(rt, 3, 6, 25)
    done = equipment_plan.save(rt, [], _pool(2, 4), TODAY)
    assert (done["dropped"], done["changed"], done["by_hand"]) == (1, 0, 0)
    assert [_status(rt, n) for n in (3, 6, 25)] == ["skipped", "planned", "planned"]
    before = _texts(rt)
    done = equipment_plan.save(rt, ["pool"], [], TODAY)  # the whole plan, not 14 days
    assert done["dropped"] == 2 and _status(rt, 25) == "skipped"
    assert equipment_plan.save(rt, ["pool"], [], TODAY)["revision"] is None
    done = equipment_plan.save(rt, [], [], TODAY)
    assert done["back"] == 3
    assert {n: t for n, t in _texts(rt).items() if n != 3} == before


def test_the_undo_brings_the_swims_and_the_pool_back(rt) -> None:
    _swims(rt, 3)
    done = equipment_plan.save(rt, ["pool"], [], TODAY)
    plan_revision.revert(rt.engine, done["revision"], author="athlete", today=TODAY)
    assert equipment_plan.restore(rt.engine, rt.settings.data_dir, done["revision"])
    assert _status(rt, 3) == "planned" and not _choice(rt).get("off")


def test_open_water_and_a_swim_of_your_own_stay(rt) -> None:
    for n, sport in ((3, "OpenWaterSwim"), (4, "Swim")):
        plan_model.set_session(
            rt.engine,
            session_id=None,
            day=_day(n),
            name="My own swim",
            sport=sport,
            description="- 20m Z2 Pace",
            slot="swim",
            reason="made up",
            author="mcp",
        )
    done = equipment_plan.save(rt, ["pool"], [], TODAY)
    assert (done["dropped"], done["by_hand"]) == (0, 1)
    assert [_status(rt, n) for n in (3, 4)] == ["planned", "planned"]


def test_a_swim_stays_out_while_a_limit_pauses_swimming(rt) -> None:
    from vibesynergy.query import limits

    _swims(rt, 3)
    equipment_plan.save(rt, ["pool"], [], TODAY)
    limits.add(
        rt.engine, "no swimming for 2 weeks", author="portal", today=TODAY, confirm_sports=True
    )
    assert equipment_plan.save(rt, [], [], TODAY)["back"] == 0
    assert _status(rt, 3) == "skipped"


def test_an_undone_return_of_a_swim_is_not_done_again(rt) -> None:
    from vibesynergy.query import limits

    _swims(rt, 3)
    equipment_plan.save(rt, ["pool"], [], TODAY)
    paused = limits.add(
        rt.engine, "no swimming for 2 weeks", author="portal", today=TODAY, confirm_sports=True
    )
    equipment_plan.save(rt, [], [], TODAY)
    limits.end(rt.engine, paused["limit"]["id"], author="portal", today=TODAY)
    done = equipment_plan.keep(rt, TODAY)
    assert done and done["back"] == 1 and _status(rt, 3) == "planned"
    plan_revision.revert(rt.engine, done["revision"], author="athlete", today=TODAY)
    again = equipment_plan.keep(rt, TODAY)
    assert again and again["revision"] is None and _status(rt, 3) == "skipped"


def test_a_swim_that_comes_back_follows_the_rest_of_the_equipment(rt) -> None:
    new = _session(3, "swim_technique")
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_day(3),
        name=new["name"],
        sport="Swim",
        description=new["description"],
        slot="swim",
        reason="made up",
        author="mcp",
        template=new["template"],
    )
    gear = [x for x in equipment_plan.groups(workout_method.load(None))["swim"] if x != "pool"]
    equipment_plan.save(rt, ["pool"], [], TODAY)
    before = plan_model.session_text(
        next(
            r
            for r in equipment_plan._rows(
                rt.engine, "made-up", _day(3), _day(3), status="skipped"
            ).values()
        )
    )
    done = equipment_plan.save(rt, gear, [], TODAY)
    assert (done["back"], done["changed"]) == (1, 0) and _status(rt, 3) == "planned"
    assert _texts(rt)[3] != before


def _week(rt, n: int) -> tuple[dict, dict | None]:
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_target, plan_week

    with rt.engine.connect() as conn:
        monday = _day(n) - timedelta(days=_day(n).weekday())
        row = conn.execute(select(plan_week).where(plan_week.c.monday == monday)).one()
        target = (
            conn.execute(
                select(plan_target).where(
                    plan_target.c.week == row.n, plan_target.c.sport == "swim"
                )
            )
            .mappings()
            .first()
        )
    return row.hours, dict(target) if target else None


def _swim_week(rt, reason: str = "made up", **target: float) -> None:
    _swims(rt, 9)
    plan_revision.apply(
        rt.engine,
        reason=reason,
        author="mcp",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=_day(13),
        weeks=[{"monday": _day(9), "hours": {"run": 3.0, "swim": 2.0}}],
        targets=[{"monday": _day(9), "sport": "swim", "time_s": 7200, **target}],
    )


def test_the_hours_and_target_of_the_week_follow_the_swims(rt) -> None:
    _swim_week(rt)
    equipment_plan.save(rt, ["pool"], [], TODAY)
    hours, target = _week(rt, 9)
    assert hours["run"] == 3.0 and hours.get("swim", 0) < 2.0
    assert target is None or target["time_s"] < 7200
    equipment_plan.save(rt, [], [], TODAY)
    hours, target = _week(rt, 9)
    assert hours == {"run": 3.0, "swim": 2.0} and target and target["time_s"] == 7200


def test_a_target_with_a_distance_stays(rt) -> None:
    _swim_week(rt, distance_m=5000)
    equipment_plan.save(rt, ["pool"], [], TODAY)
    target = _week(rt, 9)[1]
    assert target and (target["time_s"], target["distance_m"]) == (7200, 5000)


def test_an_agreed_week_keeps_its_hours(rt) -> None:
    _swim_week(rt, reason="made up (approved by the athlete)")
    for off in (["pool"], []):
        assert equipment_plan.save(rt, off, [], TODAY)["revision"]
        hours, target = _week(rt, 9)
        assert hours == {"run": 3.0, "swim": 2.0} and target and target["time_s"] == 7200


def test_a_swim_that_comes_back_has_the_limits_of_now(rt) -> None:
    from vibesynergy.query import limits

    _swims(rt, 3, 25)
    equipment_plan.save(rt, ["pool"], [], TODAY)
    limits.add(rt.engine, "careful with my left shoulder", author="portal", today=TODAY)
    assert equipment_plan.save(rt, [], [], TODAY)["back"] == 2
    fresh = plan_model.session_text
    rows = equipment_plan._rows(rt.engine, "made-up", _day(1), _day(41))
    swims = [fresh(r) for r in rows.values() if r["slot"] == "swim"]
    assert len(swims) == 2 and all(limits.touched(x) for x in swims)


def test_a_week_of_only_swims_gets_its_hours_back(rt) -> None:
    _swims(rt, 9)
    plan_revision.apply(
        rt.engine,
        reason="made up",
        author="mcp",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=_day(13),
        weeks=[{"monday": _day(9), "hours": {"swim": 0.5}}],
        targets=[{"monday": _day(9), "sport": "swim", "time_s": 1500}],
    )
    equipment_plan.save(rt, ["pool"], [], TODAY)
    assert _week(rt, 9) == (None, None)
    equipment_plan.save(rt, [], [], TODAY)
    hours, target = _week(rt, 9)
    assert hours == {"swim": 0.5} and target and target["time_s"] == 1500


def test_the_hours_follow_again_after_an_undo(rt) -> None:
    _swim_week(rt)
    done = equipment_plan.save(rt, ["pool"], [], TODAY)
    low = _week(rt, 9)[0]
    plan_revision.revert(rt.engine, done["revision"], author="portal", today=TODAY)
    equipment_plan.restore(rt.engine, rt.settings.data_dir, done["revision"])
    assert _week(rt, 9)[0]["swim"] == 2.0
    assert equipment_plan.save(rt, ["pool"], [], TODAY)["dropped"] == 1
    assert _week(rt, 9)[0] == low


def test_a_ready_made_plan_ends_the_swims_left_out(rt) -> None:
    from vibesynergy.query import ready_plans
    from vibesynergy.query.plan_revision import left_out_ids

    _swims(rt, 25)
    equipment_plan.save(rt, ["pool"], [], TODAY)
    assert len(left_out_ids(rt.engine, "made-up", _day(1))) == 1
    choice = ready_plans.Choice(days=(1, 3, 5, 6), long_day=5)
    ready_plans.apply(rt.engine, None, TODAY, "run-half", choice, author="portal", reason="made up")
    assert left_out_ids(rt.engine, "made-up", _day(1)) == []
    assert equipment_plan.save(rt, [], [], TODAY)["back"] == 0


def test_hours_set_while_the_swims_are_out_stay(rt) -> None:
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_week

    _swim_week(rt)
    equipment_plan.save(rt, ["pool"], [], TODAY)
    monday = _day(9) - timedelta(days=_day(9).weekday())
    with rt.engine.connect() as conn:
        n = conn.execute(select(plan_week.c.n).where(plan_week.c.monday == monday)).scalar_one()
    plan_model.set_week(
        rt.engine, week=n, hours={"run": 3.0, "swim": 2.0}, reason="made up", author="mcp"
    )
    assert equipment_plan.save(rt, [], [], TODAY)["back"] == 1
    assert _week(rt, 9)[0] == {"run": 3.0, "swim": 2.0}


def test_the_workout_of_a_calendar_item_stays(rt, monkeypatch) -> None:
    from vibesynergy.query import calendar_items

    _swims(rt, 3)
    [ident] = [
        k
        for k, r in equipment_plan._rows(rt.engine, "made-up", _day(3), _day(3)).items()
        if r["slot"] == "swim"
    ]
    monkeypatch.setattr(calendar_items, "linked_sessions", lambda rows: {ident})
    done = equipment_plan.save(rt, ["pool"], [], TODAY)
    assert (done["dropped"], done["by_hand"]) == (0, 1) and _status(rt, 3) == "planned"


def test_a_swim_comes_back_next_to_one_that_stayed(rt) -> None:
    _swims(rt, 3)
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_day(3),
        name="My own swim",
        sport="OpenWaterSwim",
        description="- 20m Z2 Pace",
        slot="open_water",
        reason="made up",
        author="mcp",
    )
    assert equipment_plan.save(rt, ["pool"], [], TODAY)["dropped"] == 1
    assert equipment_plan.save(rt, [], [], TODAY)["back"] == 1 and _status(rt, 3) == "planned"


def test_hours_tuned_by_the_coach_while_the_swims_are_out_stay(rt) -> None:
    _swim_week(rt)
    equipment_plan.save(rt, ["pool"], [], TODAY)
    shared = {"author": "mcp", "today": TODAY, "horizon_end": _day(13)}
    done = plan_revision.apply(
        rt.engine,
        reason="made up",
        cause={"kind": "settings"},
        weeks=[{"monday": _day(9), "note": "made up"}],
        **shared,
    )
    plan_revision.amend(
        rt.engine,
        done["revision"],
        reason="made up",
        weeks=[{"monday": _day(9), "hours": {"run": 3.0, "swim": 2.0}}],
        **shared,
    )
    assert equipment_plan.save(rt, [], [], TODAY)["back"] == 1
    assert _week(rt, 9)[0] == {"run": 3.0, "swim": 2.0}


def test_undoing_the_older_of_two_pool_changes_gives_its_hours_back(rt) -> None:
    _swim_week(rt)
    _swims(rt, 10)
    first = equipment_plan.save(rt, [], _pool(9, 9), TODAY)
    once = _week(rt, 9)
    equipment_plan.save(rt, [], _pool(9, 10), TODAY)
    assert _week(rt, 9) != once
    plan_revision.revert(rt.engine, first["revision"], author="portal", today=TODAY)
    hours, target = _week(rt, 9)
    assert _status(rt, 9) == "planned" and hours == once[0]
    assert target and once[1] and target["time_s"] == once[1]["time_s"]


def test_undoing_an_older_pool_change_when_the_week_has_no_swims_left(rt) -> None:
    _swims(rt, 9, 10)
    each = 2700
    plan_revision.apply(
        rt.engine,
        reason="made up",
        author="mcp",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=_day(13),
        weeks=[{"monday": _day(9), "hours": {"run": 3.0, "swim": 1.5}}],
        targets=[{"monday": _day(9), "sport": "swim", "time_s": 2 * each}],
    )
    monday = _week(rt, 9)
    first = equipment_plan.save(rt, [], _pool(9, 9), TODAY)
    equipment_plan.save(rt, [], _pool(9, 10), TODAY)
    low = _week(rt, 9)
    plan_revision.revert(rt.engine, first["revision"], author="portal", today=TODAY)
    hours, target = _week(rt, 9)
    assert hours["swim"] > low[0].get("swim", 0) and target
    # And the other way: the return of one swim undone after the other came back too.
    equipment_plan.save(rt, [], [], TODAY)
    assert _week(rt, 9)[0] == monday[0]
    equipment_plan.save(rt, ["pool"], [], TODAY)
    once = equipment_plan.save(rt, [], _pool(10, 10), TODAY)
    part = _week(rt, 9)[0]
    equipment_plan.save(rt, [], [], TODAY)
    plan_revision.revert(rt.engine, once["revision"], author="portal", today=TODAY)
    assert _status(rt, 9) == "skipped" and _week(rt, 9)[0]["swim"] < monday[0]["swim"]
    assert part["swim"] < monday[0]["swim"]


def _stored(rt, n: int) -> str:
    return _texts(rt)[n]


def _metres(text: str) -> list[int]:
    return [int(m) for m in re.findall(r"(\d+)mtr", text)]


def test_swims_come_out_on_whole_lengths_of_the_pool(rt) -> None:
    _swims(rt, 3, 20)
    first, later = _stored(rt, 3), _stored(rt, 20)
    done = equipment_plan.save(rt, [], [], TODAY, pool_m=30)
    assert (done["changed"], done["pool_m"]) == (1, 30)
    assert _choice(rt)["pool_m"] == 30
    now = _stored(rt, 3)
    assert now != first and _stored(rt, 20) == later  # the coming 14 days
    assert _metres(now)
    for metres in _metres(now):
        assert metres % 30 == 0
    # Another save of the form leaves the length alone; the undo brings the old one back.
    assert equipment_plan.save(rt, [], [], TODAY)["pool_m"] == 30
    plan_revision.revert(rt.engine, done["revision"], today=TODAY, author="athlete")
    assert equipment_plan.restore(rt.engine, rt.settings.data_dir, done["revision"])
    assert _stored(rt, 3) == first and not _choice(rt).get("pool_m")


def test_the_same_distances_change_nothing_but_the_watch_hears_of_the_pool(rt, monkeypatch) -> None:
    from vibesynergy.query import garmin_strength

    _swims(rt, 3)
    asked: list[str] = []
    monkeypatch.setattr(rt.jobs, "enqueue", lambda job, *a, **k: asked.append(job))
    text = _stored(rt, 3)
    assert equipment_plan.save(rt, [], [], TODAY, pool_m=25)["changed"] == 0
    assert asked == [] and _stored(rt, 3) == text  # 25 m is what the watch had
    equipment_plan.save(rt, [], [], TODAY, pool_m=50)
    assert garmin_strength.JOB in asked
    assert garmin_strength.pool_of(rt.settings.data_dir) == 50


def test_the_name_of_a_swim_follows_the_pool_too(rt) -> None:
    equipment_plan.save(rt, [], [], TODAY, pool_m=33)
    new = _session(3, "swim_css", {"pool_m": 33})
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_day(3),
        name=new["name"],
        sport="Swim",
        description=new["description"],
        slot="swim",
        reason="made up",
        author="mcp",
        template=new["template"],
    )
    assert equipment_plan.save(rt, [], [], TODAY, pool_m=50)["changed"] == 1
    assert _rows(rt)[3]["name"] == _session(3, "swim_css")["name"] != new["name"]


def _change(rt, **parts) -> dict:
    return plan_revision.apply(
        rt.engine,
        reason="made up",
        author="mcp",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=_day(13),
        **parts,
    )


def test_an_undo_does_not_bring_back_a_target_removed_for_another_reason(rt) -> None:
    _swims(rt, 9, 10)
    _change(
        rt,
        weeks=[{"monday": _day(9), "hours": {"run": 3.0, "swim": 1.5}}],
        targets=[{"monday": _day(9), "sport": "swim", "time_s": 5400}],
    )
    first = equipment_plan.save(rt, [], _pool(9, 9), TODAY)
    _change(rt, targets=[{"monday": _day(9), "sport": "swim", "remove": True}])
    assert _week(rt, 9)[1] is None
    equipment_plan.save(rt, [], _pool(9, 10), TODAY)
    plan_revision.revert(rt.engine, first["revision"], author="portal", today=TODAY)
    assert _status(rt, 9) == "planned" and _week(rt, 9)[1] is None


def test_the_undo_of_only_a_mark_moves_no_hours(rt) -> None:
    _swim_week(rt)
    _swims(rt, 9, 10)
    equipment_plan.save(rt, [], _pool(9, 9), TODAY)
    rows = equipment_plan._rows(rt.engine, "made-up", _day(9), _day(9), status=None)
    ident = next(i for i, r in rows.items() if r["sport"] == "Swim")
    taken = _change(rt, sessions=[{"id": ident, "date": _day(9), "remove": True}])
    before = _week(rt, 9)
    plan_revision.revert(rt.engine, taken["revision"], author="portal", today=TODAY)
    assert _status(rt, 9) == "skipped" and _week(rt, 9) == before


def test_a_change_told_in_the_chat_is_checked_and_shown_before_it_is_stored(rt) -> None:
    _swims(rt, 3, 10)
    first, last = _day(7).isoformat(), _day(13).isoformat()
    ask = {"items": ["pool"], "from": first, "to": last}
    change = equipment_plan.asked(rt.engine, ask, TODAY)
    assert change == ask
    swims = equipment_plan.swims_with(rt.engine, rt.settings.data_dir, change, TODAY)
    assert swims == {"left_out": [_day(10).isoformat()], "back": []}
    assert _choice(rt) == {} and _status(rt, 10) == "planned"  # nothing is written
    assert not equipment_plan.holds(rt.settings.data_dir, change)
    new = equipment_plan.with_change(_choice(rt), change)
    equipment_plan.save(rt, new["off"], new["away"], TODAY)
    assert equipment_plan.holds(rt.settings.data_dir, change)
    again = equipment_plan.asked(rt.engine, {"items": ["pool"], "available": True}, TODAY)
    swims = equipment_plan.swims_with(rt.engine, rt.settings.data_dir, again, TODAY)
    assert swims == {"left_out": [], "back": [_day(10).isoformat()]}
    assert equipment_plan.with_change({"off": ["fins"]}, {"items": ["pool"]})["off"] == [
        "fins",
        "pool",
    ]


def test_available_again_ends_the_absence_of_now_and_not_a_later_one(rt) -> None:
    now, holiday = _pool(-1, 5)[0], _pool(30, 37)[0]
    equipment_plan.save(rt, [], [now, holiday], TODAY)
    again = {"items": ["pool"], "available": True}
    again["ends"] = equipment_plan.ends(rt.settings.data_dir, again, TODAY)
    assert again["ends"] == [now]
    new = equipment_plan.with_change(_choice(rt), again)
    assert new["away"] == [holiday]
    equipment_plan.save(rt, new["off"], new["away"], TODAY)
    assert equipment_plan.holds(rt.settings.data_dir, again)
    # There today: then it is about the one to come.
    assert equipment_plan.ends(rt.settings.data_dir, again, TODAY) == [holiday]
    # Off for good: that ends, the holiday stays.
    equipment_plan.save(rt, ["pool"], [holiday], TODAY)
    assert equipment_plan.ends(rt.settings.data_dir, again, TODAY) == []


@pytest.mark.parametrize(
    "ask",
    [
        {},
        {"items": ["rocket"]},
        {"items": "pool"},
        {"items": ["pool"], "from": "2027-01-11"},
        {"items": ["pool"], "from": "2027-01-11", "to": "2027-01-05"},
        {"items": ["pool"], "from": "2026-12-01", "to": "2026-12-05"},
        {"items": ["pool"], "available": True, "from": "2027-01-11", "to": "2027-01-12"},
        {"pool_m": 5},
    ],
)
def test_a_change_that_does_not_fit_is_refused(rt, ask) -> None:
    with pytest.raises(ValueError):
        equipment_plan.asked(rt.engine, ask, TODAY)


def test_a_told_period_takes_the_place_of_an_overlapping_one() -> None:
    long = {"item": "pool", "from": "2027-01-04", "to": "2027-01-17"}
    other = {"item": "band", "from": "2027-01-04", "to": "2027-01-17"}
    choice = {"off": ["fins"], "away": [long, other]}
    shorter = {"items": ["pool", "fins"], "from": "2027-01-04", "to": "2027-01-10"}
    assert equipment_plan.replaced(choice, shorter) == {"away": [long], "off": ["fins"]}
    assert equipment_plan.with_change(choice, shorter) == {
        "off": [],
        "away": [other]
        + [{"item": x, "from": "2027-01-04", "to": "2027-01-10"} for x in ("pool", "fins")],
    }
    later = {"items": ["pool"], "from": "2027-02-01", "to": "2027-02-07"}
    assert equipment_plan.replaced(choice, later)["away"] == []
