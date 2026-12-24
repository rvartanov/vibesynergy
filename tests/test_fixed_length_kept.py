"""#763: the coached session of a fixed coaching moment keeps its own content on a replan,
but its length is the moment's: it keeps (or gets back) the fixed stamp, so it is no hand
edit and ``fixed.honoured`` counts its slot. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from test_fixed_honoured_events import _event, _honoured, _plan
from test_rebuild_followup import STEPS_45, THURSDAY

from vibesynergy.query import group_training, plan_builder, plan_model, plan_revision
from vibesynergy.store.schema import plan_session, plan_week

NAME = "Training geven Run group 45'"
TODAY = date(2031, 1, 1)


def _moment() -> dict[str, Any]:
    return {
        "date": THURSDAY.isoformat(),
        "sport": "Run",
        "template": "fixed",
        "kind": "coaching",
        "name": "Training geven Run group",
        "minutes": 60,
        "description": "x",
        "fixed": True,
        "moment": "moment:made-up",
        "counts": True,
    }


def _season() -> dict[str, Any]:
    monday = THURSDAY - timedelta(days=3)
    return {
        "weeks": [
            {
                "start": monday.isoformat(),
                "phase": "base",
                "kind": "build",
                "sports": {"run": 4.0},
                "sessions": [_moment()],
            }
        ]
    }


def _write(rt, template=None) -> str:
    return plan_model.set_session(
        rt.engine,
        session_id=None,
        day=THURSDAY,
        name=NAME,
        sport="Run",
        description=STEPS_45,
        reason="made-up",
        author="athlete",
        template=template,
    )["session_id"]


def test_a_kept_coached_session_gets_the_fixed_stamp_back(runtime) -> None:
    plan_id = _plan(runtime)
    ident = _write(runtime)  # a sync wrote its workout without the stamp: a "hand edit"
    done = plan_builder.merge(runtime.engine, plan_id, _season(), first=TODAY, today=TODAY)
    assert {"session": ident, "date": THURSDAY.isoformat(), "why": "hand_edit"} in done["kept"]
    stamped = [s for s in done["sessions"] if s.get("id") == ident]
    assert len(stamped) == 1
    assert stamped[0]["template"]["id"] == "fixed" and stamped[0]["template"]["counts"] is True
    assert stamped[0]["name"] == NAME  # its own content stays
    assert "45m" in stamped[0]["description"]


def test_a_session_of_another_kind_is_left_alone(runtime) -> None:
    plan_id = _plan(runtime)
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=THURSDAY,
        name="Own long run",
        sport="Run",
        description=STEPS_45,
        reason="made-up",
        author="athlete",
    )
    done = plan_builder.merge(runtime.engine, plan_id, _season(), first=TODAY, today=TODAY)
    assert [s for s in done["sessions"] if s.get("template")] == []


def test_the_stamp_survives_a_group_training_write(runtime) -> None:
    _plan(runtime)
    fixed = {"id": "fixed", "kind": "coaching", "moment": "moment:made-up", "counts": True}
    ident = _write(runtime, fixed)
    assert plan_model.fixed_stamp(runtime.engine, ident) == fixed
    plan_model.set_session(
        runtime.engine,
        session_id=ident,
        day=THURSDAY,
        name=NAME,
        sport="Run",
        description=STEPS_45.replace("45m", "50m"),
        reason="made-up",
        author="sync",
        template=plan_model.fixed_stamp(runtime.engine, ident),
    )
    with runtime.engine.connect() as conn:
        row = conn.execute(plan_session.select().where(plan_session.c.id == ident)).mappings().one()
    assert not plan_builder._hand_made(runtime.engine, dict(row), [])
    assert plan_model.fixed_stamp(runtime.engine, None) is None


def test_a_stamped_session_is_counted_at_the_moments_length(runtime) -> None:
    _plan(runtime)
    _event(runtime, repeat=None)
    _write(runtime, {"id": "fixed", "kind": "coaching_session", "moment": None, "counts": False})
    assert group_training.is_coached({"sport": "Run", "name": NAME})
    assert _honoured(runtime, {})[0] == []


def _merged(rt, plan_id: str) -> list[dict[str, Any]]:
    done = plan_builder.merge(rt.engine, plan_id, _season(), first=TODAY, today=TODAY)
    return done["sessions"]


def test_a_filled_group_workout_survives_every_replan(runtime) -> None:
    """The stamp makes the session the season's own, but its workout came from the group
    training: a rebuild must not write the moment's placeholder over it."""
    plan_id = _plan(runtime)
    fixed = {"id": "fixed", "kind": "coaching", "moment": "moment:made-up", "counts": True}
    ident = _write(runtime, fixed)
    (item,) = _merged(runtime, plan_id)
    assert item["id"] == ident and not item.get("remove")
    assert item["name"] == NAME and "45m" in item["description"]
    assert item["template"]["id"] == "fixed"
    # Written back as merged, the next replan keeps it too.
    plan_model.set_session(
        runtime.engine,
        session_id=ident,
        day=item["date"],
        name=item["name"],
        sport=item["sport"],
        description=item["description"],
        reason="made-up",
        author="athlete",
        slot=item["slot"],
        template=item["template"],
    )
    (again,) = _merged(runtime, plan_id)
    assert (again["id"], again["name"], again["description"]) == (
        ident,
        item["name"],
        item["description"],
    )


def test_a_moment_without_a_group_workout_follows_the_season(runtime) -> None:
    plan_id = _plan(runtime)
    for language in ("nl", "en"):
        text = group_training.placeholder("Older name", 45, language)
        assert group_training.is_placeholder(text)
    plan_model.set_session(
        runtime.engine,
        session_id=f"{plan_id}:{THURSDAY.isoformat()}:Run",
        day=THURSDAY,
        name=NAME,
        sport="Run",
        description=group_training.placeholder("Older name", 45),
        reason="made-up",
        author="athlete",
        template={"id": "fixed", "kind": "coaching"},
    )
    (item,) = [s for s in _merged(runtime, plan_id) if not s.get("remove")]
    assert item["name"] == "Training geven Run group" and item["description"] == "x"


def test_a_second_fixed_run_on_the_day_gets_an_id_of_its_own(runtime) -> None:
    plan_id = _plan(runtime)
    ident = f"{plan_id}:{THURSDAY.isoformat()}:Run"
    plan_model.set_session(
        runtime.engine,
        session_id=ident,
        day=THURSDAY,
        name=NAME,
        sport="Run",
        description=STEPS_45,
        reason="made-up",
        author="athlete",
        template={"id": "fixed", "kind": "coaching"},
    )
    season = _season()
    own = {**_moment(), "kind": "run", "name": "Own fixed run", "moment": "moment:other"}
    season["weeks"][0]["sessions"].insert(0, own)
    done = plan_builder.merge(runtime.engine, plan_id, season, first=TODAY, today=TODAY)
    named = {s["id"]: s["name"] for s in done["sessions"]}
    assert len(done["sessions"]) == 2
    assert named == {ident: NAME, f"{ident}-2": "Own fixed run"}


def test_two_filled_group_workouts_on_a_day_both_stay(runtime) -> None:
    plan_id = _plan(runtime)
    first = _moment()
    second = {**_moment(), "name": "Training geven Other group", "moment": "moment:two"}
    texts = {first["moment"]: STEPS_45, second["moment"]: STEPS_45.replace("45m", "40m")}
    for slot, moment in (("Run", second), ("Run-2", first)):
        plan_model.set_session(
            runtime.engine,
            session_id=f"{plan_id}:{THURSDAY.isoformat()}:{slot}",
            day=THURSDAY,
            name=moment["name"],
            sport="Run",
            description=texts[moment["moment"]],
            reason="made-up",
            author="athlete",
            slot=slot,
            template={"id": "fixed", "kind": "coaching", "moment": moment["moment"]},
        )
    season = _season()
    season["weeks"][0]["sessions"] = [first, second]
    done = plan_builder.merge(runtime.engine, plan_id, season, first=TODAY, today=TODAY)
    assert not [s for s in done["sessions"] if s.get("remove")]
    found = {s["id"]: (s["name"], "40m" in s["description"]) for s in done["sessions"]}
    assert found == {
        f"{plan_id}:{THURSDAY.isoformat()}:Run": (second["name"], True),
        f"{plan_id}:{THURSDAY.isoformat()}:Run-2": (first["name"], False),
    }


def test_a_midweek_end_does_not_double_a_session_the_build_shifts(runtime) -> None:
    plan_id = _plan(runtime)
    monday = THURSDAY - timedelta(days=3)
    ids = [
        plan_model.set_session(
            runtime.engine,
            session_id=f"{plan_id}:{day.isoformat()}:Run",
            day=day,
            name="Own fixed run",
            sport="Run",
            description="- 30m Z2 HR",
            reason="made-up",
            author="athlete",
            template={"id": "fixed", "kind": "run"},
        )["session_id"]
        for day in (monday + timedelta(days=2), monday + timedelta(days=4))
    ]
    season = _season()
    season["weeks"][0]["sessions"] = [
        {**_moment(), "kind": "run", "name": "Own fixed run", "date": day.isoformat()}
        for day in (monday + timedelta(days=1), THURSDAY)
    ]
    done = plan_builder.merge(
        runtime.engine,
        plan_id,
        season,
        first=TODAY,
        today=TODAY,
        until=monday + timedelta(days=2),
    )
    removed = [s["id"] for s in done["sessions"] if s.get("remove")]
    written = [s["date"] for s in done["sessions"] if not s.get("remove")]
    # Tuesday comes in for Wednesday; Friday, after the window, stays: still two runs.
    assert written == [monday + timedelta(days=1)] and removed == ids[:1]


def test_a_week_edited_by_hand_stays_the_athletes_after_an_undo(runtime) -> None:
    plan_id = _plan(runtime)
    monday = THURSDAY - timedelta(days=3)

    def kept() -> list[Any]:
        season = _season()
        season["weeks"][0]["sessions"] = []
        done = plan_builder.merge(
            runtime.engine, plan_id, season, first=TODAY, today=TODAY, release_agreed=True
        )
        return [k["monday"] for k in done["kept"] if k.get("week")]

    with runtime.engine.connect() as conn:
        n = conn.execute(select(plan_week.c.n).where(plan_week.c.monday == monday)).scalar() or 1
    plan_model.set_week(runtime.engine, week=n, reason="own", author="portal", hours={"run": 2.0})
    assert kept() == [monday.isoformat()]
    done = plan_revision.apply(
        runtime.engine,
        reason="made-up change",
        author="coach",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=monday + timedelta(days=60),
        weeks=[{"monday": monday, "hours": {"run": 5.0}}],
    )
    plan_revision.revert(runtime.engine, done["revision"], author="portal", today=TODAY)
    assert kept() == [monday.isoformat()]


def test_a_filled_workout_without_a_moment_key_is_matched_by_name(runtime) -> None:
    plan_id = _plan(runtime)
    second = {**_moment(), "name": "Training geven Other group", "moment": "moment:two"}
    ident = plan_model.set_session(
        runtime.engine,
        session_id=f"{plan_id}:{THURSDAY.isoformat()}:Run-2",
        day=THURSDAY,
        name=second["name"],
        sport="Run",
        description=STEPS_45,
        reason="made-up",
        author="athlete",
        slot="Run-2",
        template={"id": "fixed", "kind": "coaching"},
    )["session_id"]
    season = _season()
    season["weeks"][0]["sessions"] = [_moment(), second]
    done = plan_builder.merge(runtime.engine, plan_id, season, first=TODAY, today=TODAY)
    found = {s["id"]: s["name"] for s in done["sessions"]}
    assert len(found) == 2 and found[ident] == second["name"]
    assert sorted(found.values()) == sorted([_moment()["name"], second["name"]])
