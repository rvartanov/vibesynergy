"""The first plan comes from the builder settings themselves, and a plan that begins later can
begin earlier: no plan is needed first and no week is out of reach.

All names, dates and data are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from importlib.resources import files

import pytest
from sqlalchemy import insert, select
from test_plan_methods import _method_kb
from test_plan_preview import _next_monday, _today

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import plan_builder, plan_changes, plan_goal, plan_model, plan_revision
from vibesynergy.store.schema import plan, plan_concept, plan_session, plan_target, plan_week


def _edit(today: date, **extra) -> dict:
    race = _next_monday(today) + timedelta(weeks=11, days=6)
    settings = {
        "goal": {"new": {"name": "Hometown 10K", "date": race.isoformat()}},
        "sport": "run",
        "distance": "10k",
        "type": "road",
        "hours_min": 3,
        "hours_max": 5,
        "strength": False,
        "tests": False,
        **extra,
    }
    return {"subject": "settings", "settings": settings}


def _commit(rt, today, edit) -> dict:
    return plan_changes.commit(
        rt, [edit], author="portal", builder_author="athlete", today=today, reason="test"
    )


def _weeks(rt) -> dict[date, int]:
    with rt.engine.connect() as conn:
        return {r.monday: r.n for r in conn.execute(select(plan_week.c.monday, plan_week.c.n))}


def test_the_settings_make_the_first_plan(runtime):
    today, data_dir = _today(runtime), runtime.settings.data_dir
    edit = _edit(today)
    shown = plan_changes.preview(runtime.engine, data_dir, today, [edit])
    assert shown["new_plan"] and not shown["plan"] and shown["error"] is None
    assert shown["sessions"]["added"] > 30 and len(shown["weeks"]) == 12
    assert plan_model.current_plan_id(runtime.engine) is None  # a preview writes nothing
    glance = shown["glance"]
    race = edit["settings"]["goal"]["new"]["date"]
    assert glance["weeks"] == 12 and glance["race_date"] == race
    assert 0 < glance["first_hours"] <= glance["peak_hours"]
    assert set(glance["longest"]) == {"run"} and glance["longest"]["run"] >= 30

    done = _commit(runtime, today, edit)
    assert done["revision"] and done["new_plan"]
    with runtime.engine.connect() as conn:
        (row,) = conn.execute(select(plan)).all()
        planned = conn.execute(select(plan_session).where(plan_session.c.status == "planned")).all()
    assert row.name == "Hometown 10K" and row.start == _next_monday(today)
    assert len(planned) == shown["sessions"]["added"]
    assert min(_weeks(runtime).values()) == 1


def test_without_a_race_the_preview_says_what_to_do(runtime):
    """The page shows this sentence as it is, so it must be the one the page knows."""
    today, data_dir = _today(runtime), runtime.settings.data_dir
    shown = plan_changes.preview(runtime.engine, data_dir, today, [_edit(today, goal={})])
    assert shown["error"].startswith("Choose a race in the future first.")
    page = files("vibesynergy.portal").joinpath("static/js/plan_preview.js")
    assert f'NO_GOAL = N("{shown["error"]}")' in page.read_text(encoding="utf-8")


def test_no_first_plan_that_falls_short(runtime, monkeypatch):
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {"run": 600.0})
    today, data_dir = _today(runtime), runtime.settings.data_dir
    shown = plan_changes.preview(runtime.engine, data_dir, today, [_edit(today)])
    assert shown["new_plan"] and shown["blocked"]
    assert shown["blocked"]["hours"] is None  # no number of hours gives ten hours of running
    with pytest.raises(plan_changes.ChangeError):
        _commit(runtime, today, _edit(today))
    assert plan_model.current_plan_id(runtime.engine) is None
    assert plan_builder.chosen_settings(data_dir) == {}


def test_a_goal_out_of_reach_names_the_hours_that_do(runtime, monkeypatch):
    today, data_dir = _today(runtime), runtime.settings.data_dir
    real = plan_builder._season_once

    def once(engine, folder, day, begin_at, reach):
        """A season that holds the goal from seven hours a week on."""
        found = real(engine, folder, day, begin_at, reach)
        most = plan_builder.high_hours(plan_builder.chosen_settings(folder))
        gap = {"what": plan_goal.LONG, "sport": "run", "reached": 60, "asked": 90}
        goal = {**found["goal"], "asks": {"run": 90}, "gaps": [] if most >= 7 else [gap]}
        return {**found, "goal": goal}

    monkeypatch.setattr(plan_builder, "_season_once", once)
    with plan_builder.pending(_edit(today)["settings"]):
        found = plan_builder.enough_hours(runtime.engine, data_dir, today, None)
        assert found == {"low": 5.0, "high": 7.0}
        monkeypatch.setattr(plan_builder, "_HOURS_TRIES", 1)
        assert plan_builder.enough_hours(runtime.engine, data_dir, today, None) is None


def test_a_paused_sport_asks_no_hours():
    gaps = [
        {"what": plan_goal.LONG, "sport": "swim", "reached": 0, "asked": 60},
        {"what": plan_goal.LONG, "sport": "ride", "reached": 90, "asked": 180},
        {"what": plan_goal.BRICK, "sport": None, "reached": 0, "asked": 2},
    ]
    assert plan_goal.unpaused(gaps, []) == gaps
    assert plan_goal.unpaused(gaps, ["swim"]) == gaps[1:]
    assert plan_goal.unpaused(gaps, ["ride"]) == gaps[:1]  # no long brick without the ride


def test_two_first_plans_at_once_make_one(runtime, monkeypatch):
    """Another plan lands while this one is being built: the build starts again from it."""
    today, engine = _today(runtime), runtime.engine
    real, made = plan_revision._diff, []

    def diff(*args, **kwargs):
        found = real(*args, **kwargs)
        if not made:
            made.append(1)
            plan_model.create_plan(
                engine,
                name="Other",
                start=_next_monday(today),
                end=_next_monday(today) + timedelta(weeks=8),
                reason="other tab",
                author="athlete",
            )
        return found

    with plan_builder.pending(_edit(today)["settings"]):
        season = plan_builder._season(engine, runtime.settings.data_dir, today, None)
        monkeypatch.setattr(plan_revision, "_diff", diff)
        with pytest.raises(plan_model.PlanMoved):
            plan_revision.apply(
                engine,
                reason="first",
                author="athlete",
                cause={"kind": "build"},
                today=today,
                horizon_end=today + timedelta(days=8),
                plan_id="season-x",
                new_plan={
                    "name": "Mine",
                    "start": date.fromisoformat(season["start"]),
                    "end": date.fromisoformat(season["end_date"]),
                },
                weeks=[{"monday": _next_monday(today), "phase": "base", "kind": "load"}],
            )
    with engine.connect() as conn:
        assert conn.execute(select(plan.c.name)).scalars().all() == ["Other"]


def test_an_empty_target_before_the_plan_moves_nothing(runtime):
    """Taking out a target before the plan's first week changes nothing, so no week shifts."""
    engine, today = runtime.engine, _today(runtime)
    late = _next_monday(today) + timedelta(weeks=4)
    plan_model.create_plan(
        engine,
        name="Season",
        start=late,
        end=late + timedelta(weeks=8),
        reason="new season",
        author="athlete",
    )
    week = {"monday": late, "phase": "base", "kind": "load"}
    for hours in (3.0, 4.0):
        plan_revision.apply(
            engine,
            reason="week",
            author="athlete",
            cause={"kind": "build"},
            today=today,
            horizon_end=today + timedelta(days=8),
            weeks=[{**week, "hours": {"run": hours}}],
            targets=[{"monday": late - timedelta(weeks=4), "sport": "run"}],
        )
        with engine.connect() as conn:
            assert conn.execute(select(plan_week.c.n, plan_week.c.monday)).all() == [(1, late)]


def test_equipment_alone_makes_no_plan(runtime):
    today, data_dir = _today(runtime), runtime.settings.data_dir
    edit = {"subject": "settings", "settings": {"equipment": {"off": ["pool"]}}}
    shown = plan_changes.preview(runtime.engine, data_dir, today, [edit])
    assert not shown["new_plan"] and shown["error"] is None and shown["weeks"] == []
    _commit(runtime, today, edit)
    assert plan_model.current_plan_id(runtime.engine) is None


def test_a_plan_that_begins_later_can_begin_earlier(runtime):
    """A plan for later, then the season from next Monday: the weeks count from the new first
    week, and what was stored about the old weeks still finds them."""
    engine, today = runtime.engine, _today(runtime)
    late = _next_monday(today) + timedelta(weeks=4)
    plan_model.create_plan(
        engine,
        name="Season",
        start=late,
        end=late + timedelta(weeks=8),
        reason="new season",
        author="athlete",
    )
    first = plan_revision.apply(
        engine,
        reason="later",
        author="athlete",
        cause={"kind": "build"},
        today=today,
        horizon_end=today + timedelta(days=8),
        weeks=[{"monday": late, "phase": "base", "kind": "load", "hours": {"run": 3.0}}],
        targets=[{"monday": late, "sport": "run", "time_s": 10800}],
    )
    assert _weeks(runtime) == {late: 1}
    plan_model.set_week(engine, week=1, note="Quiet", targets=None, reason="note", author="portal")
    with engine.begin() as conn:
        conn.execute(
            insert(plan_concept).values(
                plan_id=plan_model.current_plan_id(engine),
                start=late,
                end=late + timedelta(weeks=8),
                status="open",
                base="empty",
                title="Another way",
                snapshot={"sessions": ["a"], "weeks": [1], "targets": [[1, "run"]]},
                items={},
                author="athlete",
                created_at=utc_now(),
                updated_at=utc_now(),
            )
        )
    early = late - timedelta(weeks=4)
    change = {"monday": early, "phase": "base", "kind": "load", "hours": {"run": 2.0}}
    common = {
        "reason": "earlier",
        "author": "athlete",
        "cause": {"kind": "build"},
        "today": today,
        "horizon_end": today + timedelta(days=8),
        "weeks": [change],
        "targets": [{"monday": late, "sport": "run", "time_s": 9000}],
    }
    tried = plan_revision.apply(engine, dry_run=True, **common)
    assert _weeks(runtime) == {late: 1}
    done = plan_revision.apply(engine, **common)
    assert tried["changes"] == done["changes"]
    assert _weeks(runtime) == {early: 1, late: 5}
    with engine.connect() as conn:
        assert conn.execute(select(plan.c.start)).scalar() == early
        assert conn.execute(select(plan_target.c.week, plan_target.c.time_s)).all() == [(5, 9000)]
        # An open concept still knows which weeks it saw.
        assert conn.execute(select(plan_concept.c.snapshot)).scalar() == {
            "sessions": ["a"],
            "weeks": [5],
            "targets": [[5, "run"]],
        }
    plan_id = plan_model.current_plan_id(engine)
    assert plan_builder.own_edits(engine, plan_id)[1] == {5}
    # Undo goes by the week number too: the newest first, then the one before it.
    plan_revision.revert(engine, done["revision"], reason="undo", author="athlete", today=today)
    assert _weeks(runtime) == {late: 5}
    old = plan_revision.get(engine, first["revision"])
    assert [w["week"] for w in old["changes"]["weeks"]] == [5]


def test_the_changes_laid_over_a_plan_that_begins_later(runtime):
    late = date(2027, 3, 1)
    rows = [{"n": 1, "monday": late, "kind": "load"}, {"n": 2, "monday": late + timedelta(7)}]
    changes = {
        "weeks": [
            {"week": 1, "monday": "2027-02-15", "before": None, "after": {"kind": "load"}},
        ]
    }
    weeks, _ = plan_revision.overlay(rows, [], changes)
    assert [(w["n"], w["monday"].isoformat()) for w in weeks] == [
        (1, "2027-02-15"),
        (3, "2027-03-01"),
        (4, "2027-03-08"),
    ]


def test_a_first_plan_in_numbers():
    def week(day, hours, minutes, counted=None):
        return {
            "start": day,
            "kind": "load",
            "hours": hours,
            "hours_detail": {"counted_min": counted or hours * 60},
            "sessions": [{"sport": "Run", "minutes": minutes}],
        }

    season = {
        "race_date": "2027-03-14",
        "weeks": [
            week("2027-03-01", 3.0, 60),
            week("2027-03-08", 4.0, 80, counted=270),
            week("2027-03-15", 6.0, 150),  # toward a later race
        ],
        "notes": [{"kind": "hours_cap", "over": ["2027-03-08", "2027-03-15"], "max": 4}],
    }
    assert plan_builder.glance(season) == {
        "weeks": 2,
        "race_date": "2027-03-14",
        "first_hours": 3.0,
        "peak_hours": 4.5,
        "longest": {"run": 80},
        "over_max": {"weeks": 1, "hours": 4},
    }


def test_no_race_says_so_in_the_preview(runtime):
    """The builder makes no plan without a race (#1179): the page reads that from the preview
    and points to the ready-made plans."""
    _method_kb(runtime)
    today = _today(runtime)
    edit = _edit(today, goal={"none": True}, method="stayfit")
    found = plan_changes.preview(runtime.engine, runtime.settings.data_dir, today, [edit])
    assert found["new_plan"] and found["error"] and found["no_race"]
