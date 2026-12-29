"""#751: a planned session tied to a calendar event leaves the plan when the event is gone.
Synthetic events and sessions only."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from test_coach_roles import RIDE
from test_coach_roles import rt as rt
from test_race_series import _next, _series, _today

from vibesynergy.query import event_gone, plan_model, plan_revision, race_events, race_series
from vibesynergy.store.schema import plan_revision as revision_table
from vibesynergy.store.schema import plan_session, plan_week

TUESDAY = ["TU"]


def _setup(rt, weeks: int = 4):
    today = _today(rt)
    monday = today - timedelta(days=today.weekday())
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=monday,
        end=monday + timedelta(days=7 * 12),
        reason="new",
        author="athlete",
    )
    first = _next(today + timedelta(days=1), 1)
    ident = _series(
        rt,
        start=first,
        rule={"byday": TUESDAY},
        session={"sport": "ride", "duration_min": 60},
    )
    days = [first + timedelta(weeks=n) for n in range(weeks)]
    made = {}
    for day in days:
        out = race_events.make_workout(
            rt.engine,
            race_series.occurrence_id(ident, day),
            name="Ride with the group",
            description=RIDE,
            author="athlete",
        )
        made[day] = out["session_id"]
    for day in days:
        mon = day - timedelta(days=day.weekday())
        plan_model.set_week(
            rt.engine,
            week=((mon - monday).days // 7) + 1,
            reason="hours",
            author="athlete",
            hours={"ride": 4.0},
            note="Calm week.",
        )
    return ident, days, made


def _status(rt) -> dict[str, str]:
    with rt.engine.connect() as conn:
        return {r.id: r.status for r in conn.execute(select(plan_session))}


def _revisions(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(revision_table).where(revision_table.c.author == event_gone.AUTHOR)
            ).mappings()
        ]


def test_nothing_is_gone_while_the_events_stand(rt) -> None:
    _setup(rt)
    assert event_gone.gone(rt.engine, _today(rt)) == []
    assert event_gone.sync(rt.engine, _today(rt))["revision"] is None


def test_a_series_that_ends_takes_its_future_sessions_out_in_one_revision(rt) -> None:
    ident, days, made = _setup(rt)
    today = _today(rt)
    race_events.delete(
        rt.engine,
        race_series.occurrence_id(ident, days[1]),
        reason="ended",
        author="athlete",
        scope="following",
    )
    assert {s["id"] for s in event_gone.gone(rt.engine, today)} == {made[d] for d in days[1:]}
    done = event_gone.sync(rt.engine, today, settings=rt.settings)
    assert done["revision"] and done["removed"] == 3
    status = _status(rt)
    assert status[made[days[0]]] == "planned"
    assert {status[made[d]] for d in days[1:]} == {"skipped"}
    (entry,) = _revisions(rt)  # one visible revision
    assert entry["cause"]["kind"] == "event" and entry["status"] == plan_revision.APPLIED
    assert len(entry["changes"]["sessions"]) == 3
    # The week hours went down by the session's hour; the notes are marked outdated (#733).
    with rt.engine.connect() as conn:
        hours = {r.monday: r.hours for r in conn.execute(select(plan_week))}
    monday = days[1] - timedelta(days=days[1].weekday())
    assert hours[monday] == {"ride": 3.0}
    assert any(f["kind"] == "week_note_stale" for f in entry["flags"])
    # The invariant: no planned session is tied to an event that no longer exists.
    assert event_gone.gone(rt.engine, today) == []
    assert event_gone.sync(rt.engine, today)["revision"] is None


def test_one_cancelled_date_removes_only_that_days_session(rt) -> None:
    ident, days, made = _setup(rt)
    race_events.delete(
        rt.engine,
        race_series.occurrence_id(ident, days[2]),
        reason="cancelled",
        author="athlete",
        scope="one",
    )
    event_gone.sync(rt.engine, _today(rt))
    status = _status(rt)
    assert status[made[days[2]]] == "skipped"
    assert {status[made[d]] for d in (days[0], days[1], days[3])} == {"planned"}


def test_a_deleted_event_takes_every_future_session_and_past_ones_stay(rt) -> None:
    ident, days, made = _setup(rt)
    race_events.delete(rt.engine, ident, reason="gone", author="athlete", scope="all")
    # A session dated today or earlier is history: a revision never touches it.
    with rt.engine.begin() as conn:
        conn.execute(
            plan_session.update().where(plan_session.c.id == made[days[0]]).values(date=_today(rt))
        )
    event_gone.sync(rt.engine, _today(rt))
    status = _status(rt)
    assert status[made[days[0]]] == "planned"
    assert {status[made[d]] for d in days[1:]} == {"skipped"}


def test_a_date_with_its_own_row_goes_with_its_series(rt) -> None:
    ident, days, made = _setup(rt, weeks=3)
    changed = race_series.occurrence_id(ident, days[1])
    race_events.change(
        rt.engine, changed, {"notes": "Bring lights"}, reason="n", author="athlete", scope="one"
    )
    race_events.delete(rt.engine, ident, reason="gone", author="athlete", scope="all")
    event_gone.sync(rt.engine, _today(rt))
    assert _status(rt)[made[days[1]]] == "skipped"


def test_undoing_a_change_of_one_date_keeps_its_session(rt) -> None:
    ident, days, _made = _setup(rt, weeks=3)
    changed = race_series.occurrence_id(ident, days[1])
    done = race_events.change(
        rt.engine, changed, {"notes": "Bring lights"}, reason="n", author="athlete", scope="one"
    )
    race_events.revert(rt.engine, done["audit_id"], reason="undo", author="athlete")
    # The date is a plain date of the series again, so its event still exists.
    assert event_gone.gone(rt.engine, _today(rt)) == []


def test_an_undone_removal_stays_undone(rt) -> None:
    ident, days, made = _setup(rt, weeks=2)
    race_events.delete(rt.engine, ident, reason="gone", author="athlete", scope="all")
    done = event_gone.sync(rt.engine, _today(rt))
    plan_revision.revert(rt.engine, done["revision"], author="athlete", today=_today(rt))
    assert _status(rt)[made[days[1]]] == "planned"
    assert event_gone.sync(rt.engine, _today(rt))["revision"] is None
    assert len(event_gone.gone(rt.engine, _today(rt), undone=True)) == 2


def test_a_session_stamped_with_a_fixed_moment_follows_its_event(rt) -> None:
    ident, days, _made = _setup(rt, weeks=2)
    day = days[1]
    moment = race_series.occurrence_id(ident, day)
    sid = plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name="Class",
        sport="Ride",
        description=RIDE,
        reason="moment",
        author="plan_builder",
        slot="fixed",
        template={"id": "fixed", "kind": "ride", "moment": f"event:{moment}", "counts": True},
    )["session_id"]
    assert event_gone.gone(rt.engine, _today(rt)) == []
    race_events.delete(rt.engine, moment, reason="cancelled", author="athlete", scope="one")
    assert sid in {s["id"] for s in event_gone.gone(rt.engine, _today(rt))}


def test_the_plan_audit_invariant_is_registered() -> None:
    from vibesynergy.query import plan_invariants

    assert plan_invariants.INVARIANTS["fixed.event_exists"].level == "week"


def test_a_workout_put_in_the_place_of_the_events_stays(rt, monkeypatch) -> None:
    ident, days, made = _setup(rt)
    own = {"day": days[1] + timedelta(days=1), "slot": "moment", "reason": "test"}

    def write(**values):
        return plan_model.set_session(rt.engine, author="athlete", **{**own, **values})

    moment = event_gone.MOMENT_PREFIX + race_series.occurrence_id(ident, days[1])
    stamp = {"id": "fixed", "kind": "group", "moment": moment}
    ride = {"name": "Group ride", "sport": "Ride", "description": RIDE}
    mine = write(session_id=None, template=stamp, **ride)["session_id"]
    race_events.delete(rt.engine, ident, reason="gone", author="athlete", scope="all")
    real, seen = event_gone.gone, []

    def replaced_after(engine, today, plan_id):
        found = real(engine, today, plan_id)
        if not seen:
            seen.append(mine in {s["id"] for s in found})
            text = "Main set\n- 45m Z2 HR"
            write(session_id=mine, name="Own run", sport="Run", description=text)
        return found

    monkeypatch.setattr(event_gone, "gone", replaced_after)
    done = event_gone.sync(rt.engine, _today(rt))
    status = _status(rt)
    assert seen == [True]
    assert done["revision"] and "error" not in done
    assert status[mine] == "planned" and status[made[days[2]]] == "skipped"


def test_an_event_that_comes_back_meanwhile_keeps_its_session(rt, monkeypatch) -> None:
    ident, days, made = _setup(rt)
    gone = race_events.delete(rt.engine, ident, reason="gone", author="athlete", scope="all")
    real, seen = event_gone.gone, []

    def back_after(engine, today, plan_id):
        found = real(engine, today, plan_id)
        if not seen:
            seen.append(len(found))
            race_events.revert(rt.engine, gone["audit_id"], reason="undo", author="athlete")
        return found

    monkeypatch.setattr(event_gone, "gone", back_after)
    done = event_gone.sync(rt.engine, _today(rt))
    assert seen[0] and done["revision"] is None
    assert _status(rt)[made[days[1]]] == "planned"
