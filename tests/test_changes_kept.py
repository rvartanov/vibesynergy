"""A rebuild of the season keeps what the athlete asked for in a chat, and what the AI coach
changed with a reason while its place in the season is the same. Synthetic data only."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from vibesynergy.query import (
    chat_approval,
    coach_changes,
    plan_builder,
    plan_model,
    plan_revision,
    workout_library,
    workout_method,
    workout_rerender,
)
from vibesynergy.store.schema import plan_session, plan_target, plan_week

TODAY = date(2031, 1, 1)  # a Wednesday
MONDAY = date(2031, 2, 3)  # well beyond the plan horizon
TUESDAY, THURSDAY = MONDAY + timedelta(days=1), MONDAY + timedelta(days=3)
REASON = "Easier because of a busy week"


def _built(day: date, template: str, **params: Any) -> dict[str, Any]:
    """A session as the builder's season holds it."""
    done = workout_library.render(template, "en", workout_method.load(None), on=day, **params)
    return {
        "date": day.isoformat(),
        "sport": "strength",
        "template": template,
        "params": done["params"],
        "name": done["name"],
        "minutes": 50,
        "description": done["text"],
    }


def _season(
    *, kind: str = "load", hours: float = 5.0, sessions: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    if sessions is None:
        sessions = [_built(TUESDAY, "strength_mt_a"), _built(THURSDAY, "strength_mt_b")]
    return {
        "language": "en",
        "weeks": [
            {
                "start": MONDAY.isoformat(),
                "phase": "build",
                "kind": kind,
                "sports": {"run": hours},
                "sessions": sessions,
            }
        ],
    }


def _apply(rt: Any, plan_id: str, found: dict[str, Any], **more: Any) -> dict[str, Any]:
    return plan_revision.apply(
        rt.engine,
        reason="rebuild",
        author="client:coach-runner",
        cause={"kind": "settings"},
        today=TODAY,
        horizon_end=TODAY + timedelta(days=8),
        plan_id=plan_id,
        **{k: found[k] for k in ("weeks", "targets", "sessions") if k in found},
        **more,
    )


def _merge(rt: Any, plan_id: str, season: dict[str, Any] | None = None, **more: Any) -> Any:
    season = season or _season()
    done = plan_builder.merge(rt.engine, plan_id, season, first=TODAY, today=TODAY, **more)
    return done, season


@pytest.fixture
def plan(runtime):
    plan_id = plan_model.create_plan(
        runtime.engine,
        name="Made up",
        start=MONDAY - timedelta(weeks=5),
        end=MONDAY + timedelta(weeks=3),
        reason="made-up plan",
        author="client:coach-runner",
    )["plan_id"]
    found, _ = _merge(runtime, plan_id)
    done = _apply(runtime, plan_id, found)
    assert done["counts"]["sessions"] == 2
    return runtime, plan_id, done["revision"]


def _rows(rt: Any) -> dict[str, Any]:
    with rt.engine.connect() as conn:
        return {r["id"]: dict(r) for r in conn.execute(select(plan_session)).mappings()}


def _id(plan_id: str, day: date) -> str:
    return f"{plan_id}:{day.isoformat()}:strength"


def _week_no(rt: Any) -> int:
    with rt.engine.connect() as conn:
        return conn.execute(select(plan_week.c.n).where(plan_week.c.monday == MONDAY)).scalar_one()


def _ask(rt: Any, tool: str, **arguments: Any) -> dict[str, Any]:
    return chat_approval.apply(
        rt,
        tool=tool,
        arguments=arguments,
        reason="Asked",
        confirmation="Move it please",
        key=f"{tool}-{sorted(arguments.items())}",
        author="client:coach-runner",
        app="VibeSynergy",
    )


def _tune(rt: Any, revision: int, **changes: Any) -> dict[str, Any]:
    return plan_revision.amend(
        rt.engine,
        revision,
        reason=REASON,
        author="client:coach-runner",
        today=TODAY,
        horizon_end=TODAY + timedelta(days=8),
        own=True,
        **changes,
    )


# --- what the athlete asked for in a chat -----------------------------------------------------


def test_a_training_moved_in_the_chat_stays_moved(plan) -> None:
    rt, plan_id, _ = plan
    ident, target = _id(plan_id, TUESDAY), MONDAY + timedelta(days=2)
    _ask(rt, "vibesynergy_plan_session_move", session_id=ident, date=target.isoformat())
    found, _ = _merge(rt, plan_id)
    assert ident not in {s["id"] for s in found["sessions"]}
    _apply(rt, plan_id, found)
    assert _rows(rt)[ident]["date"] == target


def test_a_training_skipped_in_the_chat_stays_skipped(plan) -> None:
    rt, plan_id, _ = plan
    ident = _id(plan_id, TUESDAY)
    _ask(rt, "vibesynergy_plan_session_skip", session_id=ident)
    found, _ = _merge(rt, plan_id)
    _apply(rt, plan_id, found)
    assert _rows(rt)[ident]["status"] == "skipped"


def test_an_undone_chat_change_is_no_agreement(plan) -> None:
    rt, plan_id, _ = plan
    ident = _id(plan_id, TUESDAY)
    done = _ask(rt, "vibesynergy_plan_session_skip", session_id=ident)
    with rt.engine.connect() as conn:
        assert chat_approval.asked_versions(conn, plan_id)
    chat_approval.undo(rt, done["id"])
    with rt.engine.connect() as conn:
        assert chat_approval.asked_versions(conn, plan_id) == set()


def test_hours_and_a_goal_set_in_the_chat_stay_and_a_note_holds_nothing(plan) -> None:
    rt, plan_id, _ = plan
    n = _week_no(rt)
    _ask(rt, "vibesynergy_plan_week_set", week=n, note="Take it easy")
    found, _ = _merge(rt, plan_id, _season(hours=7.0))
    assert [w["monday"] for w in found["weeks"]] == [MONDAY]
    _ask(rt, "vibesynergy_plan_target_set", week=n, sport="run", time_s=9000)
    found, _ = _merge(rt, plan_id, _season(hours=7.0))
    assert found["targets"] == []
    _ask(rt, "vibesynergy_plan_week_set", week=n, hours={"run": 3.0})
    found, _ = _merge(rt, plan_id, _season(hours=7.0))
    assert found["weeks"] == []


def test_hours_stay_when_only_the_note_changes_later(plan) -> None:
    rt, plan_id, _ = plan
    n = _week_no(rt)
    _ask(rt, "vibesynergy_plan_week_set", week=n, hours={"run": 3.0})
    done = _ask(rt, "vibesynergy_plan_week_set", week=n, note="Take it easy")
    with rt.engine.connect() as conn:
        assert done["version"] not in chat_approval.asked_versions(conn, plan_id)
    assert _merge(rt, plan_id, _season(hours=7.0))[0]["weeks"] == []


def test_a_goal_taken_away_in_the_chat_stays_away(plan) -> None:
    rt, plan_id, _ = plan
    n = _week_no(rt)
    _ask(rt, "vibesynergy_plan_target_set", week=n, sport="run")
    assert _merge(rt, plan_id, _season(hours=7.0))[0]["targets"] == []
    with rt.engine.connect() as conn:
        assert chat_approval.removed_targets(conn, plan_id) == {(n, "run")}
        assert chat_approval.removed_targets(conn, "another plan") == set()
    _ask(rt, "vibesynergy_plan_target_set", week=n, sport="run", time_s=9000)
    with rt.engine.connect() as conn:
        assert chat_approval.removed_targets(conn, plan_id) == set()


def test_a_change_in_another_plan_with_the_same_number_says_nothing_here(plan) -> None:
    rt, plan_id, _ = plan
    ident, target = _id(plan_id, TUESDAY), MONDAY + timedelta(days=2)
    done = _ask(rt, "vibesynergy_plan_session_move", session_id=ident, date=target.isoformat())
    table = chat_approval.plan_chat_change
    with rt.engine.begin() as conn:
        row = dict(conn.execute(select(table).where(table.c.id == done["id"])).mappings().one())
        row.pop("id")
        row.update(
            idempotency_key="other",
            arguments={**row["arguments"], "date": "2031-02-09"},
            undo={**row["undo"], "plan_id": "another plan"},
        )
        conn.execute(table.insert().values(**row))
        assert chat_approval.asked_sessions(conn, plan_id) == {ident}
        assert chat_approval.asked_versions(conn, "another plan") == {done["version"]}


def test_a_limit_still_reaches_a_training_moved_in_the_chat(plan) -> None:
    rt, plan_id, _ = plan
    moved = _ask(
        rt,
        "vibesynergy_plan_session_move",
        session_id=_id(plan_id, TUESDAY),
        date=(MONDAY + timedelta(days=2)).isoformat(),
    )
    assert moved["version"] in plan_builder.agreements(rt.engine, plan_id)
    assert moved["version"] not in plan_builder.agreements(rt.engine, plan_id, asked=False)


def _rewrite(rt: Any, ident: str) -> None:
    """The session's text built again, as new training values or a limit do."""
    row = _rows(rt)[ident]
    _apply(
        rt,
        row["plan_id"],
        {
            "sessions": [
                {
                    "id": ident,
                    "date": row["date"],
                    "name": row["name"],
                    "sport": row["sport"],
                    "description": re.sub(r"reps=\d+", "reps=9", plan_model.session_text(row)),
                    "template": row["workout"]["template"],
                }
            ]
        },
    )
    assert _rows(rt)[ident]["version"] > row["version"]


@pytest.mark.parametrize("release", [False, True])
def test_a_moved_training_written_again_since_stays_moved(plan, release) -> None:
    rt, plan_id, _ = plan
    ident, target = _id(plan_id, TUESDAY), MONDAY + timedelta(days=2)
    _ask(rt, "vibesynergy_plan_session_move", session_id=ident, date=target.isoformat())
    _rewrite(rt, ident)
    found, _ = _merge(rt, plan_id, release_agreed=release)
    assert ident not in {s["id"] for s in found["sessions"]}
    assert {"session": ident, "date": target.isoformat(), "why": "agreement"} in found["kept"]


def test_a_training_written_again_without_a_request_is_the_builders(plan) -> None:
    rt, plan_id, _ = plan
    ident = _id(plan_id, TUESDAY)
    done = _ask(rt, "vibesynergy_plan_session_move", session_id=ident, date="2031-02-05")
    chat_approval.undo(rt, done["id"])
    _rewrite(rt, ident)
    with rt.engine.connect() as conn:
        assert chat_approval.asked_sessions(conn, plan_id) == set()


# --- what the AI coach changed with a reason ----------------------------------------------------


def _other(rt: Any, plan_id: str, day: date = TUESDAY) -> dict[str, Any]:
    method = workout_method.load(None)
    done = workout_library.render("strength_sm", "en", method, on=day)
    return {
        "id": _id(plan_id, day),
        "date": day,
        "name": done["name"],
        "sport": done["type"],
        "description": done["text"],
        "slot": "strength",
        "template": workout_rerender.stamp(done, method, "en"),
        "layer": "season",
    }


@pytest.mark.parametrize("what", ["swap", "move", "remove"])
def test_a_reasoned_change_stays_with_its_reason(plan, what) -> None:
    rt, plan_id, revision = plan
    ident = _id(plan_id, TUESDAY)
    row = _rows(rt)[ident]
    item: dict[str, Any] = _other(rt, plan_id)
    if what == "remove":
        item = {"id": ident, "remove": True}
    elif what == "move":
        item = {
            **item,
            "date": MONDAY + timedelta(days=2),
            "name": row["name"],
            "description": plan_model.session_text(row),
            "template": row["workout"]["template"],
        }
    _tune(rt, revision, sessions=[item])
    before = _rows(rt)[ident]
    found, season = _merge(rt, plan_id)
    (kept,) = [k for k in found["kept"] if k["why"] == "coach"]
    assert kept["session"] == ident and kept["reason"] == REASON
    assert not [n for n in season.get("notes") or [] if n["kind"] == "coach_gone"]
    _apply(rt, plan_id, found)
    assert _rows(rt)[ident] == before
    # And once more: it does not wear off.
    assert [k for k in _merge(rt, plan_id)[0]["kept"] if k["why"] == "coach"]


def test_a_training_the_coach_added_stays(plan) -> None:
    rt, plan_id, revision = plan
    _tune(rt, revision, sessions=[_other(rt, plan_id, MONDAY + timedelta(days=5))])
    found, _ = _merge(rt, plan_id)
    assert not any(s.get("remove") for s in found["sessions"])


def test_a_change_that_no_longer_fits_goes_and_is_named(plan) -> None:
    rt, plan_id, revision = plan
    _tune(rt, revision, sessions=[_other(rt, plan_id)])
    found, season = _merge(rt, plan_id, _season(kind="recovery"))
    assert _id(plan_id, TUESDAY) in {s["id"] for s in found["sessions"]}
    (note,) = [n for n in season["notes"] if n["kind"] == "coach_gone"]
    assert note["n"] == 1 and REASON in note["text"]
    done = _apply(rt, plan_id, found, notes=season["notes"])
    assert "coach_gone" in {f["kind"] for f in done["flags"]}


def test_a_training_the_season_no_longer_has_goes_too(plan) -> None:
    rt, plan_id, revision = plan
    _tune(rt, revision, sessions=[_other(rt, plan_id)])
    found, season = _merge(rt, plan_id, _season(sessions=[_built(THURSDAY, "strength_mt_b")]))
    assert {"id": _id(plan_id, TUESDAY), "date": TUESDAY, "remove": True} in found["sessions"]
    assert season["notes"][0]["kind"] == "coach_gone"


def test_the_coachs_week_hours_stay_until_the_week_changes(plan) -> None:
    rt, plan_id, revision = plan
    _tune(rt, revision, weeks=[{"monday": MONDAY, "hours": {"run": 4.0}}])
    found, _ = _merge(rt, plan_id)
    assert found["weeks"] == [] and found["targets"] == []
    found, season = _merge(rt, plan_id, _season(hours=8.0))
    assert found["weeks"] and season["notes"][0]["kind"] == "coach_gone"


def test_an_easier_training_stays_with_the_coachs_recovery_week(plan) -> None:
    rt, plan_id, revision = plan
    week = {"monday": MONDAY, "kind": "recovery", "hours": {"run": 3.0}}
    _tune(rt, revision, weeks=[week], sessions=[_other(rt, plan_id)])
    found, _ = _merge(rt, plan_id)
    assert found["weeks"] == []
    kept = [k for k in found["kept"] if k["why"] == "coach"]
    assert {"session", "week"} <= {key for k in kept for key in k}


def test_the_coachs_goal_stays(plan) -> None:
    rt, plan_id, revision = plan
    _tune(rt, revision, targets=[{"monday": MONDAY, "sport": "run", "time_s": 14400}])
    assert _merge(rt, plan_id)[0]["targets"] == []
    with rt.engine.connect() as conn:
        assert conn.execute(select(plan_target.c.time_s)).scalar_one() == 14400


def test_a_goal_changed_twice_keeps_what_the_builder_had_first(plan) -> None:
    rt, plan_id, revision = plan
    for seconds in (14400, 10800):
        _tune(rt, revision, targets=[{"monday": MONDAY, "sport": "run", "time_s": seconds}])
    assert _merge(rt, plan_id)[0]["targets"] == []


def test_the_builders_own_changes_and_a_release_are_no_coach_changes(plan) -> None:
    rt, plan_id, revision = plan
    _tune(rt, revision, sessions=[_other(rt, plan_id)])
    found, _ = _merge(rt, plan_id, release_agreed=True)
    assert not [k for k in found["kept"] if k["why"] == "coach"]
    plan_revision.revert(rt.engine, revision, author="portal", today=TODAY)
    assert coach_changes._latest(rt.engine, plan_id) == {}


def test_a_revision_of_the_coach_itself_counts_and_is_not_shown(plan) -> None:
    rt, plan_id, _ = plan
    done = plan_revision.apply(
        rt.engine,
        reason=REASON,
        author="client:coach-runner",
        cause={"kind": "comment"},
        today=TODAY,
        horizon_end=TODAY + timedelta(days=8),
        sessions=[_other(rt, plan_id)],
        own=True,
    )
    (kept,) = [k for k in _merge(rt, plan_id)[0]["kept"] if k["why"] == "coach"]
    assert kept["reason"] == REASON
    assert "own" not in plan_revision.get(rt.engine, done["revision"])["cause"]


# --- what stands after an undo ----------------------------------------------------------------


def test_an_own_goal_an_undo_put_back_stays_when_the_plan_begins_earlier(plan) -> None:
    rt, plan_id, _ = plan
    who = {"reason": "made up", "author": "portal"}
    plan_model.set_target(rt.engine, week=_week_no(rt), sport="run", time_s=4000, **who)
    goal = {"monday": MONDAY, "sport": "run", "time_s": 7200}
    done = _apply(rt, plan_id, {"targets": [goal]})
    with rt.engine.begin() as conn:
        plan_model.begin_earlier(conn, plan_id, 2)
    plan_revision.revert(rt.engine, done["revision"], author="portal", today=TODAY)
    found, _ = _merge(rt, plan_id)
    assert found["targets"] == []
    with rt.engine.connect() as conn:
        assert conn.execute(select(plan_target.c.time_s)).scalar_one() == 4000


def test_the_builders_own_tuning_takes_no_origin_from_what_it_left_alone(plan) -> None:
    """The athlete moves a training of a revision, then the builder tunes another one in it,
    and both are written over and put back: the moved one is still the athlete's."""
    rt, plan_id, revision = plan
    ident = _id(plan_id, TUESDAY)
    who = {"reason": "made up", "author": "portal"}
    plan_model.move_session(rt.engine, session_id=ident, day=MONDAY, **who)
    moved = _rows(rt)[ident]["version"]
    shared = {"reason": "built", "author": "client:coach-runner", "today": TODAY}
    horizon = {"horizon_end": TODAY + timedelta(days=8)}
    item = _other(rt, plan_id, THURSDAY)
    plan_revision.amend(rt.engine, revision, sessions=[item], **shared, **horizon)
    done = _apply(rt, plan_id, {"sessions": [{"id": ident, "remove": True}]})
    plan_revision.revert(rt.engine, done["revision"], author="portal", today=TODAY)
    stands = plan_builder.standing(rt.engine, plan_id)
    assert stands(_rows(rt)[ident]["version"], "session", ident) == moved
    assert not {"own", "wrote"} & set(plan_revision.get(rt.engine, revision)["tuning"][0])
