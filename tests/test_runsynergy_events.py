"""RunSynergy trainings become events with their workout (#425). Synthetic feed data only."""

from __future__ import annotations

import json
from datetime import date

import pytest
from sqlalchemy import select, update
from test_runsynergy import TUESDAY, _calendar, _event, _put

from vibesynergy.core.timeutil import utc_now
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.query import (
    group_training,
    plan_model,
    race_events,
    race_series,
    runsynergy,
    runsynergy_events,
)
from vibesynergy.sources.runsynergy import AHEAD_DAYS, PAST_DAYS, map_trainings
from vibesynergy.store.schema import calendar_item, plan_session

TODAY = date(2026, 11, 16)  # a Monday; the trainings are on Tuesdays


def _tuesday(day: str, **changes) -> dict:
    return TUESDAY | {"datum": day} | changes


def _uid(day: str, n: int = 1) -> str:
    return f"rs-3-{day.replace('-', '')}-{n}@runsynergy.example"


def _ics(*items: dict, cancelled: tuple[str, ...] = ()) -> str:
    events = []
    for n, data in enumerate(items, 1):
        start = (
            data["datum"].replace("-", "")
            + "T"
            + data.get("start", "19:00").replace(":", "")
            + "00"
        )
        status = "CANCELLED" if data["datum"] in cancelled else "CONFIRMED"
        events.append(_event(_uid(data["datum"], n), start, data, status=status))
    return _calendar(*events)


def _plan(runtime) -> str:
    out = plan_model.create_plan(
        runtime.engine,
        name="Plan",
        start=date(2026, 11, 2),
        end=date(2027, 7, 3),
        reason="r",
        author="athlete",
    )
    return out["plan_id"] if isinstance(out, dict) else out


def _events(runtime, *, deleted: bool = False) -> list[dict]:
    with runtime.engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(select(calendar_item).order_by(calendar_item.c.id)).mappings()
        ]
    return [r for r in rows if deleted or r["deleted_at"] is None]


def _sessions(runtime, day: date) -> list[dict]:
    with runtime.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(select(plan_session).where(plan_session.c.date == day)).mappings()
        ]


def _sync(runtime, *items: dict, cancelled: tuple[str, ...] = ()) -> dict:
    _put(runtime, _ics(*items, cancelled=cancelled), TODAY)
    return runsynergy_events.reconcile(runtime.engine, TODAY)


# -- the role choice ----------------------------------------------------------------------


def test_nothing_comes_in_until_a_role_is_chosen(runtime) -> None:
    _plan(runtime)
    assert runsynergy.roles(runtime.engine) is None
    assert _sync(runtime, _tuesday("2026-11-17")) == {}
    assert _events(runtime) == []
    # Before the choice, the older workout proposal is still there.
    assert group_training.proposals(runtime.engine, TODAY, date(2026, 11, 30))


def test_only_the_ticked_role_brings_trainings_in(runtime) -> None:
    runner = _tuesday("2026-11-18", rol="loper", club="Run group", datum="2026-11-18")
    runsynergy.save_roles(runtime.engine, ["athlete"])
    _sync(runtime, _tuesday("2026-11-17"), runner)
    (event,) = _events(runtime)
    assert event["kind"] == "group_training"
    assert event["date"] == date(2026, 11, 18)
    assert race_events.public(event)["runsynergy"] == {"role": "runner"}

    runsynergy.save_roles(runtime.engine, ["coach"])
    runsynergy_events.reconcile(runtime.engine, TODAY)
    (event,) = _events(runtime)  # the runner's event went, the coach's came
    assert event["kind"] == "coaching_session"
    assert event["date"] == date(2026, 11, 17)
    # With a choice made, the trainings no longer wait as proposals.
    assert group_training.proposals(runtime.engine, TODAY, date(2026, 11, 30)) == {}


def test_save_roles_refuses_an_unknown_role(runtime) -> None:
    try:
        runsynergy.save_roles(runtime.engine, ["manager"])
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("an unknown role was saved")
    assert runsynergy.save_roles(runtime.engine, ["athlete", "coach"]) == ["coach", "athlete"]


# -- a new one-off and a weekly series ---------------------------------------------------------


def test_a_new_one_off_training_becomes_an_event_with_the_trainer_workout(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    done = _sync(runtime, _tuesday("2026-11-17"))
    assert done["added"] == 1
    (event,) = _events(runtime)
    assert event["kind"] == "coaching_session"
    assert event["origin"] == "runsynergy"
    assert event["name"] == "Training geven Loopgroep Stad"
    assert event["start_time"] == "19:00"
    assert event["repeat"] is None
    assert event["session"] == {"sport": "run", "duration_min": 90}
    (session,) = _sessions(runtime, date(2026, 11, 17))
    built, _how = group_training.build(_tuesday("2026-11-17"))
    assert group_training.same_text(group_training.session_text(session), built)
    states = race_events.session_states(runtime.engine, [event])
    assert states[event["id"]]["state"] == "filled"
    assert event["workout_id"] == session["id"]  # the explicit link (#424 phase d1)
    # The change is visible with undo: one revertable entry by the sync.
    history = race_events.history(runtime.engine, event["id"])
    assert history[0]["author"] == "runsynergy"
    # A second sync with nothing new changes nothing.
    assert _sync(runtime, _tuesday("2026-11-17")) == {}


def test_trainings_on_the_same_weekday_become_one_weekly_series(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    (series,) = _events(runtime)
    assert series["repeat"]["byday"] == ["TU"]
    assert series["date"] == date(2026, 11, 17)
    assert series["start_time"] == "19:00"
    dates = race_series.dates(series["repeat"], series["date"], TODAY, date(2026, 12, 1))
    assert [d.isoformat() for d in dates] == list(days)
    for d in days:
        assert len(_sessions(runtime, date.fromisoformat(d))) == 1
    item = race_events.listing(runtime.engine, since=TODAY, until=date(2026, 12, 1), today=TODAY)
    assert {o["session"]["state"] for o in item[0]["occurrences"]} == {"filled"}
    # The dates have no rows of their own: the series keeps their links (#424 phase d1).
    assert sorted(series["links"]["workouts"]) == list(days)


def test_a_substitute_turn_is_a_one_off_next_to_the_series(runtime) -> None:
    runsynergy.save_roles(runtime.engine, ["coach"])
    thursday = _tuesday("2026-11-19")
    _sync(runtime, _tuesday("2026-11-17"), _tuesday("2026-11-24"), thursday)
    events = _events(runtime)
    assert sorted(bool(e["repeat"]) for e in events) == [False, True]
    (single,) = [e for e in events if not e["repeat"]]
    assert single["date"] == date(2026, 11, 19)


# -- the placeholder until the content is there ------------------------------------------------


def test_the_workout_is_the_placeholder_until_the_group_schedule_has_content(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    empty = _tuesday("2026-11-17", onderdelen=[])
    _sync(runtime, empty)
    (event,) = _events(runtime)
    assert event["session"] == {"sport": "run", "duration_min": runsynergy_events.DEFAULT_MINUTES}
    assert _sessions(runtime, date(2026, 11, 17)) == []  # nothing goes to the watch
    assert race_events.session_states(runtime.engine, [event])[event["id"]]["state"] == "empty"

    _sync(runtime, _tuesday("2026-11-17"))  # the content arrives
    (event,) = _events(runtime)
    assert event["session"] == {"sport": "run", "duration_min": 90}
    assert len(_sessions(runtime, date(2026, 11, 17))) == 1
    assert race_events.session_states(runtime.engine, [event])[event["id"]]["state"] == "filled"


# -- a change and a cancellation --------------------------------------------------------------


def test_a_change_in_runsynergy_updates_the_event_and_its_workout(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    _sync(runtime, _tuesday("2026-11-17"))
    later = _tuesday("2026-11-17", start="19:30", titel="Heuvels")
    later["onderdelen"] = [
        *TUESDAY["onderdelen"][:2],
        {"deel": "kern", "min": 30, "tekst": "6x 4' DL3 / 1' DL1"},
        TUESDAY["onderdelen"][3],
    ]
    done = _sync(runtime, later)
    assert done["changed"] >= 1
    (event,) = _events(runtime)
    assert event["start_time"] == "19:30"
    assert event["session"]["duration_min"] == 78
    (session,) = [s for s in _sessions(runtime, date(2026, 11, 17)) if s["status"] == "planned"]
    assert group_training.same_text(
        group_training.session_text(session), group_training.build(later)[0]
    )


def test_a_cancellation_removes_the_event_and_its_workout(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    _sync(runtime, _tuesday("2026-11-17"))
    done = _sync(runtime, _tuesday("2026-11-17"), cancelled=("2026-11-17",))
    assert done["removed"] == 1
    assert _events(runtime) == []
    assert {s["status"] for s in _sessions(runtime, date(2026, 11, 17))} == {"skipped"}
    # Back on in RunSynergy: back as an event.
    _sync(runtime, _tuesday("2026-11-17"))
    assert len(_events(runtime)) == 1


def test_a_cancelled_date_of_a_series_is_skipped(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    _sync(runtime, *(_tuesday(d) for d in days), cancelled=("2026-11-24",))
    (series,) = _events(runtime)
    assert series["repeat"]["exdates"] == ["2026-11-24"]
    assert {s["status"] for s in _sessions(runtime, date(2026, 11, 24))} == {"skipped"}


def test_a_series_that_leaves_runsynergy_takes_its_workouts_out(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    # The Tuesdays are gone; the group still trains on a Thursday, so the link does look ahead.
    _sync(runtime, _tuesday("2026-12-10"))
    assert [e["date"] for e in _events(runtime)] == [date(2026, 12, 10)]
    for day in days:
        assert {s["status"] for s in _sessions(runtime, date.fromisoformat(day))} == {"skipped"}


def test_a_running_series_that_leaves_runsynergy_takes_its_future_workouts_out(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    later = date(2026, 11, 19)
    _put(runtime, _ics(_tuesday("2026-12-10")), later)
    runsynergy_events.reconcile(runtime.engine, later)
    (series,) = [e for e in _events(runtime) if e["repeat"]]
    assert series["repeat"]["until"] == "2026-11-18"
    status = {d: {s["status"] for s in _sessions(runtime, date.fromisoformat(d))} for d in days}
    assert status == {days[0]: {"planned"}, days[1]: {"skipped"}, days[2]: {"skipped"}}


def test_a_series_that_comes_back_in_runsynergy_comes_back_with_its_workouts(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    _sync(runtime, _tuesday("2026-12-10"))
    _sync(runtime, *(_tuesday(d) for d in days))
    (series,) = [e for e in _events(runtime) if e["repeat"]]
    assert series["date"] == date(2026, 11, 17)
    for day in days:
        states = [s["status"] for s in _sessions(runtime, date.fromisoformat(day))]
        assert states.count("planned") == 1


def test_a_series_that_was_ended_and_comes_back_starts_again(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    later = date(2026, 11, 19)

    def sync(*items: dict) -> None:
        _put(runtime, _ics(*items), later)
        runsynergy_events.reconcile(runtime.engine, later)

    sync(_tuesday("2026-12-10"))
    for _again in range(2):
        sync(*(_tuesday(d) for d in days))
        old, new = [e for e in _events(runtime) if e["repeat"]]
        assert (old["repeat"]["until"], new["date"]) == ("2026-11-18", date(2026, 11, 24))
        for day in days:
            states = [s["status"] for s in _sessions(runtime, date.fromisoformat(day))]
            assert states.count("planned") == 1


def test_undoing_the_end_of_a_series_never_leads_to_a_second_one(runtime) -> None:
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    later = date(2026, 11, 19)
    _put(runtime, _ics(_tuesday("2026-12-10")), later)
    runsynergy_events.reconcile(runtime.engine, later)
    (series,) = [e for e in _events(runtime) if e["repeat"]]
    ending = race_events.history(runtime.engine, series["id"], 1)[0]["audit_id"]
    race_events.revert(runtime.engine, ending, reason="undo", author="athlete")
    _put(runtime, _ics(*(_tuesday(d) for d in days)), later)
    runsynergy_events.reconcile(runtime.engine, later)
    (again,) = [e for e in _events(runtime) if e["repeat"]]
    assert (again["id"], again["repeat"]["until"]) == (series["id"], None)


def test_his_own_weekly_event_goes_on_when_runsynergy_stops_giving_it(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    own = race_events.add(
        runtime.engine,
        {
            "kind": "coaching_session",
            "name": "My Tuesday group",
            "date": date(2026, 11, 10),
            "repeat": {"byday": ["TU"]},
        },
        reason="own",
        author="athlete",
        expect="event",
    )["race"]["id"]
    days = ("2026-11-17", "2026-11-24")
    _sync(runtime, *(_tuesday(d) for d in days))
    assert [e["id"] for e in _events(runtime)] == [own]
    _sync(runtime, *(_tuesday(d) for d in days), cancelled=("2026-11-24",))
    _sync(runtime, _tuesday("2026-12-10"))
    (event,) = [e for e in _events(runtime) if e["id"] == own]
    assert event["repeat"]["until"] is None
    assert event["repeat"]["exdates"] == []  # the date the sync skipped is his again
    assert runsynergy_events.link_of(event) is None
    for day in days:  # the workouts the sync wrote go, his event stays
        assert {s["status"] for s in _sessions(runtime, date.fromisoformat(day))} == {"skipped"}


def test_a_role_that_is_no_longer_ticked_takes_its_workouts_out(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24")
    _sync(runtime, *(_tuesday(d) for d in days))
    runsynergy.save_roles(runtime.engine, ["athlete"])
    runsynergy_events.reconcile(runtime.engine, TODAY)
    for day in days:
        assert {s["status"] for s in _sessions(runtime, date.fromisoformat(day))} == {"skipped"}


def test_another_start_time_on_one_date_is_its_own_event(runtime) -> None:
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    moved = [_tuesday(d) for d in days]
    moved[1] = _tuesday("2026-11-24", start="20:00")
    _sync(runtime, *moved)
    events = _events(runtime)
    (series,) = [e for e in events if e["repeat"]]
    (single,) = [e for e in events if not e["repeat"]]
    assert "2026-11-24" in series["repeat"]["exdates"]
    assert (single["date"], single["start_time"]) == (date(2026, 11, 24), "20:00")


# -- what he changed by hand stays --------------------------------------------------------------


def test_a_hand_change_is_not_undone_by_the_next_sync(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    _sync(runtime, _tuesday("2026-11-17"))
    (event,) = _events(runtime)
    # Since #424 phase b its time is RunSynergy's (refused here); its notes are his.
    with pytest.raises(race_events.RaceError, match="RunSynergy"):
        race_events.change(
            runtime.engine, event["id"], {"start_time": "18:45"}, reason="mine", author="athlete"
        )
    race_events.change(
        runtime.engine, event["id"], {"notes": "Bring shoes"}, reason="mine", author="athlete"
    )
    (session,) = _sessions(runtime, date(2026, 11, 17))
    plan_model.set_session(
        runtime.engine,
        session_id=session["id"],
        day=session["date"],
        name=session["name"],
        sport=session["sport"],
        description="My own version\n\n- 60m Z1 HR",
        reason="mine",
        author="athlete",
        slot=session["slot"],
    )
    later = _tuesday("2026-11-17", start="19:30", titel="Heuvels")
    later["onderdelen"] = TUESDAY["onderdelen"][:3]  # no cool-down: 70 minutes
    _sync(runtime, later)
    (event,) = _events(runtime)
    assert event["start_time"] == "19:30"  # RunSynergy's
    assert event["notes"] == "Bring shoes"  # his
    assert event["session"]["duration_min"] == 70  # RunSynergy's, he left it
    (session,) = _sessions(runtime, date(2026, 11, 17))
    assert "My own version" in group_training.session_text(session)


def test_an_event_from_runsynergy_is_not_deleted_here(runtime) -> None:
    """#424 phase b: it follows RunSynergy; a delete here is refused for every caller."""
    runsynergy.save_roles(runtime.engine, ["coach"])
    _sync(runtime, _tuesday("2026-11-17"))
    (event,) = _events(runtime)
    with pytest.raises(race_events.RaceError) as refused:
        race_events.delete(runtime.engine, event["id"], reason="not this one", author="athlete")
    assert refused.value.code == "from_source"
    _sync(runtime, _tuesday("2026-11-17", start="19:15"))
    assert [e["start_time"] for e in _events(runtime)] == ["19:15"]


# -- never two events for one training ---------------------------------------------------------


def test_both_routes_report_one_training_once(runtime) -> None:
    runsynergy.save_roles(runtime.engine, ["athlete"])
    runner = _tuesday("2026-11-17", rol="loper", club="Run group")
    mcp = {
        "clubs": [{"slug": "run-group", "naam": "Run group", "rollen": ["loper"]}],
        "weeks": {
            "run-group": [
                {
                    "trainingen": [
                        {
                            "id": 77,
                            "datum": "2026-11-17",
                            "soort": "groep",
                            "titel": "Other title",
                            "kern": "6x 1 min DL3",
                            "stappen": ["10 min inlopen"],
                        }
                    ]
                }
            ]
        },
        "today": {},
    }
    first = date.fromordinal(TODAY.toordinal() - PAST_DAYS)
    last = date.fromordinal(TODAY.toordinal() + AHEAD_DAYS)
    stored = runtime.raw.put(
        source="runsynergy",
        dataset="trainings",
        item_key="calendar-link",
        payload=json.dumps(
            {
                "ics": _ics(runner),
                "mcp": mcp,
                "timezone": "Europe/Amsterdam",
                "window": f"{first}..{last}",
            }
        ).encode(),
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        write_records(
            conn,
            list(map_trainings(runtime.raw.load(stored.id))),
            source="runsynergy",
            raw_item_id=stored.id,
        )
    runsynergy_events.reconcile(runtime.engine, TODAY)
    (event,) = _events(runtime)
    assert event["kind"] == "group_training"


def test_two_rows_for_one_training_still_make_one_event(runtime) -> None:
    from vibesynergy.model import PlannedItem

    runsynergy.save_roles(runtime.engine, ["athlete"])
    rows = [
        PlannedItem(
            source_id=key,
            date=date(2026, 11, 17),
            kind="group_training",
            title="Groepstraining",
            sport="running",
            extra={
                "club": "Run group",
                "rol": "loper",
                "soort": "groep",
                "start": start,
                "via": via,
            },
        )
        for key, start, via in (
            ("rs-1@x", "19:00", None),
            ("mcp:run-group:9:2026-11-17", None, "mcp"),
        )
    ]
    stored = runtime.raw.put(
        source="runsynergy",
        dataset="trainings",
        item_key="calendar-link",
        payload=b"{}",
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        write_records(conn, rows, source="runsynergy", raw_item_id=stored.id)
    runsynergy_events.reconcile(runtime.engine, TODAY)
    assert len(_events(runtime)) == 1


def test_a_hand_made_event_on_that_date_is_linked_not_doubled(runtime) -> None:
    runsynergy.save_roles(runtime.engine, ["coach"])
    own = race_events.add(
        runtime.engine,
        {"name": "Training geven", "date": "2026-11-17", "kind": "coaching_session"},
        reason="mine",
        author="athlete",
    )["race"]
    _sync(runtime, _tuesday("2026-11-17"), _tuesday("2026-11-24"))
    events = _events(runtime)
    mine = next(e for e in events if e["id"] == own["id"])
    assert mine["name"] == "Training geven"  # never converted
    assert mine["origin"] == "own"  # he made it (#424 d1); shown as RunSynergy's while linked
    assert race_events.public(mine)["origin"] == "runsynergy"
    assert mine["session"] == {"sport": "run", "duration_min": 90}  # what he left empty
    assert race_events.public(mine)["runsynergy"] == {"role": "coach"}
    # The other Tuesday is its own event; no second event on the 17th.
    on_17 = [e for e in events if e["date"] == date(2026, 11, 17) and not e["repeat"]]
    assert [e["id"] for e in on_17] == [own["id"]]
    series = [e for e in events if e["repeat"]]
    for s in series:
        assert "2026-11-17" in (s["repeat"]["exdates"] or []) or s["date"] > date(2026, 11, 17)
    # The next sync keeps it that way.
    _sync(runtime, _tuesday("2026-11-17"), _tuesday("2026-11-24"), _tuesday("2026-12-01"))
    on_17 = [
        r
        for r in race_events.listing(
            runtime.engine, since=date(2026, 11, 17), until=date(2026, 11, 17), today=TODAY
        )
    ]
    assert [e["id"] for e in on_17 if not e.get("occurrences")] == [own["id"]]
    assert all(o["date"] != "2026-11-17" for e in on_17 for o in e.get("occurrences") or [])


def test_the_plan_is_not_rebuilt(runtime) -> None:
    plan_id = _plan(runtime)
    other = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=date(2026, 11, 18),
        name="Duurloop 45'",
        sport="Run",
        description="- 45m Z2 HR",
        reason="r",
        author="athlete",
        slot="morning",
    )["session_id"]
    runsynergy.save_roles(runtime.engine, ["coach"])
    _sync(runtime, _tuesday("2026-11-17"))
    with runtime.engine.connect() as conn:
        ids = {
            r.id
            for r in conn.execute(
                select(plan_session.c.id).where(plan_session.c.plan_id == plan_id)
            )
        }
    assert other in ids and len(ids) == 2  # his session, and the training's workout


def test_a_training_geven_session_in_the_plan_takes_the_workout(runtime) -> None:
    _plan(runtime)
    moment = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=date(2026, 11, 17),
        name="Training geven Loopgroep Stad 1u15",
        sport="Run",
        description="Training geven.\n\n- 75m Z1 HR",
        reason="r",
        author="Claude",
        slot="evening",
    )["session_id"]
    with runtime.engine.begin() as conn:  # the builder's moment: a template session
        conn.execute(
            update(plan_session)
            .where(plan_session.c.id == moment)
            .values(workout={"template": "coaching", "steps": []})
        )
    runsynergy.save_roles(runtime.engine, ["coach"])
    _sync(runtime, _tuesday("2026-11-17"))
    (session,) = _sessions(runtime, date(2026, 11, 17))
    assert session["id"] == moment
    assert session["name"] == "Training geven Loopgroep Stad 90'"


def test_portal_saves_the_roles_and_brings_the_events_in(env, monkeypatch) -> None:
    from dataclasses import replace

    from fastapi.testclient import TestClient
    from test_runsynergy import TAILNET, WRITE

    from vibesynergy.core import timeutil
    from vibesynergy.core.config import load_settings
    from vibesynergy.portal.app import create_portal_app
    from vibesynergy.runtime import Runtime

    monkeypatch.setattr(timeutil, "today_in", lambda zone: TODAY)
    settings = replace(load_settings(), server={"public_url": f"https://{TAILNET}"})
    runtime = Runtime.open(settings)
    runtime.migrate()
    try:
        client = TestClient(create_portal_app(runtime), base_url=f"https://{TAILNET}:8447")
        assert client.get("/api/sources/runsynergy/roles").json()["data"]["chosen"] is False
        _put(runtime, _ics(_tuesday("2026-11-17")), TODAY)
        bad = client.post("/api/sources/runsynergy/roles", json={"roles": ["boss"]}, headers=WRITE)
        assert bad.status_code == 400
        saved = client.post(
            "/api/sources/runsynergy/roles", json={"roles": ["coach"]}, headers=WRITE
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["data"]["roles"] == ["coach"]
        assert saved.json()["data"]["done"]["added"] == 1
        listed = client.get("/api/races?past=true").json()["data"]
        items = listed["items"] if isinstance(listed, dict) else listed
        (event,) = [i for i in items if i["kind"] == "coaching_session"]
        assert event["runsynergy"] == {"role": "coach"}
        none = client.post("/api/sources/runsynergy/roles", json={"roles": []}, headers=WRITE)
        assert none.json()["data"]["done"]["removed"] == 1
    finally:
        runtime.close()


# -- the athlete's language (#273) --------------------------------------------------------


def test_the_workout_and_the_reason_follow_the_chosen_language(runtime) -> None:
    from vibesynergy.portal import prefs

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    _put(runtime, _ics(_tuesday("2026-11-17")), TODAY)
    runsynergy_events.reconcile(runtime.engine, TODAY, runtime.settings)
    (event,) = _events(runtime)
    (session,) = _sessions(runtime, date(2026, 11, 17))
    text = group_training.session_text(session)
    built, _how = group_training.build(_tuesday("2026-11-17"), language="en")
    assert group_training.same_text(text, built)
    assert "Coaching, " in text and "press Lap" in text
    assert "Training geven," not in text and "druk op Lap" not in text
    history = race_events.history(runtime.engine, event["id"])
    assert history[0]["reason"] == "Training from RunSynergy"
    # The event keeps its name: "Training geven" is how the plan recognises it.
    assert event["name"] == "Training geven Loopgroep Stad"


def test_english_texts_for_the_runner_and_the_placeholder() -> None:
    runner = group_training.build_runner(_tuesday("2026-11-17"), language="en")
    assert runner.startswith("Group training, ") and "Groepstraining," not in runner
    holder = group_training.placeholder("Coaching Run group", 90, language="en")
    assert "Warm up with the group" in holder and "Main set as in the group schedule" in holder
    assert "Inlopen" not in holder
    # Dutch stays exactly as it was.
    assert group_training.placeholder("Training geven", 90).startswith("Training geven, ")
    gone = runsynergy_events.REASON_GONE
    assert runsynergy_events.reason(gone, "nl") == "Training staat niet meer in RunSynergy"
    for name in (n for n in dir(runsynergy_events) if n.startswith("REASON_")):
        key = getattr(runsynergy_events, name)
        assert runsynergy_events.reason(key, "en") == key != runsynergy_events.reason(key, "nl")


# -- the link's own lists follow the plan (#789) ------------------------------------------------


def test_a_date_he_skipped_leaves_the_links_list(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    window = (date(2026, 11, 16), date(2026, 12, 6))
    assert [t["date"] for t in runsynergy.group_trainings(runtime.engine, *window)] == list(days)
    (series,) = _events(runtime)
    with runtime.engine.begin() as conn:
        conn.execute(
            update(calendar_item)
            .where(calendar_item.c.id == series["id"])
            .values(repeat={**series["repeat"], "exdates": ["2026-11-24"]})
        )
    listed = runsynergy.group_trainings(runtime.engine, *window)
    assert [t["date"] for t in listed] == ["2026-11-17", "2026-12-01"]
    # A date RunSynergy cancelled is the sync's own skip: the list still shows it as cancelled.
    _sync(runtime, *(_tuesday(d) for d in days), cancelled=("2026-12-01",))
    shown = {t["date"]: t["cancelled"] for t in runsynergy.group_trainings(runtime.engine, *window)}
    assert shown["2026-12-01"] is True


def test_a_deleted_event_leaves_the_links_list(runtime) -> None:
    runsynergy.save_roles(runtime.engine, ["coach"])
    _sync(runtime, _tuesday("2026-11-17"))
    window = (date(2026, 11, 16), date(2026, 11, 30))
    assert len(runsynergy.group_trainings(runtime.engine, *window)) == 1
    (event,) = _events(runtime)
    with runtime.engine.begin() as conn:
        conn.execute(
            update(calendar_item)
            .where(calendar_item.c.id == event["id"])
            .values(deleted_at=utc_now())
        )
    assert runsynergy.group_trainings(runtime.engine, *window) == []


def test_undoing_a_note_on_one_date_keeps_the_training_in_the_list(runtime) -> None:
    _plan(runtime)
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24", "2026-12-01")
    _sync(runtime, *(_tuesday(d) for d in days))
    (series,) = _events(runtime)
    done = race_events.change(
        runtime.engine,
        f"{series['id']}@2026-11-24",
        {"notes": "Bring lights"},
        reason="note",
        author="athlete",
        scope="one",
    )
    race_events.revert(runtime.engine, done["audit_id"], reason="undo", author="athlete")
    listed = runsynergy.group_trainings(runtime.engine, date(2026, 11, 16), date(2026, 12, 6))
    assert [t["date"] for t in listed] == list(days)


def test_an_old_deleted_series_still_keeps_new_trainings_out_of_the_list(runtime) -> None:
    runsynergy.save_roles(runtime.engine, ["coach"])
    days = ("2026-11-17", "2026-11-24")
    _sync(runtime, *(_tuesday(d) for d in days))
    (series,) = _events(runtime)
    with runtime.engine.begin() as conn:
        conn.execute(
            update(calendar_item)
            .where(calendar_item.c.id == series["id"])
            .values(deleted_at=utc_now(), date=date(2025, 9, 2))  # started over 400 days ago
        )
    window = (date(2026, 11, 16), date(2026, 11, 30))
    assert runsynergy.group_trainings(runtime.engine, *window) == []
