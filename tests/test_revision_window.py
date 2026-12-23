"""#807: a local revision (a B or C race) changes only its window. Sessions after the window
stay as stored, the carry-over of the build is recomputed inside the window only, and what the
build would have changed later is named, not applied. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select, update
from test_mobility import RACE, TODAY, _plan, _settings
from tests_helpers import add_race

from vibesynergy.query import plan_builder, plan_changes, plan_replan, plan_revision
from vibesynergy.store.schema import calendar_item, plan_session

RACE_DAY = TODAY + timedelta(days=7 * 8 + 5)  # a Saturday, eight weeks in


def _build(rt, until: date | None = None, reason: str = "made-up change") -> dict:
    return plan_builder.apply(
        rt.engine,
        rt.settings.data_dir,
        TODAY,
        reason=reason,
        author="athlete",
        horizon_end=RACE,
        until=until,
    )


def _stored(rt) -> dict[str, tuple]:
    with rt.engine.connect() as conn:
        return {
            r["id"]: (r["date"], r["name"], r["description"], r["status"])
            for r in conn.execute(select(plan_session)).mappings()
        }


def _window(rt, day: date, priority: str = "C") -> date:
    state = {"date": day.isoformat(), "priority": priority, "kind": "race"}
    end = plan_changes.window_end(rt.engine, settings=False, states=[state], last=RACE)
    assert end is not None
    return end


@pytest.fixture
def season(runtime):
    _plan(runtime)
    _settings(runtime)
    _build(runtime, reason="first build")
    return runtime


def test_the_window_ends_on_a_sunday_after_the_easy_days(season) -> None:
    end = _window(season, RACE_DAY)
    assert end.weekday() == 6 and end >= RACE_DAY
    assert end - RACE_DAY <= timedelta(days=14)


def test_the_window_is_none_where_the_whole_season_rebuilds(season) -> None:
    last = {"date": RACE.isoformat(), "priority": "C", "kind": "race"}
    anchor = {"date": RACE_DAY.isoformat(), "priority": "A", "kind": "race"}
    event = {"date": RACE_DAY.isoformat(), "priority": None, "kind": "event"}
    engine = season.engine
    assert plan_changes.window_end(engine, settings=True, states=[anchor], last=RACE) is None
    assert plan_changes.window_end(engine, settings=False, states=[last], last=RACE) is None
    assert plan_changes.window_end(engine, settings=False, states=[anchor], last=RACE) is None
    assert plan_changes.window_end(engine, settings=False, states=[event], last=RACE) is None
    assert plan_changes.window_end(engine, settings=False, states=[], last=RACE) is None


def test_a_c_race_leaves_every_session_after_its_window_as_stored(season) -> None:
    before = _stored(season)
    add_race(season.engine, "Parkside 10K", RACE_DAY, "C", kind="race", sport="run")
    end = _window(season, RACE_DAY)
    done = _build(season, end, "c race")
    assert done["revision"]
    after = _stored(season)
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    assert changed, "the race changes its own weeks"
    assert all(after.get(k, before.get(k))[0] <= end for k in changed)
    assert not any(w["monday"] > end for w in done["changes"]["weeks"])


def test_what_the_build_would_change_later_is_named_not_applied(season) -> None:
    """Fewer hours would change every later week; with a window the later weeks stay and the
    revision names them."""
    before = _stored(season)
    end = TODAY + timedelta(days=7 * 3 - 1)  # a Sunday: three weeks from the first Monday
    _settings(season, hours_max=7)
    done = _build(season, end, "fewer hours, locally")
    after = _stored(season)
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    assert all(after.get(k, before.get(k))[0] <= end for k in changed)
    flag = next(f for f in done["flags"] if f["kind"] == "beyond_window")
    assert flag["until"] == end.isoformat() and flag["sessions"] > 0 and flag["weeks"] > 0
    assert date.fromisoformat(flag["first"]) > end
    assert "bijvoorbeeld" in flag["text"]
    english = plan_changes._warnings(done["flags"], "en")  # pyright: ignore[reportPrivateUsage]
    assert any(w["kind"] == "beyond_window" and "stays as it is" in w["text"] for w in english)
    # Nothing is lost: the same build without a window does change the later weeks.
    whole = _build(season, None, "fewer hours, whole season")
    assert whole["counts"]["sessions"] >= flag["sessions"]


def test_a_window_with_nothing_beyond_names_nothing(season) -> None:
    add_race(season.engine, "Parkside 10K", RACE_DAY, "C", kind="race", sport="run")
    far = RACE + timedelta(days=60)  # the window covers the whole season: nothing is beyond
    done = _build(season, far, "wide")
    assert "beyond_window" not in [f["kind"] for f in done["flags"]]


def test_applying_twice_changes_nothing_the_second_time(season) -> None:
    add_race(season.engine, "Parkside 10K", RACE_DAY, "C", kind="race", sport="run")
    end = _window(season, RACE_DAY)
    _build(season, end, "first")
    state = _stored(season)
    again = _build(season, end, "again")
    assert not any((again["counts"] or {}).values())
    assert _stored(season) == state


def test_undo_restores_the_plan_exactly(season) -> None:
    before = _stored(season)
    add_race(season.engine, "Parkside 10K", RACE_DAY, "C", kind="race", sport="run")
    done = _build(season, _window(season, RACE_DAY), "c race")
    plan_revision.revert(season.engine, done["revision"], author="athlete", today=TODAY)
    assert {k: v for k, v in _stored(season).items() if v[3] == "planned"} == {
        k: v for k, v in before.items() if v[3] == "planned"
    }


def test_removing_the_race_again_brings_the_window_back_to_the_first_plan(season) -> None:
    before = {k: v for k, v in _stored(season).items() if v[3] == "planned"}
    ident = add_race(season.engine, "Parkside 10K", RACE_DAY, "C", kind="race", sport="run")
    end = _window(season, RACE_DAY)
    _build(season, end, "c race")
    with season.engine.begin() as conn:
        conn.execute(calendar_item.delete().where(calendar_item.c.id == ident))
    _build(season, end, "race gone")
    assert {k: v for k, v in _stored(season).items() if v[3] == "planned"} == before


def test_moving_the_race_changes_only_the_old_and_new_window(season) -> None:
    ident = add_race(season.engine, "Parkside 10K", RACE_DAY, "C", kind="race", sport="run")
    first_end = _window(season, RACE_DAY)
    _build(season, first_end, "c race")
    stored = _stored(season)
    moved = RACE_DAY + timedelta(days=14)
    with season.engine.begin() as conn:
        conn.execute(update(calendar_item).where(calendar_item.c.id == ident).values(date=moved))
    states = [{"date": d.isoformat(), "priority": "C", "kind": "race"} for d in (RACE_DAY, moved)]
    end = plan_changes.window_end(season.engine, settings=False, states=states, last=RACE)
    assert end is not None and end >= _window(season, moved)
    _build(season, end, "moved")
    after = _stored(season)
    changed = {k for k in set(stored) | set(after) if stored.get(k) != after.get(k)}
    assert changed and all(after.get(k, stored.get(k))[0] <= end for k in changed)


def test_the_replan_tool_takes_a_last_day(season) -> None:
    add_race(season.engine, "Parkside 10K", RACE_DAY, "C", kind="race", sport="run")
    end = _window(season, RACE_DAY)
    data = season.settings.data_dir
    shown = plan_replan.preview(
        season.engine, data, TODAY, from_day=TODAY + timedelta(days=7), to_day=end
    )
    assert shown["to_day"] == end.isoformat() and shown["error"] is None
    with pytest.raises(ValueError, match="to_date"):
        late = end + timedelta(days=1)
        plan_replan.preview(season.engine, data, TODAY, from_day=late, to_day=end)
    done = plan_replan.apply(
        season.engine,
        data,
        TODAY,
        reason="made-up",
        author="athlete",
        from_day=TODAY + timedelta(days=7),
        to_day=end,
    )
    assert done["to_day"] == end.isoformat()


def test_a_window_that_ends_midweek_leaves_the_rest_of_that_week(season) -> None:
    before = _stored(season)
    end = TODAY + timedelta(days=7 * 3 - 5)  # a Wednesday
    assert end.weekday() == 2
    _settings(season, hours_max=7)
    done = _build(season, end, "fewer hours, locally")
    after = _stored(season)
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    assert changed, "the window itself changes"
    late = [k for k in changed if after.get(k, before.get(k))[0] > end]
    assert late == []
    flag = next(f for f in done["flags"] if f["kind"] == "beyond_window")
    assert end < date.fromisoformat(flag["first"]) <= end + timedelta(days=4)


def test_a_session_moved_out_of_the_window_stays_where_it_is(season) -> None:
    end = TODAY + timedelta(days=7 * 3 - 5)
    day = end - timedelta(days=1)
    ident = next(k for k, v in _stored(season).items() if v[0] == day and v[3] == "planned")
    later = end + timedelta(days=2)
    with season.engine.begin() as conn:
        conn.execute(update(plan_session).where(plan_session.c.id == ident).values(date=later))
    _build(season, end, "after a move")
    assert _stored(season)[ident][0] == later


def test_a_session_with_its_own_id_after_the_window_does_not_stop_the_build(season) -> None:
    """A concept plan may name its sessions freely: the day of a session the full build would
    take out comes from the stored session, not from its id."""
    end = TODAY + timedelta(days=7 * 3 - 1)
    with season.engine.begin() as conn:
        row = dict(
            conn.execute(
                select(plan_session).where(
                    plan_session.c.date > end + timedelta(days=7),
                    plan_session.c.status == "planned",
                    plan_session.c.workout["template"]["id"].as_string().is_not(None),
                )
            )
            .mappings()
            .first()
        )
        conn.execute(plan_session.insert().values({**row, "id": "custom", "slot": "extra"}))
    done = _build(season, end, "local")
    assert any(f["kind"] == "beyond_window" for f in done["flags"])
    assert _stored(season)["custom"][3] == "planned"


def test_a_midweek_end_does_not_lose_what_the_build_moves_past_it(season) -> None:
    """Wednesday becomes a rest day and the window ends that Wednesday: the build puts its
    sessions on Thursday, which stays as stored, so Wednesday keeps them."""
    end = TODAY + timedelta(days=7 * 3 - 5)
    monday = end - timedelta(days=2)

    def planned() -> int:
        return sum(
            monday <= day <= monday + timedelta(days=6) and status == "planned"
            for day, _, _, status in _stored(season).values()
        )

    before = planned()
    _settings(season, rest_days=[end.weekday()])
    done = _build(season, end, "a new rest day")
    assert planned() == before
    assert any(k["why"] == "window" for k in done["kept"])
