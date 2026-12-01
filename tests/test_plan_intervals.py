"""A plan that lived in intervals.icu, copied once into VibeSynergy (``plan import``, and the
races with ``plan import-races``), is VibeSynergy's plan from then on (#111): pushed Garmin
copies fold in, the rest is not in the plan, weekly notes and targets reach the week, races
stay one per day. intervals.icu is never read as the plan again."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

from test_mcp_today import call
from tests_helpers import adopt_icu_plan

from vibesynergy.core.timeutil import Window
from vibesynergy.derive import unify
from vibesynergy.model import Activity, PlannedItem
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.query import dashboard, plan, races
from vibesynergy.sources.intervals_icu.mappers import map_events

SATURDAY = date(2026, 10, 31)
MONDAY = date(2026, 11, 2)


def _event(eid: int, day: str, category: str, name: str, **extra) -> dict:
    return {
        "id": eid,
        "category": category,
        "start_date_local": f"{day}T00:00:00",
        "name": name,
        "updated": "2026-10-30T20:08:13.000Z",
        **extra,
    }


EVENTS = [
    _event(
        1,
        "2026-10-31",
        "WORKOUT",
        "Duurrit Z2 60'",
        type="Ride",
        external_id="race27:2026-10-31:ride",
        moving_time=3600,
    ),
    _event(
        2,
        "2026-11-01",
        "WORKOUT",
        "Duurloop Z2 60'",
        type="Run",
        external_id="race27:2026-11-01:run",
        moving_time=3600,
    ),
    _event(
        3,
        "2026-11-02",
        "WORKOUT",
        "Lange rit Z2 1u45",
        type="Ride",
        external_id="race27:2026-11-02:ride",
        moving_time=6300,
    ),
    _event(
        4,
        "2026-11-02",
        "WORKOUT",
        "Brickloop Z2 10'",
        type="Run",
        external_id="race27:2026-11-02:brick-run",
        moving_time=600,
    ),
    _event(
        5,
        "2026-11-02",
        "NOTE",
        "Wk 1 · Instap",
        external_id="race27:week:01",
        for_week=True,
        description="Rustig instappen.",
    ),
    _event(
        6,
        "2026-11-02",
        "TARGET",
        "Fiets 3u15",
        type="Ride",
        external_id="race27:target:01:ride",
        for_week=True,
        time_target=11700,
    ),
    _event(
        7,
        "2026-11-02",
        "TARGET",
        "Loop 2u45",
        type="Run",
        external_id="race27:target:01:run",
        for_week=True,
        time_target=9900,
    ),
    _event(8, "2027-07-03", "RACE_A", "EXAMPLE Triathlon", type="Other", external_id="r:a"),
    _event(9, "2026-12-20", "RACE_C", "WINTER TRAIL", type="Run", external_id="r:c"),
]


FOREIGN = "2026-10-31 Threshold Intervals"  # a Garmin workout that is not VibeSynergy's


def _seed(runtime) -> None:
    runtime.raw.put(
        source="intervals_icu",
        dataset="events",
        item_key="calendar",
        payload=json.dumps(EVENTS).encode(),
        content_type="application/json",
    )
    raw_id = next(runtime.raw.current_ids("intervals_icu", "events"))
    stored = runtime.raw.put(
        source="garmin",
        dataset="scheduled_workouts",
        item_key="2026-11",
        payload=b"{}",
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        write_records(
            conn,
            list(map_events(runtime.raw.load(raw_id))),
            source="intervals_icu",
            raw_item_id=raw_id,
        )
        write_records(
            conn,
            [
                # Before the intervals.icu plan starts Garmin is still the plan.
                PlannedItem("workout:old", date(2026, 10, 29), "workout", "Old", sport="running"),
                # The copy intervals.icu pushed, and one that came from elsewhere.
                PlannedItem("workout:copy", SATURDAY, "workout", "Duurrit Z2 60'", sport="cycling"),
                PlannedItem(
                    "workout:foreign",
                    SATURDAY,
                    "workout",
                    "2026-10-31 Threshold Intervals",
                    sport="cycling",
                ),
                PlannedItem(
                    "workout:brick",
                    MONDAY,
                    "workout",
                    "Brick 2026-11-02 105+10 (race27)",
                    sport="multi_sport",
                ),
                # VibeSynergy's own brick: "ride + run", no plan tag in the name.
                PlannedItem(
                    "workout:vbrick",
                    MONDAY,
                    "workout",
                    "🚴🏃 Lange rit Z2 1u45 + Brickloop Z2 10'",
                    sport="multi_sport",
                ),
                PlannedItem(
                    "event:example",
                    date(2027, 7, 3),
                    "event",
                    title="Example triathlon 2027",
                    is_race=True,
                    primary=True,
                ),
                Activity(
                    "ride-sat",
                    datetime(2026, 10, 31, 9, tzinfo=UTC),
                    SATURDAY,
                    "cycling",
                    name="Rit",
                    moving_s=3500.0,
                ),
                Activity(
                    "ride-mon",
                    datetime(2026, 11, 2, 9, tzinfo=UTC),
                    MONDAY,
                    "cycling",
                    name="Lange rit",
                    moving_s=6000.0,
                ),
            ],
            source="garmin",
            raw_item_id=stored.id,
        )
    adopt_icu_plan(runtime.engine)  # the plan is VibeSynergy's (#111)
    races.adopt(runtime.engine)  # and so are the races
    unify.rebuild(runtime.engine)


def _sessions(out: dict) -> list[dict]:
    return [i for i in out["items"] if i["kind"] in plan.TRAINING_KINDS]


RIDE_SAT, RUN_SUN = "race27:2026-10-31:ride", "race27:2026-11-01:run"
RIDE_MON, BRICK_MON = "race27:2026-11-02:ride", "race27:2026-11-02:brick-run"


def test_pushed_copy_is_one_plan_item_and_foreign_is_not_shown(runtime) -> None:
    _seed(runtime)
    out = plan.plan(runtime.engine, Window(SATURDAY, SATURDAY), SATURDAY)
    (today,) = out["today"]
    assert today["source"] == "vibesynergy"
    assert today["title"] == "Duurrit Z2 60'"
    assert today["sport"] == "cycling"
    assert today["in_plan"] is True
    assert today["ownership"] == "vibesynergy_plan"
    assert today["session_id"] == RIDE_SAT
    assert today["extra"]["icu_id"] == "1"  # its copy in intervals.icu
    assert [(c["source_id"], c["match"]) for c in today["garmin_copies"]] == [
        ("workout:copy", "name")
    ]
    assert today["status"] == "done"
    assert [i["source_id"] for i in _sessions(out)] == [RIDE_SAT]
    # Not VibeSynergy's (#153): in no list of the result.
    assert "not_in_plan" not in out
    assert FOREIGN not in json.dumps(out, default=str)
    assert out["plan_source"] == "vibesynergy"
    assert out["plan_start"] == "2026-10-31"


def test_brick_copy_with_the_plan_tag_folds_in(runtime) -> None:
    _seed(runtime)
    out = plan.plan(runtime.engine, Window(MONDAY, MONDAY), MONDAY)
    copies = [
        c for i in out["items"] if i["source_id"] in (RIDE_MON, BRICK_MON)
        for c in i.get("garmin_copies") or []
    ]  # fmt: skip
    assert sorted((c["source_id"], c["match"]) for c in copies) == [
        ("workout:brick", "plan_tag"),
        ("workout:vbrick", "brick"),
    ]
    assert "not_in_plan" not in out


def test_adherence_counts_the_plan(runtime) -> None:
    _seed(runtime)
    out = plan.plan(runtime.engine, Window(date(2026, 10, 26), date(2026, 11, 8)), MONDAY)
    status = {i["source_id"]: i["status"] for i in _sessions(out)}
    assert status["workout:old"] == "missed"  # Garmin, before the plan started
    assert status[RIDE_SAT] == "done"
    assert status[RUN_SUN] == "missed"
    assert status[RIDE_MON] == "done"
    assert status[BRICK_MON] == "today"
    assert out["adherence"] == {
        "planned": 4,
        "done": 2,
        "changed": 0,
        "missed": 2,
    }


def test_week_has_the_note_and_targets(runtime, monkeypatch) -> None:
    _seed(runtime)
    out = plan.plan(runtime.engine, plan.calendar_week_window(MONDAY), MONDAY)
    (week,) = out["weeks"]
    assert week["start"] == "2026-11-02"
    assert week["note"]["title"] == "Wk 1 · Instap"
    assert week["note"]["text"] == "Rustig instappen."
    targets = {t["sport"]: t for t in week["targets"]}
    assert targets["cycling"]["time_s"] == 11700
    assert targets["cycling"]["done_s"] == 6000
    assert targets["running"]["done_s"] == 0
    assert week["time_s"] == 21600

    board = dashboard.dashboard(
        runtime.engine,
        MONDAY,
        timezone=runtime.settings.timezone,
        athlete=runtime.settings.athlete,
        sources=[],
    )
    assert board["week"]["compare"] == "plan"
    assert board["week"]["basis"] == "targets"
    assert board["week"]["target"]["moving_s"] == 21600
    assert {t["sport"]: t["planned_s"] for t in board["week"]["targets"]} == {
        "cycling": 11700,
        "running": 9900,
    }
    assert board["week"]["note"]["title"] == "Wk 1 · Instap"
    assert sorted(i["title"] for i in board["plan"]["today"]) == [
        "Brickloop Z2 10'",
        "Lange rit Z2 1u45",
    ]

    monkeypatch.setattr("vibesynergy.mcp.server.today_in", lambda tz: MONDAY)
    week_tool = call(runtime, "vibesynergy_week")["data"]
    assert week_tool["plan_source"] == "vibesynergy"
    assert week_tool["note"]["title"] == "Wk 1 · Instap"
    assert {t["sport"] for t in week_tool["targets"]} == {"cycling", "running"}
    assert {i["id"] for i in week_tool["items"]} == {
        f"vibesynergy:{RIDE_MON}",
        f"vibesynergy:{BRICK_MON}",
    }
    today_tool = call(runtime, "vibesynergy_today")["data"]
    assert [i["id"] for i in today_tool["today"]] == [i["id"] for i in week_tool["items"]]
    assert "not_in_plan" not in today_tool


def test_a_foreign_garmin_workout_shows_nowhere(runtime, monkeypatch) -> None:
    """A Garmin workout on a plan day that is not VibeSynergy's own (Garmin Coach's
    "Drempel", one added by hand) is not in the start page, the day view, the planning
    page, the MCP tools, the horizon guard or the AI coach's context (#153). VibeSynergy's
    own Garmin copy still folds in."""
    from fastapi.testclient import TestClient

    from vibesynergy.coach_runner import context
    from vibesynergy.portal.app import create_portal_app
    from vibesynergy.query import horizon, training_plan

    _seed(runtime)
    monkeypatch.setattr("vibesynergy.mcp.server.today_in", lambda tz: SATURDAY)
    today_tool = call(runtime, "vibesynergy_today")["data"]
    assert today_tool["planned_today"]["id"] == f"vibesynergy:{RIDE_SAT}"
    plan_tool = call(runtime, "vibesynergy_plan", period="this_week")["data"]
    assert [i["title"] for i in plan_tool["today"]] == ["Duurrit Z2 60'"]
    assert [c["source_id"] for c in plan_tool["today"][0]["garmin_copies"]] == ["workout:copy"]
    week_tool = call(runtime, "vibesynergy_week")["data"]
    board = dashboard.dashboard(
        runtime.engine,
        SATURDAY,
        timezone=runtime.settings.timezone,
        athlete=runtime.settings.athlete,
        sources=[],
    )
    assert [i["source"] for i in board["plan"]["today"]] == ["vibesynergy"]
    guard = horizon.status(runtime.engine, SATURDAY, 6)
    overview = training_plan.overview(runtime.engine, SATURDAY)
    preloaded = {
        task: context.preload(runtime, task, SATURDAY)["text"] for task in ("morning", "weekly")
    }
    for name, found in {
        "vibesynergy_today": today_tool,
        "vibesynergy_plan": plan_tool,
        "vibesynergy_week": week_tool,
        "dashboard": board,
        "horizon": guard,
        "planning": overview,
        "coach context": preloaded,
    }.items():
        text = json.dumps(found, default=str, ensure_ascii=False)
        assert FOREIGN not in text, name
        assert "not_in_plan" not in text, name
    # The portal's day reply (the day view on the start page) has no such list either.
    portal = TestClient(create_portal_app(runtime), base_url="http://localhost")
    reply = portal.get("/api/today", params={"date": str(SATURDAY)})
    assert reply.status_code == 200
    assert reply.json()["data"]["plan"]  # the plan workout is there
    assert FOREIGN not in reply.text and "not_in_plan" not in reply.text
    # The synced row itself stays (nothing is deleted).
    with runtime.engine.connect() as conn:
        from sqlalchemy import select

        from vibesynergy.store.schema import planned_item

        kept = conn.execute(
            select(planned_item.c.title).where(planned_item.c.source_id == "workout:foreign")
        ).scalar_one()
    assert kept == FOREIGN


def test_races_stay_one_per_day(runtime) -> None:
    _seed(runtime)
    out = plan.plan(runtime.engine, Window(SATURDAY, SATURDAY), SATURDAY)
    found = [(r["date"], r["source"], r["priority"], r["priority_origin"]) for r in out["races"]]
    # The Garmin race and the intervals.icu race on 3-7 became one VibeSynergy race.
    assert found == [
        ("2026-12-20", "vibesynergy", "C", "saved"),
        ("2027-07-03", "vibesynergy", "A", "saved"),
    ]
    race = out["races"][1]
    assert race["intervals_id"] == "8"
    assert out["next_race"]["is_primary"] is True  # the next A race (#120)
    assert out["next_race"]["name"] == "Example triathlon 2027"
    assert [s["name"] for s in out["supporting"]] == ["WINTER TRAIL"]
    phase = plan.race_phase(runtime.engine, SATURDAY)
    assert phase["next_race"]["name"] == "Example triathlon 2027"
    # A window that holds a race formats it once for items and once for the race list.
    wide = plan.plan(runtime.engine, Window(SATURDAY, date(2027, 7, 31)), SATURDAY)
    events = [i for i in wide["items"] if i["kind"] == "event"]
    assert [i["source"] for i in events] == ["vibesynergy", "vibesynergy"]
    # Garmin's copy of the race folds into it; it is no second race.
    assert events[1]["extra"]["garmin"]["source_id"] == "event:example"
    assert wide["races"][0]["days_away"] == 50
    listed = plan.calendar_races(runtime.engine, SATURDAY)
    assert [(r["source"], r["editable"]) for r in listed] == [
        ("vibesynergy", True),
        ("vibesynergy", True),
    ]


def test_no_intervals_plan_keeps_garmin(runtime) -> None:
    stored = runtime.raw.put(
        source="garmin",
        dataset="scheduled_workouts",
        item_key="2026-11",
        payload=b"{}",
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        write_records(
            conn,
            [PlannedItem("workout:x", SATURDAY, "workout", "Easy", sport="running")],
            source="garmin",
            raw_item_id=stored.id,
        )
    out = plan.plan(runtime.engine, Window(SATURDAY, SATURDAY), SATURDAY)
    assert [i["source_id"] for i in out["today"]] == ["workout:x"]
    assert "not_in_plan" not in out
    assert out["plan_source"] == "garmin"
    assert out["weeks"] == []


def test_training_plan_overview(runtime) -> None:
    from vibesynergy.query import training_plan

    _seed(runtime)
    out = training_plan.overview(runtime.engine, MONDAY)
    (week,) = out["weeks"]
    assert week["number"] == 1
    assert week["phase"] == "Instap"
    assert week["when"] == "current"
    assert out["current_week"] == "2026-11-02"
    assert {g["sport"]: g["done_s"] for g in week["targets"]} == {"cycling": 6000, "running": 0}
    assert out["phases"] == [
        {"phase": "Instap", "start": "2026-11-02", "end": "2026-11-08", "weeks": [1]}
    ]
    assert [r["title"] for r in out["races"]] == ["WINTER TRAIL", "Example triathlon 2027"]
    assert sorted(i["id"] for i in out["upcoming"]["items"]) == [
        f"vibesynergy:{BRICK_MON}",
        f"vibesynergy:{RIDE_MON}",
    ]


def test_week_titles_parse() -> None:
    from vibesynergy.query.training_plan import parse_title

    assert parse_title("Wk 31 · Herstel · herstelweek · ~8u") == {
        "number": 31,
        "phase": "Herstel",
        "kind": "recovery",
        "hours_label": "~8u",
    }
    assert parse_title("Wk 7 · Base 1 · raceweek · ~6u")["kind"] == "race"
    assert parse_title("Wk 34 · Taper · taperweek · ~10u")["kind"] == "taper"
    assert parse_title(None) == {"number": None, "phase": None, "kind": None, "hours_label": None}


def test_vibesynergy_emoji_copy_matches_its_plan_workout_by_name() -> None:
    """VibeSynergy's emoji-named Garmin copy belongs to the plan workout."""
    from vibesynergy.query.plan import _name_key

    assert _name_key("🏋️ Kracht AA 40'") == _name_key("Kracht AA 40'")
    assert _name_key("🧘 Pilates 60'") == _name_key("pilates  60'")
