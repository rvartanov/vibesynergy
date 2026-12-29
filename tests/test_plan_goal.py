"""A plan that does not hold what its goal asks is not stored (``query/plan_goal``).

All names, dates and data are synthetic."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from test_plan_preview import _season, _today

from vibesynergy.query import (
    plan_builder,
    plan_changes,
    plan_goal,
    plan_guard,
    plan_model,
    plan_replan,
    plan_revision,
)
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


def test_a_pool_that_is_closed_for_a_while_excuses_only_the_swims_it_takes():
    weeks = [_long("swim", 30, "2027-03-01"), _long("swim", 30, "2027-03-08")]
    weeks[1]["left_out"] = [{"sport": "swim", "minutes": 30}]
    assert plan_goal.gaps(weeks, {"swim": 60})[0]["reached"] == 30
    weeks[1]["left_out"] = [{"sport": "swim", "minutes": 60}]
    assert plan_goal.gaps(weeks, {"swim": 60}) == []


def _commit(rt, edit):
    return plan_changes.commit(
        rt, [edit], author="portal", builder_author="athlete", today=_today(rt), reason="test"
    )


def test_a_broken_plan_is_refused_before_the_settings_are_saved(runtime, monkeypatch):
    rt = runtime
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt)
    before, chosen = _revisions(rt), plan_builder.chosen_settings(rt.settings.data_dir)
    fault = {"kind": "group", "date": "2027-03-01", "sessions": [], "text": "half a workout"}
    monkeypatch.setattr(plan_guard, "check", lambda *args: [fault])
    with pytest.raises(plan_changes.ChangeError, match="half a workout") as refused:
        _commit(rt, HOURS)
    assert refused.value.code == "plan_broken"
    assert _revisions(rt) == before
    assert plan_builder.chosen_settings(rt.settings.data_dir) == chosen


def test_settings_the_plan_does_not_take_after_all_go_back(runtime, monkeypatch):
    rt = runtime
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt)
    before, chosen = _revisions(rt), plan_builder.chosen_settings(rt.settings.data_dir)
    real = plan_revision.apply

    def moves(*args, **kwargs):  # every time somebody else is just ahead
        if kwargs.get("dry_run"):
            return real(*args, **kwargs)
        raise plan_model.PlanMoved("the plan changed in the meantime: nothing was changed")

    monkeypatch.setattr(plan_revision, "apply", moves)
    with pytest.raises(plan_changes.ChangeError) as refused:
        _commit(rt, HOURS)
    assert refused.value.code == "plan_moved"
    assert _revisions(rt) == before
    assert plan_builder.chosen_settings(rt.settings.data_dir) == chosen


def _both(rt):
    race = {"subject": "race", "action": "add", "values": _race_values(rt)}
    return [race, {"subject": "settings", "settings": {"hours_min": 2, "hours_max": 3}}]


def _race_values(rt):
    from datetime import timedelta

    day = _today(rt) + timedelta(weeks=8)
    return {"name": "Hometown 10K", "date": day.isoformat(), "kind": "race", "sport": "run",
            "priority": "C"}  # fmt: skip


def _commit_all(rt, edits):
    return plan_changes.commit(
        rt, edits, author="portal", builder_author="athlete", today=_today(rt), reason="test"
    )


def test_a_race_in_the_same_change_does_not_hide_another_goal():
    before = {"distance": "marathon", "hours_max": 8}
    cause = plan_changes._preview_cause({**before, "distance": "half"}, before, [{"id": "x"}])
    assert plan_goal.goal_changed(cause)
    assert plan_builder.local_slots(cause) is None
    local = {**before, "mobility": {"on": True}}
    assert plan_builder.local_slots(plan_changes._preview_cause(local, before, [])) is not None
    assert plan_builder.local_slots(plan_changes._preview_cause(local, before, [{}])) is None


def _moves(monkeypatch, meanwhile=None):
    """Every time somebody else is just ahead of the build."""
    real = plan_revision.apply

    def moved(*args, **kwargs):
        if kwargs.get("dry_run"):
            return real(*args, **kwargs)
        if meanwhile:
            meanwhile()
        raise plan_model.PlanMoved("the plan changed in the meantime: nothing was changed")

    monkeypatch.setattr(plan_revision, "apply", moved)


def test_with_a_race_only_the_race_stays_when_the_plan_refuses(runtime, monkeypatch):
    rt = runtime
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt)
    chosen = plan_builder.chosen_settings(rt.settings.data_dir)
    _moves(monkeypatch)
    out = _commit_all(rt, _both(rt))
    assert out["refused"] == "plan_moved" and out["error"]
    assert [item["subject"] for item in out["saved"]] == ["race"]
    assert plan_builder.chosen_settings(rt.settings.data_dir) == chosen


def test_a_newer_choice_is_not_put_back(runtime, monkeypatch):
    from vibesynergy.portal import prefs

    rt = runtime
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt)
    folder = rt.settings.data_dir
    chosen = plan_builder.chosen_settings(folder)

    def another_tab():
        now = plan_builder.chosen_settings(folder)
        prefs.save(folder, {"plan_builder": {**now, "hours_max": 9}})

    _moves(monkeypatch, another_tab)
    with pytest.raises(plan_changes.ChangeError):
        _commit(rt, HOURS)
    now = plan_builder.chosen_settings(folder)
    assert now["hours_max"] == 9 and now["hours_min"] == chosen["hours_min"]


def test_a_session_moved_before_the_window_stays_there(runtime, monkeypatch):
    from datetime import timedelta

    from vibesynergy.store.schema import plan_session

    rt = runtime
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt)
    today = _today(rt)
    first = today - timedelta(days=today.weekday()) + timedelta(weeks=3)
    s = plan_session.c
    with rt.engine.connect() as conn:
        row = conn.execute(
            select(s.id, s.date)
            .where(s.status == "planned", s.sport == "Run", s.date >= first)
            .order_by(s.date)
        ).first()
    earlier = first - timedelta(days=2)
    plan_model.move_session(
        rt.engine, session_id=row.id, day=earlier, reason="test", author="athlete"
    )
    plan_builder.apply(
        rt.engine,
        rt.settings.data_dir,
        today,
        reason="again",
        author="builder",
        from_day=first,
        horizon_end=today + timedelta(days=8),
    )
    with rt.engine.connect() as conn:
        assert conn.execute(select(s.date).where(s.id == row.id)).scalar_one() == earlier


def test_only_a_swim_the_plan_itself_leaves_out_counts_as_reached(runtime):
    from datetime import date, timedelta

    from vibesynergy.query import plan_revision as revision

    engine, today = runtime.engine, date(2027, 1, 4)
    pid = plan_model.create_plan(
        engine, name="Season", start=today, end=today + timedelta(weeks=8), reason="test",
        author="athlete",
    )["plan_id"]  # fmt: skip
    day = today + timedelta(days=9)
    ident = plan_model.set_session(
        engine, session_id=None, day=day, name="Swim 60'", sport="Swim",
        description="Main set\n- 60m Z2 HR", reason="test", author="athlete",
    )["session_id"]  # fmt: skip
    gone = {"id": ident, "remove": True}
    season = {
        "goal": {"asks": {"swim": 60}},
        "race_date": (today + timedelta(weeks=8)).isoformat(),
        # The builder's own draft leaves a long swim out; the change at hand has none.
        "weeks": [{"kind": "load", "left_out": [{"sport": "swim", "minutes": 60}]}],
    }

    def refuse(item):
        changes = revision.apply(
            engine, reason="test", author="builder", today=today, sessions=[item], dry_run=True,
            cause={"kind": "build"},
            horizon_end=today + timedelta(days=14),
        )["changes"]  # fmt: skip
        plan_goal.refuse(engine, pid, season, changes, today=today, since=today, whole=False)

    with pytest.raises(plan_goal.NotWhole):
        refuse(gone)
    refuse({**gone, "left_out": {"item": "pool", "hours_s": 3600, "target_s": 3600}})


def test_a_refusal_puts_back_all_it_wrote_and_nothing_newer(tmp_path):
    from vibesynergy.portal import prefs

    goal = {"race": "race-a"}
    prefs.save(
        tmp_path, {"plan_builder": {"goal": goal, "custom": {"run_km": 23.0}, "hours_max": 6}}
    )
    change = {"goal": {"race": "race-b"}, "hours_max": 8}
    _, before, wrote = plan_changes.store_settings(tmp_path, change)
    assert "custom" not in wrote  # went along with the race it belonged to
    now = plan_builder.chosen_settings(tmp_path)
    prefs.save(tmp_path, {"plan_builder": {**now, "hours_max": 9}})
    plan_changes.put_back(tmp_path, before, wrote)
    assert plan_builder.chosen_settings(tmp_path) == {
        "goal": goal, "custom": {"run_km": 23.0}, "hours_max": 9,
    }  # fmt: skip


def test_a_race_that_is_refused_leaves_the_settings(runtime, monkeypatch):
    from vibesynergy.query import race_events

    rt = runtime
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt)
    chosen = plan_builder.chosen_settings(rt.settings.data_dir)

    def taken(*args, **kwargs):
        raise race_events.RaceError("there is one like it")

    monkeypatch.setattr(race_events, "add", taken)
    with pytest.raises(plan_changes.ChangeError):
        _commit_all(rt, list(reversed(_both(rt))))
    assert plan_builder.chosen_settings(rt.settings.data_dir) == chosen


def test_an_agreement_waits_for_the_season_it_goes_with(runtime, monkeypatch):
    from vibesynergy.query import standing_agreements

    rt = runtime
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt)
    fitted = []
    monkeypatch.setattr(
        standing_agreements,
        "fit",
        lambda *a, **k: fitted.append(k["revision"]) or {"revision": k["revision"], "changed": 0},
    )
    keys = ["agreements", "hours_max"]
    given = {"settings": keys, "author": "athlete", "today": _today(rt)}
    with monkeypatch.context() as refusing:
        _moves(refusing)
        assert plan_changes.follow(rt, **given)["refused"] and not fitted
    done = plan_changes.follow(rt, **given)
    assert fitted == [done["revision"]]


def test_a_rebuild_from_midweek_leaves_what_came_before_it(runtime, monkeypatch):
    from datetime import timedelta

    from vibesynergy.store.schema import plan_session

    rt = runtime
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt)
    today = _today(rt)
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=3)
    s = plan_session.c
    with rt.engine.connect() as conn:
        row = conn.execute(
            select(s.id, s.date, s.name, s.sport, s.workout, s.slot)
            .where(
                s.status == "planned",
                s.sport == "Run",
                s.date >= monday + timedelta(days=3),
                s.date <= monday + timedelta(days=6),
            )
            .order_by(s.date.desc())
        ).first()
        busy = set(conn.scalars(select(s.date).where(s.date >= monday, s.sport == "Run")))
    early = next(d for n in range(3) if (d := monday + timedelta(days=n)) not in busy)
    # The app itself moved it: nothing makes it the athlete's own.
    item = {
        "id": row.id, "date": early, "name": row.name, "sport": row.sport, "slot": row.slot,
        "description": plan_model.session_text({"workout": row.workout}),
        "template": row.workout["template"], "layer": row.workout.get("layer"),
    }  # fmt: skip
    given = {"reason": "x", "author": "builder", "horizon_end": today + timedelta(days=8)}
    plan_revision.apply(rt.engine, cause={"kind": "build"}, today=today, sessions=[item], **given)
    plan_builder.apply(
        rt.engine, rt.settings.data_dir, today, from_day=monday + timedelta(days=3), **given
    )
    with rt.engine.connect() as conn:
        assert conn.execute(select(s.date).where(s.id == row.id)).scalar_one() == early


def test_a_long_session_after_the_race_does_not_count():
    from datetime import date

    row = {"sport": "Swim", "duration_s": 3900, "workout": {}, "slot": "swim", "id": "a"}
    race = "2027-03-07"
    for when, short in ((date(2027, 3, 3), False), (date(2027, 4, 4), True)):
        found = plan_goal._reached([], [{**row, "date": when}], {"swim": 60}, None, race)
        assert bool(found) is short


def _rolled_back(folder, stored, change, newer):
    from vibesynergy.portal import prefs

    prefs.save(folder, {"plan_builder": stored})
    _, before, wrote = plan_changes.store_settings(folder, change)
    now = plan_builder.chosen_settings(folder)
    prefs.save(folder, {"plan_builder": plan_builder.merge_settings(now, newer)})
    plan_changes.put_back(folder, before, wrote)
    return plan_builder.chosen_settings(folder)


def test_the_kilometres_of_a_race_never_go_to_a_newer_one(tmp_path):
    stored = {"goal": {"race": "race-a"}, "custom": {"run_km": 23.0}, "hours_max": 6}
    change = {"goal": {"race": "race-b"}, "hours_max": 8}
    found = _rolled_back(tmp_path, stored, change, {"goal": {"race": "race-c"}})
    assert found == {"goal": {"race": "race-c"}, "hours_max": 6}


def test_hours_never_go_back_the_wrong_way_round(tmp_path):
    stored = {"hours_min": 3, "hours_max": 5, "strength": False}
    change = {"hours_max": 10, "strength": True}
    found = _rolled_back(tmp_path, stored, change, {"hours_min": 8})
    assert found == {"hours_min": 8, "hours_max": 10, "strength": False}
    found = _rolled_back(tmp_path, stored, change, {"hours_min": 4})
    assert found == {"hours_min": 4, "hours_max": 5, "strength": False}


@pytest.mark.parametrize("weeks, new", [(1, True), (0, False)])
def test_a_day_whose_session_moved_to_another_week_gets_its_own(runtime, monkeypatch, weeks, new):
    """Moved to today: from another week its day is built again, within the week it still counts."""
    from datetime import timedelta

    from vibesynergy.store.schema import plan_session

    rt = runtime
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt)
    start = _today(rt)
    today = start - timedelta(days=start.weekday()) + timedelta(weeks=3)  # a Monday
    monday = today + timedelta(weeks=weeks)
    s = plan_session.c
    of_week = [s.sport == "Run", s.date > monday, s.date < monday + timedelta(days=7)]
    with rt.engine.connect() as conn:
        row = conn.execute(select(s.id, s.date).where(*of_week).order_by(s.date.desc())).first()
    plan_model.move_session(
        rt.engine, session_id=row.id, day=today, reason="test", author="athlete"
    )
    plan_builder.apply(
        rt.engine,
        rt.settings.data_dir,
        today,
        reason="again",
        author="builder",
        horizon_end=today + timedelta(days=8),
    )
    with rt.engine.connect() as conn:
        assert conn.execute(select(s.date).where(s.id == row.id)).scalar_one() == today
        built = conn.execute(select(s.id).where(s.date == row.date, s.sport == "Run")).all()
    assert [r.id for r in built] == ([f"{row.id}-2"] if new else [])


@pytest.mark.parametrize("evening_too", [False, True])
def test_a_double_day_keeps_its_evening_session(runtime, monkeypatch, evening_too):
    """The morning run moved within its week still counts; the evening one is another session."""
    from datetime import timedelta

    from vibesynergy.query import kb_seeds
    from vibesynergy.store.schema import plan_session

    rt = runtime
    kb_seeds.sync(rt.engine, create_only=True)
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {})
    _season(rt, method="norwegian", hours_min=8, hours_max=11)
    s = plan_session.c
    with rt.engine.connect() as conn:
        rows = conn.execute(select(s.id, s.date).where(s.sport == "Run").order_by(s.id)).all()
    days = [r.date for r in rows]
    day = min(d for d in days if days.count(d) == 2 and (d - _today(rt)).days > 9)
    morning, evening = (r.id for r in rows if r.date == day)
    monday = day - timedelta(days=day.weekday())
    moves = [(morning, monday), (evening, monday - timedelta(days=7))][: 1 + evening_too]
    for ident, to in moves:
        plan_model.move_session(
            rt.engine, session_id=ident, day=to, reason="test", author="athlete"
        )
    plan_builder.apply(
        rt.engine,
        rt.settings.data_dir,
        monday - timedelta(days=7),
        reason="again",
        author="builder",
        from_day=day,
        horizon_end=monday + timedelta(days=9),
    )
    with rt.engine.connect() as conn:
        found = select(s.id, s.status).where(s.date == day, s.sport == "Run")
        built = [(r.id, r.status) for r in conn.execute(found)]
    assert built == [(evening if not evening_too else f"{morning}-3", "planned")]
