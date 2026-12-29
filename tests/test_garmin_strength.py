"""Strength and pilates reach Garmin with exercise steps."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from tests_helpers import adopt_icu_plan

from vibesynergy.model import PlannedItem
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.query import garmin_strength as gs
from vibesynergy.query import horizon, icu_plan
from vibesynergy.sources.garmin import calendar_read
from vibesynergy.sources.intervals_icu.mappers import map_events
from vibesynergy.store.schema import garmin_strength_delivery

TODAY = date(2026, 11, 2)
DAY = date(2026, 11, 3)
BLOCK = """Anatomische adaptatie: licht gewicht, techniek eerst.
1. Goblet squat

[garmin]
warmup time=5m "Warming-up: 5' rustig fietsen"
SQUAT/GOBLET_SQUAT sets=2 reps=15 rest=75s "Goblet squat"
DEAD_BUG sets=2 reps=10 rest=45s "Dead bug"
PLANK/SIDE_PLANK sets=3 time=30s side=both rest=30s "Zijplank"

- 40m free"""
EVENT = {
    "id": 3001,
    "category": "WORKOUT",
    "type": "WeightTraining",
    "start_date_local": "2026-11-03T00:00:00",
    "name": "Kracht AA 40'",
    "description": BLOCK,
    "updated": "2026-10-30T08:15:00.000Z",
}


def test_block_becomes_garmin_steps_with_timed_holds_and_both_sides() -> None:
    block = gs.parse_block(BLOCK)
    assert block is not None
    workout = gs.build_workout("Kracht AA 40'", BLOCK, block)
    assert workout["sportType"]["sportTypeKey"] == "strength_training"
    assert workout["description"] == "Anatomische adaptatie: licht gewicht, techniek eerst."
    steps = workout["workoutSegments"][0]["workoutSteps"]
    assert steps[0]["stepType"]["stepTypeKey"] == "warmup"
    assert steps[0]["endConditionValue"] == 300
    # Herstel until the lap button after the warm-up and between stations.
    lap = steps[1]
    assert lap["stepType"]["stepTypeKey"] == "rest"
    assert lap["endCondition"]["conditionTypeKey"] == "lap.button" and "description" not in lap
    kinds = [
        s["type"] if s["type"] == "RepeatGroupDTO" else s["stepType"]["stepTypeKey"] for s in steps
    ]
    # Each exercise is one repeat; before a new station Garmin skips its last rest, and one
    # Herstel until lap names the minimum (#57).
    assert kinds == [
        "warmup", "rest", "RepeatGroupDTO", "rest", "RepeatGroupDTO", "rest",
        "RepeatGroupDTO",
    ]  # fmt: skip
    squat = steps[2]
    assert squat["numberOfIterations"] == 2 and squat["skipLastRestStep"] is True
    work, rest = squat["workoutSteps"]
    assert (work["category"], work["exerciseName"]) == ("SQUAT", "GOBLET_SQUAT")
    assert work["endCondition"]["conditionTypeKey"] == "reps" and work["endConditionValue"] == 15
    assert rest["endConditionValue"] == 75
    assert steps[3]["endCondition"]["conditionTypeKey"] == "lap.button"
    assert steps[3]["description"] == "Herstel minstens 1:15 min, dan Lap"
    assert steps[5]["description"] == "Herstel minstens 45s, dan Lap"
    # A bare name resolves to its one category.
    assert steps[4]["workoutSteps"][0]["category"] == "HIP_STABILITY"
    # The last exercise: three sets, the last rest skipped because the workout ends.
    plank = steps[6]
    assert plank["numberOfIterations"] == 3 and plank["skipLastRestStep"] is True
    left, right, plank_rest = plank["workoutSteps"]
    assert left["endCondition"]["conditionTypeKey"] == "time" and left["endConditionValue"] == 30
    assert (left["description"], right["description"]) == ("Zijplank, links", "Zijplank, rechts")
    assert plank_rest["endConditionValue"] == 30
    orders = [steps[0]["stepOrder"], squat["stepOrder"], work["stepOrder"], rest["stepOrder"]]
    assert orders == [1, 3, 4, 5]


def test_sets_rest_with_garmins_rest_step_and_name_every_set_exercise() -> None:
    """#715: the watch showed "Go" as the next step when a set's rest was a "recovery" step.
    Garmin Connect (and python-garminconnect's strength builder) uses the "rest" step type."""
    text = """Kracht.

[garmin]
DEADLIFT/ROMANIAN_DEADLIFT sets=2 reps=8 rest=120s weight=60kg
SQUAT/GOBLET_SQUAT sets=2 reps=10 rest=60s
"""
    block = gs.parse_block(text)
    assert block is not None
    steps = gs.build_workout("Kracht", text, block)["workoutSegments"][0]["workoutSteps"]

    def walk(items):
        for item in items:
            yield item
            yield from walk(item.get("workoutSteps", []))

    kinds = {s["stepType"]["stepTypeKey"] for s in walk(steps)}
    assert "recovery" not in kinds and "rest" in kinds
    for item in walk(steps):
        if item["stepType"]["stepTypeKey"] == "interval":
            assert item["category"] and item["exerciseName"]
    assert steps[0]["workoutSteps"][1]["stepType"] == {"stepTypeId": 5, "stepTypeKey": "rest"}


def test_mobility_has_rest_steps_and_none_after_the_last_exercise() -> None:
    text = (
        'Mob.\n\n[garmin]\nsport mobility\ntimed time=30s rest=10s "Heupen"\n'
        'timed time=30s rest=10s "Kuiten"\n'
    )
    block = gs.parse_block(text)
    assert block is not None
    steps = gs.build_workout("Mob", text, block)["workoutSegments"][0]["workoutSteps"]
    assert [s["stepType"]["stepTypeKey"] for s in steps] == ["interval", "rest", "interval"]


def test_one_station_keeps_its_rests_and_a_station_change_has_one_pause() -> None:
    text = """Kracht.

[garmin]
SQUAT/BARBELL_BACK_SQUAT sets=1 reps=5 rest=90s weight=40kg "Opwarmset"
SQUAT/BARBELL_BACK_SQUAT sets=3 reps=6 rest=180s weight=65kg "Back squat"
ROW/INVERTED_ROW sets=1 reps=8 "Inverted row"
"""
    block = gs.parse_block(text)
    assert block is not None
    steps = gs.build_workout("Kracht", text, block)["workoutSegments"][0]["workoutSteps"]
    kinds = [
        s["type"] if s["type"] == "RepeatGroupDTO" else s["stepType"]["stepTypeKey"] for s in steps
    ]
    # Warm-up set and its rest (same station), the work sets with their last rest skipped,
    # one pause until lap, and the last exercise without rest.
    assert kinds == ["interval", "rest", "RepeatGroupDTO", "rest", "interval"]
    assert steps[1]["endConditionValue"] == 90
    assert steps[2]["numberOfIterations"] == 3 and steps[2]["skipLastRestStep"] is True
    assert steps[3]["description"] == "Herstel minstens 3 min, dan Lap"
    assert "endConditionValue" not in steps[3]
    assert "skipLastRestStep" not in gs._repeat(2, [])


@pytest.mark.parametrize("line", ['pilates "Pilatesles"', 'pilates time=60m "Pilatesles"'])
def test_pilates_is_an_open_garmin_pilates_session(line: str) -> None:
    block = gs.parse_block(f"Pilatesles.\n\n[garmin]\n{line}")
    assert block is not None
    workout = gs.build_workout("Pilates 60'", "Pilatesles.", block)
    assert workout["sportType"] == {"sportTypeId": 8, "sportTypeKey": "pilates"}
    (step,) = workout["workoutSegments"][0]["workoutSteps"]
    assert step["endCondition"]["conditionTypeKey"] == "lap.button"
    assert "endConditionValue" not in step and step["description"] == "Pilatesles"


def test_no_marker_is_not_a_block() -> None:
    assert gs.parse_block("Pilatesles.\n\n- 60m free") is None


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("FOO_BAR reps=3", "not in Garmin's exercise library"),
        ("PLANK time=30s", "more than one category"),
        ("SQUAT/GOBLET_SQUAT sets=2", "either reps"),
        ("SQUAT/GOBLET_SQUAT reps=10 tempo=3", "unknown tempo"),
        ("SQUAT/GOBLET_SQUAT reps=0", "at least 1"),
        ("PLANK/PLANK time=fast", "not a duration"),
        ("warmup", "give the warmup a time"),
        ("SQUAT/GOBLET_SQUAT reps=10 weight=16", "not a weight"),
        ("SQUAT/GOBLET_SQUAT reps=10 weight=-5kg", "not a weight"),
        ("SQUAT/GOBLET_SQUAT reps=10 weight=0kg", "not a weight"),
    ],
)
def test_invalid_lines_are_refused(line: str, message: str) -> None:
    with pytest.raises(gs.BlockError, match=message):
        gs.parse_block(f"[garmin]\n{line}")


def test_plan_write_refuses_an_invalid_block_before_calling_intervals(runtime) -> None:
    class Client:
        def create_event(self, body):  # pragma: no cover - must not be reached
            raise AssertionError("intervals.icu was called")

    with pytest.raises(icu_plan.IcuWriteError, match="Garmin"):
        icu_plan.create_event(
            runtime.engine,
            Client(),  # type: ignore[arg-type]
            reason="Kracht",
            category="WORKOUT",
            start_date=DAY,
            name="Kracht",
            sport="WeightTraining",
            description="[garmin]\nNOT_AN_EXERCISE reps=5",
            author="VibeSynergy",
            mirror_run="run-1",
        )


class Garmin:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.next = 500
        self.on_calendar: dict[int, str] = {}  # scheduled id -> day, as Garmin holds it

    def upload_workout(self, workout):
        self.calls.append(("upload", workout["workoutName"]))
        self.next += 1
        return {"workoutId": self.next}

    def schedule_workout(self, workout_id, day):
        self.calls.append(("schedule", workout_id, day))
        self.on_calendar[workout_id + 10_000] = day
        return {"workoutScheduleId": workout_id + 10_000}

    def unschedule_workout(self, scheduled_id):
        self.calls.append(("unschedule", scheduled_id))
        self.on_calendar.pop(scheduled_id, None)

    def get_scheduled_workouts(self, year, month):
        """A fresh read of one month: what is scheduled, next to an activity."""
        self.calls.append(("read", year, month))
        prefix = f"{year:04d}-{month:02d}"
        items = [{"itemType": "activity", "id": 1, "date": f"{prefix}-01"}]
        items += [
            {"itemType": "workout", "id": ident, "date": day}
            for ident, day in self.on_calendar.items()
            if day.startswith(prefix)
        ]
        return {"calendarItems": items}

    def delete_workout(self, workout_id):
        self.calls.append(("delete", workout_id))


def _event(runtime, event: dict) -> None:
    stored = runtime.raw.put(
        source="intervals_icu",
        dataset="events",
        item_key="calendar",
        payload=json.dumps([event]).encode(),
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        write_records(
            conn,
            list(map_events(runtime.raw.load(stored.id))),
            source="intervals_icu",
            raw_item_id=stored.id,
        )
    adopt_icu_plan(runtime.engine)  # the plan is VibeSynergy's (#111)


def _garmin_copy(runtime, scheduled_id: int, title: str, workout_id: int) -> None:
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
            [
                PlannedItem(
                    f"workout:{scheduled_id}",
                    DAY,
                    "workout",
                    title=title,
                    sport="strength_training",
                    extra={"workoutId": workout_id},
                )
            ],
            source="garmin",
            raw_item_id=stored.id,
        )


def _delivery(runtime) -> dict:
    with runtime.engine.connect() as conn:
        return dict(conn.execute(select(garmin_strength_delivery)).mappings().one())


def test_delivers_once_and_replaces_only_its_own_workout(runtime) -> None:
    _event(runtime, EVENT)
    _garmin_copy(runtime, 901, "Eigen sessie", 78)  # the athlete's own: stays
    api = Garmin()
    first = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert first == {"delivered": 1, "withdrawn": 0, "errors": 0}
    assert api.calls == [("upload", "⚡ Kracht AA 40'"), ("schedule", 501, "2026-11-03")]
    _garmin_copy(runtime, 10501, "Kracht AA 40'", 501)  # ours, as the calendar sync sees it
    row = _delivery(runtime)
    assert (row["state"], row["workout_id"], row["scheduled_id"]) == ("delivered", 501, 10501)

    # Nothing changed: no Garmin login at all.
    def no_login():
        raise AssertionError("logged in to Garmin without a reason")

    assert gs.reconcile(runtime.engine, no_login, TODAY)["delivered"] == 0

    # An edit in intervals.icu replaces ours.
    _event(runtime, {**EVENT, "description": BLOCK.replace("reps=15", "reps=20")})
    api.calls.clear()
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert api.calls[:2] == [("unschedule", 10501), ("delete", 501)]
    assert api.calls[2] == ("upload", "⚡ Kracht AA 40'")

    # The block removed while the session stays (#445): ours stays on the watch until the
    # session has valid content again, and the ledger says why. Never withdrawn silently.
    _event(runtime, {**EVENT, "description": "Anatomische adaptatie.\n\n- 40m free"})
    api.calls.clear()
    result = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert (result["withdrawn"], result["kept"]) == (0, 1)
    assert api.calls == []
    row = _delivery(runtime)
    assert (row["state"], row["scheduled_id"]) == ("no_steps", 10502)
    assert row["last_error"] == gs.NO_BLOCK

    # Valid again: the kept copy is replaced by the new one.
    _event(runtime, {**EVENT, "description": BLOCK})
    api.calls.clear()
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert api.calls[:2] == [("unschedule", 10502), ("delete", 502)]
    assert _delivery(runtime)["state"] == "delivered"

    # The session leaves the plan (no longer a strength session): ours comes off.
    _event(runtime, {**EVENT, "type": "Walk", "description": "Wandelen.\n\n- 40m free"})
    api.calls.clear()
    result = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert result["withdrawn"] == 1
    assert api.calls == [("unschedule", 10503), ("delete", 503)]
    assert _delivery(runtime)["state"] == "withdrawn"


def _synced(runtime, at) -> None:
    from vibesynergy.store.schema import dataset_state

    with runtime.engine.begin() as conn:
        conn.execute(dataset_state.delete())
        conn.execute(
            dataset_state.insert().values(
                source="garmin",
                dataset="scheduled_workouts",
                last_success_at=at,
                cursor=calendar_read.stamp(at, TODAY, DAY, []),
            )
        )


def test_an_athletes_own_workout_with_the_same_name_is_never_touched(runtime) -> None:
    """#302: a name and a day are no proof of origin. Only ledger items change."""
    from datetime import UTC, datetime, timedelta

    _event(runtime, EVENT)
    # The athlete's own workout (or an older copy from elsewhere): same name, same day.
    _garmin_copy(runtime, 900, "Kracht AA 40'", 77)
    api = Garmin()

    def touched_theirs() -> list[tuple]:
        return [c for c in api.calls if c[0] in ("unschedule", "delete") and c[1] in (900, 77)]

    # Delivery: ours goes out next to it; theirs is named, not removed.
    first = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert first["delivered"] == 1
    assert first["possible_copies"] == [{"date": "2026-11-03", "title": "Kracht AA 40'"}]
    assert touched_theirs() == []
    _garmin_copy(runtime, 10501, "⚡ Kracht AA 40'", 501)  # ours, as the calendar sync sees it

    # Before a calendar sync has seen our delivery the guard waits; after it, it names theirs.
    assert horizon.status(runtime.engine, TODAY, 9, ())["duplicates"] == []
    _synced(runtime, datetime.now(UTC) + timedelta(hours=1))
    guard = horizon.status(runtime.engine, TODAY, 9, ())
    assert [d["date"] for d in guard["duplicates"]] == ["2026-11-03"]

    # Re-delivery after a plan change: ours is replaced (ledger ids), theirs stays.
    _event(runtime, {**EVENT, "description": BLOCK.replace("reps=15", "reps=20")})
    api.calls.clear()
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert api.calls[:2] == [("unschedule", 10501), ("delete", 501)]
    assert touched_theirs() == []

    # The session leaves the plan: ours is withdrawn, theirs stays.
    _event(runtime, {**EVENT, "type": "Walk", "description": "Wandelen.\n\n- 40m free"})
    api.calls.clear()
    result = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert result["withdrawn"] == 1
    assert api.calls == [("unschedule", 10502), ("delete", 502)]
    assert touched_theirs() == []
    assert "possible_copies" not in result  # nothing of ours on that day any more


def test_without_a_same_name_workout_the_guard_names_no_duplicate(runtime) -> None:
    from datetime import UTC, datetime, timedelta

    _event(runtime, EVENT)
    api = Garmin()
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    _garmin_copy(runtime, 10501, "⚡ Kracht AA 40'", 501)
    _synced(runtime, datetime.now(UTC) + timedelta(hours=1))
    assert horizon.status(runtime.engine, TODAY, 9, ())["duplicates"] == []


def test_a_failed_upload_is_recorded_and_retried(runtime) -> None:
    _event(runtime, EVENT)

    class Down(Garmin):
        def upload_workout(self, workout):
            raise RuntimeError("Garmin Connect unreachable")

    result = gs.reconcile(runtime.engine, Down, TODAY)
    assert result["errors"] == 1
    assert "unreachable" in _delivery(runtime)["last_error"]
    api = Garmin()
    assert gs.reconcile(runtime.engine, lambda: api, TODAY)["delivered"] == 1


def test_a_session_removed_in_garmin_is_put_back_after_the_next_calendar_sync(runtime) -> None:
    from datetime import UTC, datetime, timedelta

    from vibesynergy.store.schema import dataset_state

    _event(runtime, EVENT)
    api = Garmin()
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    delivered_at = _delivery(runtime)["updated_at"]

    def synced(at):
        with runtime.engine.begin() as conn:
            conn.execute(dataset_state.delete())
            conn.execute(
                dataset_state.insert().values(
                    source="garmin",
                    dataset="scheduled_workouts",
                    last_success_at=at,
                    cursor=calendar_read.stamp(at, TODAY, DAY, []),
                )
            )

    # A sync right after delivery may not have it yet: no action.
    synced(delivered_at + timedelta(minutes=1))
    api.calls.clear()
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert api.calls == []

    # The athlete removed it in Garmin; a later sync without it: delivered again, once a
    # fresh read of the month agrees (#323).
    api.on_calendar.clear()
    synced(datetime.now(UTC) + timedelta(hours=1))
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert ("upload", "⚡ Kracht AA 40'") in api.calls
    assert _delivery(runtime)["state"] == "delivered"

    # Listed by the next sync: left alone.
    _garmin_copy(runtime, _delivery(runtime)["scheduled_id"], "Kracht AA 40'", 502)
    synced(datetime.now(UTC) + timedelta(hours=2))
    api.calls.clear()
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert api.calls == []


def test_weight_fills_garmin_weight_field_per_set_and_bw_stays_empty() -> None:
    block = gs.parse_block(
        '[garmin]\nSQUAT/GOBLET_SQUAT sets=3 reps=15 weight=16kg rest=75s "Goblet squat"\n'
        'SQUAT/GOBLET_SQUAT reps=10 weight=27,5kg "Zwaarder"\n'
        "DEADLIFT/ROMANIAN_DEADLIFT reps=12 weight=35lb\n"
        "SQUAT/GOBLET_SQUAT reps=20 weight=bw"
    )
    steps = gs.build_workout("Kracht", None, block)["workoutSegments"][0]["workoutSteps"]
    first = steps[0]["workoutSteps"][0]
    assert steps[0]["numberOfIterations"] == 3
    assert (first["weightValue"], first["weightUnit"]["unitKey"]) == (16.0, "kilogram")
    # The two goblet squat lines are one station: no lap pause between them.
    assert steps[1]["weightValue"] == 27.5
    assert (steps[3]["weightValue"], steps[3]["weightUnit"]["unitKey"]) == (35.0, "pound")
    assert "weightValue" not in steps[5]


def test_a_block_without_weight_keeps_its_fingerprint() -> None:
    """Adding weight= must not redeliver every existing workout."""
    from vibesynergy.query import evidence

    block = gs.parse_block(BLOCK)
    old = evidence.digest(
        {
            "name": "Kracht",
            "date": "2026-11-05",
            "intro": gs.intro(BLOCK),
            "sport": block.sport,
            "steps": [
                # weight, and src= / weight=bw (#448), did not exist before
                {
                    k: v
                    for k, v in gs.asdict(step).items()
                    if k not in ("weight", "source", "bodyweight")
                }
                for step in block.steps
            ],
            "transitions": 5,  # bumped on purpose: Garmin "rest" step type (#715)
        }
    )
    assert gs.fingerprint("Kracht", date(2026, 11, 5), block, BLOCK) == old


def test_warm_up_and_work_sets_of_one_exercise_are_one_station() -> None:
    block = gs.parse_block(
        "[garmin]\nwarmup time=5m\n"
        'SQUAT/GOBLET_SQUAT reps=8 rest=45s "Opwarmset"\n'
        'SQUAT/GOBLET_SQUAT sets=3 reps=15 rest=75s "Goblet squat"\n'
        'DEADLIFT/ROMANIAN_DEADLIFT sets=2 reps=12 rest=75s "RDL"'
    )
    steps = gs.build_workout("Kracht", None, block)["workoutSegments"][0]["workoutSteps"]
    laps = [
        i
        for i, s in enumerate(steps)
        if s.get("endCondition", {}).get("conditionTypeKey") == "lap.button"
    ]
    # after the warm-up, then only before the RDL (not between the two goblet squat lines)
    assert (
        len(laps) == 2
        and steps[laps[1] + 1]["workoutSteps"][0]["exerciseName"] == "ROMANIAN_DEADLIFT"
    )


def _no_calendar(monkeypatch) -> None:
    monkeypatch.setattr(horizon.plan_q, "plan", lambda *a, **k: {"items": []})


def test_outdated_content_and_short_plan_are_reported(runtime, monkeypatch) -> None:
    from datetime import UTC, datetime, timedelta

    _no_calendar(monkeypatch)
    _event(runtime, EVENT)  # Kracht on 3-11, changed 30-10
    now = datetime(2026, 11, 2, 9, tzinfo=UTC)
    out = horizon.status(runtime.engine, TODAY, 9, now=now)
    # Not delivered yet, and the change is days old: outdated. Plan ends 3-11 of 2..10-11.
    assert [e["title"] for e in out["outdated"]] == ["⚡ Kracht AA 40'"]
    assert out["fill"] == {"planned_through": "2026-11-03", "behind": True}
    assert out["level"] == "warn"

    gs.reconcile(runtime.engine, Garmin, TODAY)
    assert horizon.status(runtime.engine, TODAY, 9, now=now)["outdated"] == []

    # Edited minutes ago: the delivery job still has time.
    fresh = "2026-11-02T08:50:00.000Z"
    _event(
        runtime,
        {**EVENT, "description": EVENT["description"].replace("15", "20"), "updated": fresh},
    )
    assert horizon.status(runtime.engine, TODAY, 9, now=now)["outdated"] == []
    later = now + timedelta(hours=2)
    assert len(horizon.status(runtime.engine, TODAY, 9, now=later)["outdated"]) == 1


def test_one_rest_day_at_the_end_is_not_behind(runtime, monkeypatch) -> None:

    _no_calendar(monkeypatch)
    _event(runtime, {**EVENT, "start_date_local": "2026-11-09T00:00:00"})
    # Window 2..10-11, last workout 9-11: one empty day is a rest day.
    fill = horizon.status(runtime.engine, date(2026, 11, 2), 9)["fill"]
    assert fill == {"planned_through": "2026-11-09", "behind": False}


def test_a_race_or_a_later_session_means_the_plan_goes_on(runtime, monkeypatch) -> None:
    from sqlalchemy import insert

    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.store.schema import calendar_item

    _no_calendar(monkeypatch)
    _event(runtime, EVENT)  # the last session is on 3-11
    start = date(2026, 11, 2)
    assert horizon.status(runtime.engine, start, 9)["fill"]["behind"] is True
    # Rest, a race, rest: the plan is filled.
    with runtime.engine.begin() as conn:
        conn.execute(
            insert(calendar_item).values(
                id="r1",
                subject_id=1,
                kind="race",
                date=date(2026, 11, 9),
                name="Race",
                links=[],
                origin="own",
                created_at=utc_now(),
                updated_at=utc_now(),
            )
        )
    fill = horizon.status(runtime.engine, start, 9)["fill"]
    assert fill == {"planned_through": "2026-11-09", "behind": False}
    # Seven days further there is nothing yet: a session after the window counts.
    assert horizon.status(runtime.engine, start, 14)["fill"]["behind"] is True
    _event(runtime, {**EVENT, "id": 2, "start_date_local": "2026-11-16T00:00:00"})
    fill = horizon.status(runtime.engine, start, 14)["fill"]
    assert fill == {"planned_through": "2026-11-16", "behind": False}
    # One session weeks later does not fill the coming days.
    with runtime.engine.begin() as conn:
        conn.execute(calendar_item.delete())
    assert horizon.status(runtime.engine, start, 9)["fill"]["behind"] is True


def test_a_plan_that_begins_later_is_not_behind(runtime, monkeypatch) -> None:
    """The athlete chose a later first week: nothing is behind before it, also with a session
    moved to today. A gap in a plan under way names the day it goes on."""
    from vibesynergy.query import plan_model

    _no_calendar(monkeypatch)
    today, first = date(2026, 11, 3), date(2026, 11, 23)
    plan_model.create_plan(
        runtime.engine,
        name="Later",
        start=first,
        end=date(2027, 2, 1),
        reason="t",
        author="portal",
    )
    for day in (today, first, date(2026, 11, 25)):
        plan_model.set_session(
            runtime.engine,
            session_id=None,
            day=day,
            name="Easy run",
            sport="Run",
            description="- 45m Z2 HR",
            reason="t",
            author="portal",
        )
    fill = horizon.status(runtime.engine, today, 9)["fill"]
    assert fill == {"planned_through": today.isoformat(), "behind": False}
    plan_model.set_week(
        runtime.engine, week=1, note="First", targets=None, reason="t", author="portal"
    )
    assert horizon.status(runtime.engine, today, 9)["fill"]["behind"] is False
    under_way = date(2026, 11, 25)
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=date(2026, 12, 21),
        name="Easy run",
        sport="Run",
        description="- 45m Z2 HR",
        reason="t",
        author="portal",
    )
    fill = horizon.status(runtime.engine, under_way, 9)["fill"]
    assert fill == {
        "planned_through": "2026-11-25",
        "behind": True,
        "resumes": "2026-12-21",
    }


def test_a_move_names_what_it_now_meets(runtime, monkeypatch) -> None:
    from vibesynergy.query import plan_model

    _no_calendar(monkeypatch)
    monday = date(2026, 11, 2)
    plan_model.create_plan(
        runtime.engine, name="P", start=monday, end=date(2027, 2, 1), reason="t", author="portal"
    )

    def add(offset, name, sport):
        return plan_model.set_session(
            runtime.engine,
            session_id=None,
            day=monday + timedelta(days=offset),
            name=name,
            sport=sport,
            description="- 45m Z2 HR",
            reason="t",
            author="portal",
        )["session_id"]

    threshold = add(1, "Threshold 4x8'", "Run")
    add(4, "VO2 5x3'", "Ride")
    add(5, "Easy run", "Run")
    add(6, "Easy swim", "Swim")

    def move(offset):
        out = plan_model.move_session(
            runtime.engine,
            session_id=threshold,
            day=monday + timedelta(days=offset),
            reason="t",
            author="portal",
        )
        return [(c["kind"], c["name"]) for c in out["clashes"]]

    assert move(2) == []
    assert move(3) == [("hard_near", "VO2 5x3'")]
    assert sorted(move(5)) == [("hard_near", "VO2 5x3'"), ("same_sport", "Easy run")]
    assert move(6) == []  # another sport that day, and the hard ride two days before


def test_without_a_plan_nothing_is_behind(runtime, monkeypatch) -> None:
    """A new user has no plan: that is "no plan", not a plan that fell behind (the page
    crashed on the missing date)."""
    _no_calendar(monkeypatch)
    out = horizon.status(runtime.engine, TODAY, 9)
    assert out["has_plan"] is False
    assert out["fill"] == {"planned_through": None, "behind": False}
    assert out["level"] == "ok"

    # A plan whose last workout was last week did fall behind, with no date to name.
    _event(runtime, {**EVENT, "start_date_local": "2026-10-27T00:00:00"})
    out = horizon.status(runtime.engine, TODAY, 9)
    assert out["has_plan"] is True
    assert out["fill"] == {"planned_through": None, "behind": True}

    # Long ago is no plan any more.
    out = horizon.status(runtime.engine, date(2027, 3, 1), 9)
    assert out["has_plan"] is False and out["fill"]["behind"] is False


def test_step_text_must_name_the_same_kit_as_the_exercise() -> None:
    """a barbell Bulgarian split squat whose text said "dumbbells"."""
    wrong = (
        "Kracht\n\n[garmin]\n"
        "LUNGE/BARBELL_BULGARIAN_SPLIT_SQUAT sets=3 reps=10 weight=10kg "
        '"Split squat, 2x10 kg dumbbells"'
    )
    with pytest.raises(gs.BlockError, match="text says dumbbell"):
        gs.check_description(wrong)
    for fine in (
        'LUNGE/BARBELL_BULGARIAN_SPLIT_SQUAT sets=3 reps=10 weight=20kg "Split squat met stang"',
        'CALF_RAISE/STANDING_BARBELL_CALF_RAISE sets=3 reps=15 "Kuitheffing (stang of machine)"',
        'DEADLIFT/ROMANIAN_DEADLIFT sets=3 reps=10 "RDL, dumbbells mag ook"',  # no kit in name
    ):
        gs.check_description(f"Kracht\n\n[garmin]\n{fine}")


def test_the_mark_goes_in_front_once_and_names_compare_without_it() -> None:
    assert gs.marked("Kracht AA 40'") == "⚡ Kracht AA 40'"
    assert gs.marked("⚡ Kracht AA 40'") == "⚡ Kracht AA 40'"
    assert gs.name_key("⚡ Kracht AA 40'") == gs.name_key("Kracht  AA 40'")


def test_a_chosen_mark_renames_and_still_names_a_same_name_workout(runtime) -> None:
    _event(runtime, EVENT)
    _garmin_copy(runtime, 900, "Kracht AA 40'", 77)  # not in the ledger
    api = Garmin()
    result = gs.reconcile(runtime.engine, lambda: api, TODAY, mark="\U0001f3cb️")
    assert api.calls[0] == ("upload", "\U0001f3cb️ Kracht AA 40'")
    assert result["possible_copies"] == [{"date": "2026-11-03", "title": "Kracht AA 40'"}]
    assert not [c for c in api.calls if c[0] in ("unschedule", "delete")]
    # The ledger knows the chosen name: the guard sees nothing outdated with that mark.
    out = horizon.status(runtime.engine, TODAY, 9, (), mark="\U0001f3cb️")
    assert out["outdated"] == []


def test_the_mark_preference_takes_symbols_only(tmp_path) -> None:
    from vibesynergy.portal import prefs

    assert gs.mark_for(tmp_path) == gs.MARK
    prefs.save(tmp_path, {"garmin_mark": " \U0001f7e3 "})
    assert gs.mark_for(tmp_path) == "\U0001f7e3"
    for bad in ("VS", "", "a⚡", "⚡ ⚡", "_"):
        with pytest.raises(ValueError):
            prefs.save(tmp_path, {"garmin_mark": bad})
    prefs.save(tmp_path, {"garmin_mark": None})
    assert gs.mark_for(tmp_path) == gs.MARK


def test_a_mark_per_workout_type_with_defaults(tmp_path) -> None:
    from vibesynergy.portal import prefs

    prefs.save(tmp_path, {"garmin_mark_mode": "per_type", "garmin_marks": {"run": "\U0001f7e2"}})
    marks = gs.mark_for(tmp_path)
    assert gs.marked("Duurloop", marks, "run") == "\U0001f7e2 Duurloop"
    assert gs.marked("Kracht", marks, "strength_training") == "\U0001f3cb\ufe0f Kracht"
    # Multisport joins its sports' marks in order, unless it has a mark of its own.
    brick = gs.marked("Rit + Brickloop", marks, ("ride", "run"))
    assert brick == "\U0001f6b4\U0001f7e2 Rit + Brickloop"
    tri = gs.marked("Triatlon", marks, ("swim", "ride", "run"))
    assert tri == "\U0001f3ca\U0001f6b4\U0001f7e2 Triatlon"
    prefs.save(tmp_path, {"garmin_marks": {"multisport": "\U0001f9f1", "brick": "x"}})
    assert prefs.load(tmp_path)["garmin_marks"] == {"multisport": "\U0001f9f1"}
    marks = gs.mark_for(tmp_path)
    assert gs.marked("Rit + Brickloop", marks, ("ride", "run")) == "\U0001f9f1 Rit + Brickloop"
    with pytest.raises(ValueError):
        prefs.save(tmp_path, {"garmin_marks": {"kayak": "\U0001f6f6"}})
    prefs.save(tmp_path, {"garmin_mark_mode": "one"})
    assert gs.marked("Duurloop", gs.mark_for(tmp_path), "run") == "\u26a1 Duurloop"
    assert gs.marked("Rit + Loop", gs.mark_for(tmp_path), ("ride", "run")) == "\u26a1 Rit + Loop"


def test_no_mark_keeps_plain_names_and_the_guard_quiet(runtime, tmp_path) -> None:
    from vibesynergy.portal import prefs

    prefs.save(tmp_path, {"garmin_mark_mode": "none"})
    marks = gs.mark_for(tmp_path)
    assert gs.marked("Duurloop", marks, "run") == "Duurloop"
    _event(runtime, EVENT)
    api = Garmin()
    gs.reconcile(runtime.engine, lambda: api, TODAY, mark=marks)
    assert api.calls[0] == ("upload", "Kracht AA 40'")
    assert horizon.status(runtime.engine, TODAY, 9, (), mark=marks)["outdated"] == []


def test_per_type_marks_rename_strength_and_keep_the_guard_quiet(runtime) -> None:
    _event(runtime, EVENT)
    marks = gs.marks_from({"garmin_mark_mode": "per_type"})
    api = Garmin()
    gs.reconcile(runtime.engine, lambda: api, TODAY, mark=marks)
    assert api.calls[0] == ("upload", "\U0001f3cb️ Kracht AA 40'")
    assert horizon.status(runtime.engine, TODAY, 9, (), mark=marks)["outdated"] == []


# #323: only a complete calendar read that started after the delivery can say a workout was
# removed from Garmin, and Garmin is asked again before anything is put back.

LATER = date(2026, 11, 4)


def _events(runtime, events: list[dict]) -> None:
    stored = runtime.raw.put(
        source="intervals_icu",
        dataset="events",
        item_key="calendar",
        payload=json.dumps(events).encode(),
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        write_records(
            conn,
            list(map_events(runtime.raw.load(stored.id))),
            source="intervals_icu",
            raw_item_id=stored.id,
        )
    adopt_icu_plan(runtime.engine)


TWO = [
    EVENT,
    {**EVENT, "id": 3002, "start_date_local": "2026-11-04T00:00:00", "name": "Kracht B"},
]


def _read(runtime, *, hours: float = 1, first=TODAY, last=date(2026, 11, 30), doubtful=()):
    """The stored calendar's last finished read, ``hours`` from now."""
    from datetime import UTC, datetime, timedelta

    from vibesynergy.store.schema import dataset_state

    at = datetime.now(UTC) + timedelta(hours=hours)
    with runtime.engine.begin() as conn:
        conn.execute(dataset_state.delete())
        conn.execute(
            dataset_state.insert().values(
                source="garmin",
                dataset="scheduled_workouts",
                last_success_at=at,
                cursor=calendar_read.stamp(at, first, last, list(doubtful)),
            )
        )


def _putbacks(runtime) -> int:
    from sqlalchemy import func

    from vibesynergy.store.schema import mirror_putback

    with runtime.engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(mirror_putback)).scalar()


def _writes(api) -> list[tuple]:
    return [c for c in api.calls if c[0] != "read"]


def _delivered_two(runtime) -> Garmin:
    """Two sessions delivered; the stored calendar (no copies written) lists neither."""
    _events(runtime, TWO)
    api = Garmin()
    assert gs.reconcile(runtime.engine, lambda: api, TODAY)["delivered"] == 2
    api.calls.clear()
    return api


@pytest.mark.parametrize(
    "read",
    [
        None,  # a read that is still running, failed or was cut off leaves none
        {"hours": 0},  # started before the delivery had time to show
        {"first": TODAY, "last": TODAY},  # a windowed read ("today") that misses the days
        {"doubtful": ["2026-11"]},  # Garmin left the scheduled workouts out of a reply
    ],
)
def test_an_incomplete_calendar_read_never_puts_back(runtime, read) -> None:
    api = _delivered_two(runtime)
    if read is not None:
        _read(runtime, **read)
    result = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert api.calls == [] and result["delivered"] == 0
    assert _putbacks(runtime) == 0


def test_a_stored_calendar_that_missed_them_is_checked_with_garmin_first(runtime) -> None:
    """The incident: the stored calendar lists none of the delivered workouts, but Garmin
    still has them. A fresh read says so: nothing is withdrawn, nothing put back."""
    api = _delivered_two(runtime)
    _read(runtime)
    result = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert api.calls == [("read", 2026, 11)]
    assert result["delivered"] == 0 and _putbacks(runtime) == 0
    # Judged again only by a calendar read that starts well after this check.
    _read(runtime, hours=5 / 60)
    api.calls.clear()
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert api.calls == []


def test_many_gone_and_garmin_answers_without_workouts_is_doubt(runtime) -> None:
    api = _delivered_two(runtime)
    api.on_calendar.clear()  # the fresh reply too has no scheduled workout at all
    _read(runtime)
    result = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert _writes(api) == [] and _putbacks(runtime) == 0
    assert len(result["doubted"]) == 2


def test_no_fresh_read_skips_the_round(runtime) -> None:
    _delivered_two(runtime)
    _read(runtime)

    class Unreachable(Garmin):
        def get_scheduled_workouts(self, year, month):
            raise RuntimeError("Garmin Connect unreachable")

    down = Unreachable()
    result = gs.reconcile(runtime.engine, lambda: down, TODAY)
    assert down.calls == [] and len(result["doubted"]) == 2
    assert _putbacks(runtime) == 0


def test_one_removed_while_the_other_stays_is_put_back(runtime) -> None:
    api = _delivered_two(runtime)
    removed = next(i for i, day in api.on_calendar.items() if day == DAY.isoformat())
    del api.on_calendar[removed]  # the athlete removed one in Garmin
    _read(runtime)
    result = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert result["delivered"] == 1
    assert ("unschedule", removed) in api.calls
    assert _putbacks(runtime) == 1


def test_vibesynergys_own_redelivery_is_never_a_put_back(runtime) -> None:
    """New thresholds, a replan or a moved day change the workout: VibeSynergy replaces it
    itself, even when the stored calendar does not list the old one."""
    api = _delivered_two(runtime)
    _read(runtime)
    changed = [{**e, "description": BLOCK.replace("reps=15", "reps=12")} for e in TWO]
    _events(runtime, changed)
    result = gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert result["delivered"] == 2
    assert ("read", 2026, 11) not in api.calls  # no doubt to settle: it is ours to replace
    assert _putbacks(runtime) == 0


def test_a_moved_session_is_judged_on_the_day_it_was_delivered(runtime) -> None:
    from vibesynergy.store.schema import garmin_strength_delivery as d

    api = _delivered_two(runtime)
    # The ledger says it went out on a day the read does not cover.
    with runtime.engine.begin() as conn:
        conn.execute(d.update().values(event_date=date(2026, 12, 20)))
    _read(runtime)
    gs.reconcile(runtime.engine, lambda: api, TODAY)
    assert ("read", 2026, 11) not in api.calls


def _calendar_source(runtime, replies: list[dict], fail: bool = False):
    from vibesynergy.sources.base import FetchedItem

    source = runtime.registry.get("garmin", require_enabled=False)
    spec = next(s for s in source.datasets() if s.name == "scheduled_workouts")

    def fetch(dataset, window):
        reply = replies.pop(0)
        yield FetchedItem("2026-11", reply, request={"dataset": dataset.name}, window=window)
        if fail:
            raise RuntimeError("Garmin Connect unreachable")

    source.fetch = fetch  # type: ignore[method-assign]
    return source, spec


def _reply(*ids: int) -> dict:
    items = [{"itemType": "activity", "id": 1, "date": "2026-11-01"}]
    items += [{"itemType": "workout", "id": i, "date": "2026-11-20", "title": "x"} for i in ids]
    return {"calendarItems": items}


def test_the_calendar_sync_notes_what_a_read_covered_and_doubts_a_glitch(
    runtime, monkeypatch
) -> None:
    from vibesynergy.core.timeutil import Window
    from vibesynergy.sync import engine as sync_engine

    monkeypatch.setattr(sync_engine, "today_in", lambda tz: date(2026, 11, 10))
    window = Window(date(2026, 11, 10), date(2026, 11, 30))
    source, spec = _calendar_source(runtime, [_reply(71, 72), _reply(), _reply(), _reply(73)])

    runtime.sync.sync_dataset(source, spec, window)
    read = calendar_read.latest(runtime.engine)
    assert read is not None and read.complete
    assert (read.first, read.last) == (window.start, window.end)
    # Garmin leaves the scheduled workouts out: this read judges nothing.
    runtime.sync.sync_dataset(source, spec, window)
    assert calendar_read.latest(runtime.engine).doubtful == ("2026-11",)
    # A next read agrees: the month is believed.
    runtime.sync.sync_dataset(source, spec, window)
    assert calendar_read.latest(runtime.engine).complete
    runtime.sync.sync_dataset(source, spec, window)
    assert calendar_read.latest(runtime.engine).complete


def test_a_failed_calendar_read_leaves_no_read(runtime) -> None:
    from vibesynergy.core.timeutil import Window

    window = Window(date(2026, 11, 10), date(2026, 11, 30))
    source, spec = _calendar_source(runtime, [_reply(71), _reply(71)])
    runtime.sync.sync_dataset(source, spec, window)
    assert calendar_read.latest(runtime.engine) is not None
    source, spec = _calendar_source(runtime, [_reply(71)], fail=True)
    assert runtime.sync.sync_dataset(source, spec, window).error
    assert calendar_read.latest(runtime.engine) is None


def test_garmin_put_backs_count_anew_after_migration_0080(tmp_path) -> None:
    """The false put-backs before #323 neither keep the alert alive nor count to a hold."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import create_engine, text

    from vibesynergy.query import plan_conflict
    from vibesynergy.store import db

    engine = create_engine(f"sqlite:///{tmp_path / 'before.sqlite'}")
    try:
        db.upgrade(engine, "0079")
        now = datetime.now(UTC)
        with engine.begin() as conn:
            for minutes in (90, 40):
                at = (now - timedelta(minutes=minutes)).isoformat(timespec="microseconds")
                for item in ("plan:a", "plan:b", "plan:c"):
                    conn.execute(
                        text(
                            "INSERT INTO mirror_putback (mirror, item, name, run, at, put_back) "
                            "VALUES ('garmin', :item, 'Session', :at, :at, 1)"
                        ),
                        {"item": item, "at": at},
                    )
            conn.execute(
                text(
                    "INSERT INTO mirror_putback (mirror, item, name, run, at, put_back) "
                    "VALUES ('intervals', 'plan:z', 'Ride', :at, :at, 1)"
                ),
                {"at": now.isoformat(timespec="microseconds")},
            )
        assert [s["mirror"] for s in plan_conflict.status(engine)] == ["garmin"]
        db.upgrade(engine)
        assert plan_conflict.status(engine) == []
        assert not plan_conflict.held(engine, plan_conflict.GARMIN)
        with engine.connect() as conn:
            kept = conn.execute(text("SELECT count(*) FROM mirror_putback")).scalar()
        assert kept == 7  # history stays; only the count starts again
    finally:
        engine.dispose()


def test_the_watch_words_follow_the_language() -> None:
    block = gs.parse_block(BLOCK)
    assert block is not None
    english = str(gs.build_workout("Strength", None, block, "en"))
    dutch = str(gs.build_workout("Kracht", None, block))
    assert "Rust " in dutch or "Herstel minstens" in dutch
    assert "Rust " not in english and "Herstel minstens" not in english
    assert "Rest " in english


def test_an_equals_sign_in_the_text_is_no_option() -> None:
    block = gs.parse_block(
        '[garmin]\nLEG_CURL/LEG_CURL sets=2 reps=8 "Leg curl: RPE = 5, load=light"'
    )
    assert block is not None
    assert block.steps[0].label == "Leg curl: RPE = 5, load=light" and block.steps[0].reps == 8
