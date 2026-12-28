"""A plan that does not hold what its goal asks is not stored (``query/plan_goal``).

All names, dates and data are synthetic."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from test_plan_preview import _season, _today

from vibesynergy.query import plan_builder, plan_changes, plan_goal, plan_replan
from vibesynergy.store.schema import plan_revision as revision_table

HOURS = {"subject": "settings", "settings": {"hours_min": 2, "hours_max": 3}}


@pytest.fixture(autouse=True)
def asks_a_long_run(monkeypatch):
    """The goal asks a run of 150 minutes: the made-up season reaches it, 3 hours do not."""
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {"run": 150.0})


def _revisions(rt) -> int:
    with rt.engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(revision_table)).scalar_one()


def _long(sport: str, minutes: int, monday: str, **extra):
    day = {"role": "long", "sport": sport, "minutes": minutes, **extra}
    return {"start": monday, "kind": "load", "sessions": [day]}


def test_gaps_name_what_falls_short():
    weeks = [_long("run", 100, "2027-03-01"), _long("run", 128, "2027-03-08")]
    assert plan_goal.gaps(weeks, {"run": 130}) == []  # rounding is no gap
    found = plan_goal.gaps(weeks, {"run": 150}, {"made": 1, "asked": 2})
    assert [(g["what"], g["reached"], g["asked"]) for g in found] == [
        ("long", 128, 150),
        ("brick", 1, 2),
    ]


def test_a_fixed_moment_is_no_long_session():
    weeks = [_long("run", 160, "2027-03-01", fixed=True), _long("run", 90, "2027-03-08")]
    assert plan_goal.gaps(weeks, {"run": 135})[0]["reached"] == 90


def test_further_only_names_what_got_worse():
    old = [{"what": "long", "sport": "run", "reached": 100, "asked": 135}]
    same = [{"what": "long", "sport": "run", "reached": 97, "asked": 135}]
    worse = [{"what": "long", "sport": "run", "reached": 80, "asked": 135}]
    assert plan_goal.further(same, old) == []
    assert plan_goal.further(worse, old) == worse
    assert plan_goal.further(worse, []) == worse


def test_another_goal_asks_a_whole_plan():
    def cause(*keys):
        return {"kind": "settings", "items": [{"kind": "settings", "settings": list(keys)}]}

    assert plan_goal.goal_changed(cause("goal", "distance"))
    assert not plan_goal.goal_changed(cause("hours_max"))
    assert not plan_goal.goal_changed(None)


def test_the_preview_says_what_falls_short_and_nothing_is_saved(runtime):
    rt = runtime
    _season(rt)
    today, data_dir = _today(rt), rt.settings.data_dir
    before, chosen = _revisions(rt), plan_builder.chosen_settings(data_dir)
    found = plan_changes.preview(rt.engine, data_dir, today, [HOURS])
    assert found["blocked"]["gaps"][0]["sport"] == "run"
    assert "current plan stays" in found["error"]
    with pytest.raises(plan_changes.ChangeError) as refused:
        plan_changes.commit(
            rt, [HOURS], author="portal", builder_author="athlete", today=today, reason="test"
        )
    assert refused.value.code == "not_whole"
    assert _revisions(rt) == before
    assert plan_builder.chosen_settings(data_dir) == chosen


def test_a_replan_that_would_be_half_is_not_stored(runtime):
    rt = runtime
    _season(rt)
    today, data_dir = _today(rt), rt.settings.data_dir
    whole = plan_replan.preview(rt.engine, data_dir, today)
    assert whole["blocked"] is None and whole["error"] is None
    before = _revisions(rt)
    with plan_builder.pending({**plan_builder.chosen_settings(data_dir), **HOURS["settings"]}):
        assert plan_replan.preview(rt.engine, data_dir, today)["blocked"]["whole"] is True
        with pytest.raises(plan_goal.NotWhole):
            plan_replan.apply(rt.engine, data_dir, today, reason="test", author="athlete")
    assert _revisions(rt) == before


def test_a_moment_that_ended_is_no_way_out(runtime, monkeypatch):
    """What helps names only the moments from the first day the change touches."""
    from datetime import date

    from vibesynergy.query import fixed_events, limits

    asked = {}

    def moments(engine, since, until, today=None):
        asked["since"] = since
        return []

    monkeypatch.setattr(fixed_events, "moments", moments)
    monkeypatch.setattr(limits, "active_rows", lambda engine: [])
    monkeypatch.setattr(plan_goal, "_rows", lambda *args: ([], []))
    season = {"goal": {"asks": {"run": 150.0}, "pair": None}, "race_date": "2027-06-20"}
    with pytest.raises(plan_goal.NotWhole):
        plan_goal.refuse(
            runtime.engine,
            "p",
            season,
            {},
            today=date(2027, 1, 4),
            since=date(2027, 2, 1),
            whole=True,
        )
    assert asked["since"] == date(2027, 2, 1)


def test_a_limit_always_applies(runtime):
    rt = runtime
    _season(rt)
    data_dir = rt.settings.data_dir
    with plan_builder.pending({**plan_builder.chosen_settings(data_dir), **HOURS["settings"]}):
        done = plan_builder.apply(
            rt.engine,
            data_dir,
            _today(rt),
            reason="a limit",
            author="athlete",
            cause={"kind": "limit", "kinds": ["limit"]},
        )
    assert done["revision"]
