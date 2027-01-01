"""A plan made again after an undo: never the sessions of two plans in one week, whatever
builds it, with the plan templates on and off. All names, dates and data are synthetic."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from test_plan_form import _commit, _look, _stored
from test_template_season import HALF, MONDAY, TODAY, _rows, _settings, _trained
from tests_helpers import add_race

from vibesynergy.coach_runner import replan
from vibesynergy.portal import prefs
from vibesynergy.query import (
    kb_seeds,
    plan_builder,
    plan_changes,
    plan_guard,
    plan_model,
    plan_replan,
    plan_revision,
    template_season,
)

FIRST, SECOND = [1, 3, 6], [0, 2, 5]
SECOND_WEEK = MONDAY + timedelta(weeks=1)


@pytest.fixture(params=["off", "on"])
def undone(runtime, monkeypatch, request):
    """A plan on three days, made again on three others, and that undone in the portal."""
    kb_seeds.sync(runtime.engine, create_only=True)
    if request.param == "on":
        monkeypatch.setenv(template_season.ENV, "1")
    else:
        monkeypatch.delenv(template_season.ENV, raising=False)
    _trained(runtime)
    builder = "template" if request.param == "on" else ""
    _settings(runtime, **{**HALF, "builder": builder, "training_days": [0, 1, 2, 3, 4, 5, 6]})
    assert _commit(runtime, TODAY, training_days=FIRST)["revision"]
    done = _commit(runtime, TODAY, training_days=SECOND)
    plan_revision.revert(runtime.engine, done["revision"], author="portal", today=TODAY)
    template_season.restore(runtime.engine, runtime.settings.data_dir, done["revision"])
    assert _days(runtime) <= set(FIRST)
    return runtime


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
def test_a_week_is_kept_whole_or_built_whole(undone, build):
    before = _per_week(undone)
    _choose(undone, training_days=SECOND)
    build(undone)
    _one_set(undone, before)
    assert _days(undone) == set(SECOND if build is _by_release else FIRST)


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


def test_a_change_that_waited_gives_the_whole_plan_too(undone, monkeypatch):
    before = _per_week(undone)
    _choose(undone, training_days=SECOND)
    who = {"author": "athlete", "today": TODAY, "release_agreed": True}
    with monkeypatch.context() as busy:
        busy.setattr(replan, "running", lambda rt: {"revision": 1})
        assert plan_changes.follow(undone, settings=["training_days"], **who)["behind"]
    assert replan.release(undone, datetime(TODAY.year, TODAY.month, TODAY.day, 12, tzinfo=UTC))
    assert _days(undone) == set(SECOND)
    _one_set(undone, before)


def test_a_week_of_two_plans_is_refused(undone, monkeypatch):
    """Whatever would bring it about: nothing is stored, and the preview says so."""
    monkeypatch.setattr(plan_builder, "two_sets", lambda *a: [SECOND_WEEK.isoformat()])
    before = _per_week(undone)
    seen = _look(undone, TODAY, training_days=SECOND)
    assert seen["broken"] and seen["broken_week"] == SECOND_WEEK.isoformat()
    with pytest.raises(plan_guard.Broken, match="two plans"):
        _by_builder(undone)
    with pytest.raises(plan_changes.ChangeError) as refused:
        _commit(undone, TODAY, training_days=SECOND)
    assert refused.value.code == "plan_broken"
    assert refused.value.values == {"week": SECOND_WEEK.isoformat()}
    assert _per_week(undone) == before


def test_two_sets_are_told_from_the_athletes_own_sessions():
    def row(n: int, **more: Any) -> dict[str, Any]:
        day = MONDAY + timedelta(days=n)
        return {"id": f"s{n}", "date": day, "status": "planned", **more}

    week = {"start": MONDAY.isoformat(), "sessions": [{"sport": "run"}] * 3}
    stored, new = [row(n) for n in FIRST], [row(n) for n in SECOND]
    there = (stored, new, [week])
    assert plan_builder.two_sets(*there, set(), MONDAY, None) == [MONDAY.isoformat()]
    assert plan_builder.two_sets(*there, {"s1", "s3", "s6"}, MONDAY, None) == []
    gone = [*new, *({"id": r["id"], "date": r["date"], "remove": True} for r in stored)]
    assert plan_builder.two_sets(stored, gone, [week], set(), MONDAY, None) == []
    assert plan_builder.two_sets(*there, set(), MONDAY + timedelta(days=1), None) == []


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
