"""A plan made again after an undo: an undo agrees to nothing, so no week gets the sessions of
two plans; and what the athlete or the AI coach agreed on or changed stays, one session at a
time. With the plan templates on and off. All names, dates and data are synthetic."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from test_plan_form import _commit, _look, _stored
from test_template_season import HALF, MONDAY, TODAY, _rows, _settings, _trained
from tests_helpers import add_race

from vibesynergy.coach_runner import replan
from vibesynergy.portal import prefs
from vibesynergy.query import (
    kb_seeds,
    limits,
    plan_builder,
    plan_changes,
    plan_concepts,
    plan_model,
    plan_replan,
    plan_revision,
    template_season,
    workout_library,
    workout_method,
    workout_rerender,
)
from vibesynergy.store.schema import plan_week

FIRST, SECOND = [1, 3, 6], [0, 2, 5]
SECOND_WEEK = MONDAY + timedelta(weeks=1)


@pytest.fixture(params=["off", "on"])
def planned(runtime, monkeypatch, request):
    """A plan on three days."""
    kb_seeds.sync(runtime.engine, create_only=True)
    if request.param == "on":
        monkeypatch.setenv(template_season.ENV, "1")
    else:
        monkeypatch.delenv(template_season.ENV, raising=False)
    _trained(runtime)
    builder = "template" if request.param == "on" else ""
    _settings(runtime, **{**HALF, "builder": builder, "training_days": [0, 1, 2, 3, 4, 5, 6]})
    assert _commit(runtime, TODAY, training_days=FIRST)["revision"]
    return runtime


@pytest.fixture
def undone(planned):
    """That plan, made again on three other days, and that undone in the portal."""
    _undo(planned, _commit(planned, TODAY, training_days=SECOND)["revision"])
    assert _days(planned) <= set(FIRST)
    return planned


def _undo(rt: Any, revision: int) -> None:
    plan_revision.revert(rt.engine, revision, author="portal", today=TODAY)
    template_season.restore(rt.engine, rt.settings.data_dir, revision)


def _season(rt: Any) -> list[dict[str, Any]]:
    return [r for r in _rows(rt) if r["date"] >= MONDAY]


def _days(rt: Any) -> set[int]:
    return {r["date"].weekday() for r in _season(rt)}


def _per_week(rt: Any) -> dict[date, Counter[str]]:
    out: dict[date, Counter[str]] = {}
    for r in _season(rt):
        monday = r["date"] - timedelta(days=r["date"].weekday())
        out.setdefault(monday, Counter())[r["sport"]] += 1
    return out


def _one_set(rt: Any, before: dict[date, Counter[str]]) -> None:
    """No week has more sessions than either plan gives one, nor days of both."""
    most = {sport: max(c[sport] for c in before.values()) for sport in ("Run", "WeightTraining")}
    for monday, found in _per_week(rt).items():
        assert all(found[sport] <= n for sport, n in most.items()), (monday, found)
        days = {r["date"].weekday() for r in _season(rt) if 0 <= (r["date"] - monday).days < 7}
        assert days <= set(FIRST) or days <= set(SECOND), (monday, days)


def _choose(rt: Any, **more: Any) -> None:
    prefs.save(rt.settings.data_dir, {"plan_builder": {**_stored(rt), **more}})


def test_the_form_gives_the_plan_it_shows(undone):
    before = _per_week(undone)
    drawn: dict[str, Any] = {}
    edits = [{"subject": "settings", "settings": {"training_days": SECOND}}]
    data_dir = undone.settings.data_dir
    seen = plan_changes.preview(undone.engine, data_dir, TODAY, edits, drawn=drawn)
    assert not seen["error"] and seen["sessions"]["removed"] + seen["sessions"]["moved"]
    assert _commit(undone, TODAY, training_days=SECOND)["revision"]
    assert _days(undone) == set(SECOND)
    _one_set(undone, before)
    changed = {i["id"] for i in drawn["changes"]["sessions"] if i["after"]}
    planned = {r["id"] for r in _season(undone)}
    assert {i for i in changed if i in planned} == {
        i["id"]
        for i in drawn["changes"]["sessions"]
        if i["after"] and i["after"]["status"] == "planned"
    }


def test_the_form_keeps_what_the_athlete_changed_one_by_one(undone):
    """A session moved or skipped stays so; the rest is the plan they asked for."""
    runs = [r for r in _season(undone) if r["sport"] == "Run" and r["date"] >= SECOND_WEEK]
    moved, skipped = runs[0], next(r for r in runs if r["date"] >= SECOND_WEEK + timedelta(7))
    friday = SECOND_WEEK + timedelta(days=4)
    who = {"reason": "made up", "author": "portal"}
    plan_model.move_session(undone.engine, session_id=moved["id"], day=friday, **who)
    plan_model.skip_session(undone.engine, session_id=skipped["id"], **who)
    assert _commit(undone, TODAY, training_days=SECOND)["revision"]
    now = {r["id"]: r for r in _season(undone)}
    assert now[moved["id"]]["date"] == friday and skipped["id"] not in now
    others = {r["date"].weekday() for i, r in now.items() if i != moved["id"]}
    assert others == set(SECOND)


def _by_settings(rt: Any) -> None:
    plan_changes.follow(rt, settings=["training_days"], author="client:coach-runner", today=TODAY)


def _by_replan(rt: Any) -> None:
    plan_replan.apply(rt.engine, rt.settings.data_dir, TODAY, reason="made up", author="coach")


def _by_builder(rt: Any) -> None:
    who = {"reason": "made up", "author": "client:coach-runner"}
    plan_builder.apply(rt.engine, rt.settings.data_dir, TODAY, **who)


def _by_window(rt: Any) -> None:
    last = SECOND_WEEK + timedelta(days=6)
    who = {"reason": "made up", "author": "client:coach-runner"}
    plan_builder.apply(rt.engine, rt.settings.data_dir, TODAY, until=last, **who)


def _by_release(rt: Any) -> None:
    plan_replan.apply(
        rt.engine,
        rt.settings.data_dir,
        TODAY,
        reason="made up",
        author="coach",
        release_agreed=True,
    )


@pytest.mark.parametrize("build", [_by_settings, _by_replan, _by_builder, _by_window, _by_release])
def test_an_undo_is_no_agreement_whatever_builds_next(undone, build):
    before = _per_week(undone)
    _choose(undone, training_days=SECOND)
    build(undone)
    _one_set(undone, before)
    if build is not _by_window:
        assert _days(undone) == set(SECOND)


def test_a_limit_holds_in_a_week_an_undo_put_back(undone):
    before = _per_week(undone)
    _choose(undone, training_days=SECOND)
    plan_builder.apply(
        undone.engine,
        undone.settings.data_dir,
        TODAY,
        reason="made up",
        author="athlete",
        cause={"kind": "limit", "kinds": ["limit"]},
    )
    _one_set(undone, before)
    assert _days(undone) == set(SECOND)


def test_a_later_holiday_is_kept_free(undone):
    """An undo is no yes to training on a holiday that was entered after it."""
    before = _per_week(undone)
    away = [SECOND_WEEK + timedelta(days=n) for n in range(7)]
    add_race(undone.engine, "Away", away[0], None, kind="unavailable", end_date=away[-1])
    _by_builder(undone)
    assert not {r["date"] for r in _season(undone)} & set(away)
    _one_set(undone, before)


def test_two_undone_one_after_the_other(planned):
    """Each undo gives back the plan before it, and that is no agreement either."""
    before = _per_week(planned)
    second = _commit(planned, TODAY, training_days=SECOND)["revision"]
    third = _commit(planned, TODAY, training_days=[0, 3, 5])["revision"]
    _undo(planned, third)
    _undo(planned, second)
    assert _per_week(planned) == before and _days(planned) == set(FIRST)
    assert _commit(planned, TODAY, training_days=SECOND)["revision"]
    assert _days(planned) == set(SECOND)
    _one_set(planned, before)


def test_what_was_undone_is_made_again_and_undone_again(undone):
    before = _per_week(undone)
    for _ in range(2):
        again = _commit(undone, TODAY, training_days=SECOND)
        assert _days(undone) == set(SECOND)
        _one_set(undone, before)
        _undo(undone, again["revision"])
        assert _per_week(undone) == before
    _choose(undone, training_days=SECOND)
    _by_replan(undone)
    assert _days(undone) == set(SECOND)


def test_a_plan_that_was_doubled_before_is_cleaned(undone, monkeypatch):
    """The old fault: the undo counted as a yes, and the new plan came beside the old one."""
    with monkeypatch.context() as old:
        old.setattr(plan_builder, "standing", lambda *a: lambda version, *key: version)
        _commit(undone, TODAY, training_days=SECOND)
    assert _days(undone) == set(FIRST) | set(SECOND)
    mine = next(r for r in _season(undone) if r["sport"] == "Run" and r["date"].weekday() == 3)
    friday = mine["date"] + timedelta(days=1)
    who = {"reason": "made up", "author": "portal"}
    plan_model.move_session(undone.engine, session_id=mine["id"], day=friday, **who)
    _by_replan(undone)
    now = {r["id"]: r for r in _season(undone)}
    assert now.pop(mine["id"])["date"] == friday
    assert {r["date"].weekday() for r in now.values()} == set(SECOND)


# --- what stays, one session at a time --------------------------------------------------------


def _change(rt: Any, rows: list[dict[str, Any]], how: str) -> set[str]:
    """Each of these trainings made easier: through an approved proposal, or by the AI coach
    with its reason."""
    sessions = [
        {
            "id": r["id"],
            "date": r["date"],
            "name": f"{r['name']} (easier)",
            "sport": r["sport"],
            "description": plan_model.session_text(r),
            "slot": r["slot"],
            "template": {
                **r["workout"]["template"],
                "params": {**(r["workout"]["template"].get("params") or {}), "minutes": 20},
            },
            "layer": "season",
        }
        for r in rows
    ]
    _revise(rt, sessions, how)
    return {r["id"] for r in rows}


def _revise(rt: Any, sessions: list[dict[str, Any]], how: str) -> None:
    approved = how == "proposal"
    plan_revision.apply(
        rt.engine,
        reason="Easier (approved by the athlete, proposal 1)" if approved else "Easier",
        author="client:coach-runner",
        cause={"kind": "comment"},
        today=TODAY,
        horizon_end=TODAY + timedelta(days=8),
        sessions=sessions,
        own=not approved,
    )


def _runs(rt: Any, weeks: int) -> list[dict[str, Any]]:
    """One run of each of the first weeks."""
    found: dict[date, dict[str, Any]] = {}
    for r in _season(rt):
        if r["sport"] == "Run":
            found.setdefault(r["date"] - timedelta(days=r["date"].weekday()), r)
    return [found[monday] for monday in sorted(found)[:weeks]]


def _no_running(rt: Any) -> str:
    until = (MONDAY + timedelta(days=34)).isoformat()
    saved = limits.add(
        rt.engine, f"no running until {until}", author="portal", today=TODAY, confirm_sports=True
    )
    assert "run" in limits.paused_sports(limits.active_rows(rt.engine), MONDAY)
    followed = limits.follow(rt, saved, author="portal", today=TODAY)
    assert followed and followed["revision"] and not followed["error"]
    return saved["limit"]["id"]


def test_a_pause_takes_every_run_but_the_agreed_ones(planned):
    agreed = _change(planned, _runs(planned, 5), "proposal")
    _no_running(planned)
    last = MONDAY + timedelta(days=34)
    left = {r["id"] for r in _season(planned) if r["sport"] == "Run" and r["date"] <= last}
    assert left == agreed


@pytest.mark.parametrize("how", ["coach", "proposal"])
def test_the_runs_come_back_beside_the_swims_of_the_pause(planned, how):
    before = _per_week(planned)
    ident = _no_running(planned)
    plan_id = plan_model.current_plan_id(planned.engine)
    days = [MONDAY + timedelta(weeks=w, days=d) for w in range(5) for d in (2, 4)]
    method = workout_method.load(None)
    swims = []
    for day in days:
        done = workout_library.render("swim_endurance", "en", method, on=day)
        swims.append(
            {
                "id": f"{plan_id}:{day.isoformat()}:swim",
                "date": day,
                "name": done["name"],
                "sport": done["type"],
                "description": done["text"],
                "slot": "swim",
                "template": workout_rerender.stamp(done, method, "en"),
                "layer": "season",
            }
        )
    _revise(planned, swims, how)
    ended = limits.end(planned.engine, ident, author="portal", today=TODAY)
    followed = limits.follow(planned, ended, author="portal", today=TODAY)
    assert followed and followed["revision"] and not followed["error"]
    now = _per_week(planned)
    assert all(now[monday]["Run"] == found["Run"] for monday, found in before.items())
    assert {r["date"] for r in _season(planned) if r["sport"] == "Swim"} == set(days)


def test_a_holiday_clears_all_but_the_agreed_session(planned):
    (run,) = [r for r in _runs(planned, 2) if r["date"] >= SECOND_WEEK]
    agreed = _change(planned, [run], "proposal")
    away = [SECOND_WEEK + timedelta(days=n) for n in range(7)]
    add_race(planned.engine, "Away", away[0], None, kind="unavailable", end_date=away[-1])
    _by_builder(planned)
    assert {r["id"] for r in _season(planned) if r["date"] in away} == agreed


@pytest.mark.parametrize("how", ["coach", "proposal"])
def test_the_form_keeps_what_was_agreed_and_says_how_many(planned, how):
    kept = _change(planned, _runs(planned, 3), how)
    # The coach's reason holds while the day still has that training.
    chosen = {"training_days": SECOND} if how == "proposal" else {"strength": False}
    seen = _look(planned, TODAY, **chosen)
    assert not seen["error"] and seen["agreed"] == len(kept)
    assert _commit(planned, TODAY, **chosen)["revision"]
    now = {r["id"]: r for r in _season(planned)}
    assert all("(easier)" in now[i]["name"] for i in kept)
    if how == "proposal":
        assert {r["date"].weekday() for i, r in now.items() if i not in kept} == set(SECOND)
    _by_release(planned)
    assert not [r for r in _season(planned) if "(easier)" in r["name"]]


def test_one_agreed_session_leaves_its_week_free_for_other_days(planned):
    agreed = _change(planned, _runs(planned, 1), "proposal")
    _choose(planned, training_days=SECOND)
    _by_settings(planned)
    now = {r["id"]: r["date"].weekday() for r in _season(planned)}
    assert agreed <= set(now)
    assert {day for i, day in now.items() if i not in agreed} == set(SECOND)


def test_an_agreed_session_an_undo_put_back_is_still_agreed(planned):
    """It was agreed before the change that was undone."""
    agreed = _change(planned, _runs(planned, 2), "proposal")
    _choose(planned, training_days=SECOND)
    plan_replan.apply(
        planned.engine,
        planned.settings.data_dir,
        TODAY,
        reason="made up",
        author="coach",
        release_agreed=True,
    )
    assert not agreed & {r["id"] for r in _season(planned) if "(easier)" in r["name"]}
    _undo(planned, plan_revision.latest(planned.engine, 1)[0]["id"])
    _by_replan(planned)
    now = {r["id"]: r for r in _season(planned)}
    assert all("(easier)" in now[i]["name"] for i in agreed)
    assert {r["date"].weekday() for i, r in now.items() if i not in agreed} == set(SECOND)


# --- what else asks whether a session is agreed -----------------------------------------------


def _squats(rt: Any) -> set[str]:
    return {r["id"] for r in _season(rt) if "SQUAT/" in plan_model.session_text(r)}


def _limit(rt: Any, text: str, today: date = TODAY, **more: Any) -> None:
    saved = limits.add(rt.engine, text, author="portal", today=today, **more)
    followed = limits.follow(rt, saved, author="portal", today=today)
    assert followed and followed["revision"] and not followed["error"]


def test_a_new_limit_takes_hold_after_an_undo(undone):
    assert _squats(undone)
    _limit(undone, "no squats")
    assert not _squats(undone)


def test_a_new_limit_leaves_what_was_agreed_before_the_undo(planned):
    """As it does without an undo."""
    rows = [r for r in _season(planned) if "SQUAT/" in plan_model.session_text(r)]
    agreed = _change(planned, rows[:1], "proposal")
    _choose(planned, training_days=SECOND)
    _by_release(planned)
    _undo(planned, plan_revision.latest(planned.engine, 1)[0]["id"])
    _limit(planned, "no squats")
    assert _squats(planned) == agreed


def test_a_pause_given_midweek_takes_the_runs_of_that_week(undone):
    tuesday = MONDAY + timedelta(days=1)
    week = {MONDAY + timedelta(days=n) for n in range(2, 7)}
    assert [r for r in _season(undone) if r["sport"] == "Run" and r["date"] in week]
    until = (MONDAY + timedelta(days=20)).isoformat()
    _limit(undone, f"no running until {until}", tuesday, confirm_sports=True)
    assert not [r for r in _season(undone) if r["sport"] == "Run" and r["date"] in week]


def test_new_training_values_reach_what_an_undo_put_back(undone, monkeypatch):
    rows = _season(undone)[:3]
    kept = _change(undone, rows[:1], "proposal")
    changes = [
        {
            "session_id": r["id"],
            "date": r["date"].isoformat(),
            "name": "New values",
            "sport": r["sport"],
            "description": plan_model.session_text(r),
            "template": r["workout"]["template"],
        }
        for r in rows
    ]
    found = {"changes": changes, "unchanged": 0, "not_from_a_template": 0}
    monkeypatch.setattr(workout_rerender, "changes", lambda *a, **k: found)
    cause = {"kind": "threshold", "kinds": ["threshold"], "text": "New values", "items": []}
    done = replan._rerender(undone, TODAY, cause, TODAY + timedelta(days=8), None)
    assert (done["changed"], done["agreements"]) == (2, 1) and done["revision"], done
    new = {r["id"] for r in _season(undone) if "New values" in r["name"]}
    assert new == {r["id"] for r in rows} - kept


def test_a_concept_plan_may_change_what_an_undo_put_back(undone):
    plan_id = plan_model.current_plan_id(undone.engine)
    assert plan_id
    runs = _runs(undone, 2)
    kept = _change(undone, runs[:1], "proposal")
    with undone.engine.connect() as conn:
        weeks = [
            {"week": w.n, "monday": w.monday.isoformat()}
            for w in conn.execute(select(plan_week).where(plan_week.c.plan_id == plan_id))
        ]
    targets = [{**w, "sport": "run"} for w in weeks]
    touched = {"sessions": [{"id": r["id"]} for r in runs], "weeks": weeks, "targets": targets}
    found = plan_concepts.ownership(undone.engine, plan_id, touched)
    assert found == [{"kind": "sessions", "id": i, "why": "agreement"} for i in kept]


# --- the hours the preview says ---------------------------------------------------------------


def test_the_preview_counts_what_stays_and_what_is_skipped():
    """The hours of a week are those of the plan as it will be, not of the season alone."""

    def row(n: int, status: str = "planned", slot: str = "run", **stamp: Any) -> dict[str, Any]:
        sport = {"run": "Run", "strength": "WeightTraining"}.get(slot, "Yoga")
        return {
            "id": f"s{n}",
            "date": MONDAY + timedelta(days=n),
            "status": status,
            "slot": slot,
            "sport": sport,
            "duration_s": 3600,
            "workout": {"template": stamp} if stamp else {},
        }

    def new(n: int) -> dict[str, Any]:
        day = (MONDAY + timedelta(days=n)).isoformat()
        return {"date": day, "sport": "run", "minutes": 45}

    week = {"start": MONDAY.isoformat(), "sessions": [new(0), new(2)]}
    writes = [{"id": f"n{n}", "date": MONDAY + timedelta(days=n), "slot": "run"} for n in (0, 2)]
    count = plan_builder._beside
    assert count([], writes, [week], MONDAY) == {}
    assert count([row(4)], writes, [week], MONDAY) == {MONDAY.isoformat(): 60}
    assert count([row(2, "skipped")], writes[:1], [week], MONDAY) == {MONDAY.isoformat(): -45}
    # By the week's own rules: what its hours never held is not taken off or put on.
    core = {**new(4), "sport": "core", "minutes": 20}
    strength = {**new(4), "sport": "strength"}
    endurance = {"hours_detail": {"covers": "endurance"}}
    monday = MONDAY.isoformat()
    assert count([], writes, [{**week, "sessions": [*week["sessions"], core]}], MONDAY) == {}
    assert count([row(4, slot="core")], writes, [week], MONDAY) == {}
    lifted = {**week, "sessions": [*week["sessions"], strength]}
    assert count([], writes, [lifted], MONDAY) == {monday: -45}
    assert count([], writes, [{**lifted, **endurance}], MONDAY) == {}
    assert count([row(4, slot="strength")], writes, [{**week, **endurance}], MONDAY) == {}
    club = {"id": "fixed", "counts": False}
    assert count([row(4, **club)], writes, [week], MONDAY) == {}
    assert count([row(4, **{**club, "counts": True})], writes, [week], MONDAY) == {monday: 60}
