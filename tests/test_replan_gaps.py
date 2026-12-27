"""#824: three gaps of a replan, built on synthetic plans.

1. The rhythm continues from the weeks that stay before ``from_day`` (a kept recovery week
   counts), not from next Monday.
2. A fixed moment keeps its set length in the rebuilt weeks.
3. A planned multisport is kept or rebuilt whole when some parts carry a hand edit."""

from __future__ import annotations

from datetime import timedelta

import sqlalchemy as sa
from test_recent_start import RECENT, TODAY, _kb, _plan, _settings, _trained
from tests_helpers import add_race

from vibesynergy.query import plan_builder, plan_model
from vibesynergy.store.schema import plan_session

NEXT_MONDAY = TODAY + timedelta(days=7)
RACES = """
[races.B]
taper_weeks = 0
week_hours_share = 1.0
easy_days_before = 1
easy_days_after = 0
long_share = 1.0
recovery_strength = false
recovery_week_over_minutes = 240
recovery_days = [{ days = 2 }]

[race_length]
minutes_per_km = { run = 6.0 }
"""


def _kinds(season: dict, n: int) -> list[str]:
    return [w["kind"] for w in season["weeks"][:n]]


def _week(rt, n: int, kind: str) -> None:
    plan_model.set_week(
        rt.engine,
        week=n,
        phase="base",
        kind=kind,
        hours={"run": 4.0, "ride": 4.0},
        reason="season layer",
        author="athlete",
    )


def _stored(rt, kept: list[str]) -> None:
    """Stored: a recovery week, this week (load 1), then the ``kept`` kinds from next Monday."""
    _plan(rt, [("base", "recovery"), ("base", "load")])
    for n, kind in enumerate(kept, start=3):
        _week(rt, n, kind)


def test_the_rhythm_continues_from_a_kept_recovery_week(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _trained(runtime)
    _stored(runtime, ["load", "recovery"])  # next Monday load, the week after it recovery
    from_day = NEXT_MONDAY + timedelta(days=14)
    season = plan_builder._season(  # pyright: ignore[reportPrivateUsage]
        runtime.engine, runtime.settings.data_dir, TODAY, from_day
    )
    assert season["weeks"][0]["start"] == from_day.isoformat()
    # After the kept recovery week a new block starts: three load weeks, then a recovery week.
    assert _kinds(season, 4) == ["load", "load", "load", "recovery"]


def test_without_from_day_the_season_starts_next_monday(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _trained(runtime)
    _stored(runtime, ["load", "recovery"])
    season = plan_builder._season(  # pyright: ignore[reportPrivateUsage]
        runtime.engine, runtime.settings.data_dir, TODAY
    )
    assert season["weeks"][0]["start"] == NEXT_MONDAY.isoformat()
    assert _kinds(season, 3) == ["load", "load", "recovery"]  # load week 1 was this week


def test_a_from_day_before_next_monday_leaves_the_start_alone(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _trained(runtime)
    _stored(runtime, ["load", "recovery"])
    season = plan_builder._season(  # pyright: ignore[reportPrivateUsage]
        runtime.engine, runtime.settings.data_dir, TODAY, TODAY + timedelta(days=2)
    )
    assert season["weeks"][0]["start"] == NEXT_MONDAY.isoformat()


# --- 2: a rebuilt fixed moment keeps its set length ------------------------------------------


def test_a_rebuilt_fixed_moment_is_written_at_its_set_length() -> None:
    moment = {
        "kind": "coaching",
        "name": "Run group",
        "minutes": 60,
        "time": "evening",
        "load": "easy",
        "counts_toward_hours": True,
        "day": 3,
        "frequency": "weekly",
    }
    session = plan_builder._moment_session(  # pyright: ignore[reportPrivateUsage]
        moment, "2026-11-12", None
    )
    assert session["minutes"] == 60 and session["fixed"] is True


# --- 3: a planned multisport is kept whole ---------------------------------------------------


def test_a_group_with_hand_edits_on_parts_one_and_three_is_kept_whole(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _trained(runtime)
    _stored(runtime, ["load", "load", "load", "recovery"])
    plan_id = plan_model.current_plan_id(runtime.engine)
    day = NEXT_MONDAY + timedelta(days=7 * 2 + 5)
    parts = [
        ("ms1-swim", "Swim", None),
        ("ms2-ride", "Ride", {"id": "ride_endurance", "params": {"minutes": 90}}),
        ("ms3-run", "Run", None),
    ]
    for slot, sport, template in parts:
        plan_model.set_session(
            runtime.engine,
            session_id=None,
            day=day,
            slot=slot,
            sport=sport,
            description="Main set\n- 20m free",
            name=f"Custom {sport}",
            author="athlete",
            reason="test",
            template=template,
        )
    from vibesynergy.query import plan_replan

    for release in (False, True):
        plan_replan.apply(
            runtime.engine,
            runtime.settings.data_dir,
            TODAY,
            reason="test",
            author="athlete",
            from_day=NEXT_MONDAY + timedelta(days=7),
            release_agreed=release,
        )
        with runtime.engine.connect() as conn:
            rows = conn.execute(
                sa.select(plan_session.c.slot, plan_session.c.status).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.date == day
                )
            ).all()
        planned = sorted(slot for slot, status in rows if status == "planned")
        assert planned == ["ms1-swim", "ms2-ride", "ms3-run"]


def _season_from(rt, from_day) -> dict:
    return plan_builder._season(  # pyright: ignore[reportPrivateUsage]
        rt.engine, rt.settings.data_dir, TODAY, from_day
    )


def test_the_hours_go_on_from_the_load_weeks_that_stay(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _trained(runtime)
    _stored(runtime, ["recovery", "load"])
    plan_model.set_week(
        runtime.engine, week=4, hours={"run": 9.5}, reason="season layer", author="athlete"
    )
    first = _season_from(runtime, NEXT_MONDAY + timedelta(days=14))["weeks"][0]
    assert first["kind"] == "load"
    assert 9.5 <= first["hours"] <= 9.5 * 1.1 + 0.25  # the KB's step above the last kept week


def test_the_hours_go_on_from_the_last_load_week_not_the_highest(runtime) -> None:
    _kb(runtime)
    _settings(runtime)
    _trained(runtime)
    _stored(runtime, ["load", "load"])
    for week, hours in ((3, 11.0), (4, 9.0)):
        plan_model.set_week(
            runtime.engine, week=week, hours={"run": hours}, reason="season layer", author="athlete"
        )
    first = next(
        w
        for w in _season_from(runtime, NEXT_MONDAY + timedelta(days=14))["weeks"]
        if w["kind"] == "load"
    )
    assert 9.0 <= first["hours"] <= 9.0 * 1.1 + 0.25


def test_the_start_note_names_the_week_the_hours_follow(runtime) -> None:
    _kb(runtime)
    _settings(runtime, hours_min=10, hours_max=14)
    _trained(runtime)
    _stored(runtime, ["load", "load"])
    plan_model.set_week(
        runtime.engine, week=4, hours={"run": 7.0}, reason="season layer", author="athlete"
    )
    notes = _season_from(runtime, NEXT_MONDAY + timedelta(days=14))["notes"]
    note = next(n for n in notes if n.get("setting") == "hours_min")
    assert note["used"] == 7.0
    assert "laatste opbouwweek die blijft staan (7" in note["text"]


def test_the_hours_before_a_kept_a_race_do_not_carry_over(runtime) -> None:
    _kb(runtime, f"{RECENT}\n[races.A]\nrecovery_weeks = 1\n")
    _settings(runtime)
    _trained(runtime)
    _stored(runtime, ["load", "race", "recovery"])
    plan_model.set_week(
        runtime.engine, week=3, hours={"run": 11.5}, reason="season layer", author="athlete"
    )
    add_race(
        runtime.engine,
        "Parkside 10K",
        NEXT_MONDAY + timedelta(days=13),
        "A",
        kind="race",
        sport="run",
    )
    season = _season_from(runtime, NEXT_MONDAY + timedelta(days=21))
    first = next(w for w in season["weeks"] if w["kind"] == "load")
    assert first["hours"] < 10


def test_the_recovery_days_of_a_race_in_a_kept_week_run_on(runtime) -> None:
    """A B race on the Sunday before the first rebuilt week: no key session, test or
    strength in its recovery days."""
    _kb(runtime, f"{RECENT}\n{RACES}")
    _settings(runtime, strength=True)
    _trained(runtime)
    _stored(runtime, ["load", "load"])
    from_day = NEXT_MONDAY + timedelta(days=14)
    calm = {(from_day + timedelta(days=k)).isoformat() for k in range(2)}

    def hard() -> list[tuple[str, str]]:
        week = _season_from(runtime, from_day)["weeks"][0]
        return [
            (s["date"], s["template"])
            for s in week["sessions"]
            if s["date"] in calm
            and (s.get("role") in ("key", "test", "hard") or s["sport"] == "strength")
        ]

    assert hard(), "without the race these days hold a hard session"
    add_race(
        runtime.engine, "Parkside 10K", from_day - timedelta(days=1), "B", kind="race", sport="run"
    )
    assert hard() == []


def test_a_group_session_goes_to_its_own_moment_only() -> None:
    def filled(key: str | None, name: str = "Group A") -> dict:
        return {"name": name, "workout": {"template": {"moment": key} if key else {}}}

    pick = plan_builder._filled_for  # pyright: ignore[reportPrivateUsage]
    assert pick([filled("a")], "b", []) is None  # event B on event A's old day
    assert pick([own := filled("b")], "b", []) is own
    assert pick([old := filled(None)], "b", []) is old  # stored before moments had a key


def test_a_skipped_session_an_undo_put_back_is_still_the_athletes(runtime) -> None:
    from vibesynergy.query import plan_revision

    _plan(runtime, [("base", "load")])
    day = NEXT_MONDAY + timedelta(days=2)
    ident = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        slot="key1",
        sport="Run",
        description="- 30m Z2 Pace",
        name="Run",
        author="client:coach-runner",
        reason="test",
    )["session_id"]
    plan_model.skip_session(runtime.engine, session_id=ident, reason="away", author="portal")
    again = {
        "id": ident,
        "date": day,
        "slot": "key1",
        "name": "Run",
        "sport": "Run",
        "description": "- 30m Z2 Pace",
    }
    done = plan_revision.apply(
        runtime.engine,
        reason="test",
        author="client:coach-runner",
        cause={"kind": "settings"},
        today=TODAY,
        horizon_end=TODAY + timedelta(days=13),
        sessions=[again],
    )
    edited, _, _ = plan_builder.own_edits(
        runtime.engine, plan_model.current_plan_id(runtime.engine)
    )
    assert ident not in edited  # planned again, by a revision
    plan_revision.revert(runtime.engine, done["revision"], author="athlete", today=TODAY)
    edited, _, undone = plan_builder.own_edits(
        runtime.engine, plan_model.current_plan_id(runtime.engine)
    )
    assert ident in edited and undone
