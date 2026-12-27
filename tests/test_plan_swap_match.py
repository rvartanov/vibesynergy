"""One activity satisfies one planned session. After a pilates class is swapped for a core
session, the day holds sessions of different sport families that fall back on the same
activities (a core session is done by pilates or strength, #250). The match must give each
activity to one session, and stay uncertain only when it truly cannot tell."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from vibesynergy.core.timeutil import Window
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.query import plan, plan_model

DAY = date(2026, 11, 3)
TODAY = date(2026, 11, 4)
PILATES = 'Les\n\n[garmin]\npilates "Pilatesles"\n\n- 60m'
CORE = (
    "Core.\n\n[garmin]\n"
    'PLANK/SIDE_PLANK sets=13 time=30s side=both rest=30s "Zijplank"\n\n- 20m free'
)
STRENGTH = (
    'Kracht.\n\n[garmin]\nSQUAT/GOBLET_SQUAT sets=20 reps=30 rest=45s "Goblet squat"\n\n- 55m free'
)


def _plan(runtime, sessions, activities, skip: str | None = None) -> dict[str, dict]:
    plan_model.create_plan(
        runtime.engine,
        name="P",
        start=date(2026, 11, 2),
        end=date(2026, 11, 29),
        reason="r",
        author="a",
    )
    for name, sport, slot, text in sessions:
        made = plan_model.set_session(
            runtime.engine,
            session_id=None,
            day=DAY,
            name=name,
            sport=sport,
            slot=slot,
            description=text,
            reason="r",
            author="a",
        )
        if name == skip:
            plan_model.skip_session(
                runtime.engine, session_id=made["session_id"], reason="swap", author="a"
            )
    stored = runtime.raw.put(
        source="garmin", dataset="t", item_key="k", payload=b"{}", content_type="application/json"
    )
    records = [
        Activity(
            str(n),
            datetime(2026, 11, 3, 7 + n * 3, tzinfo=UTC),
            DAY,
            sport,
            name=name,
            elapsed_s=seconds,
            moving_s=seconds,
        )
        for n, (sport, name, seconds) in enumerate(activities)
    ]
    with runtime.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=stored.id)
    unify.rebuild(runtime.engine)
    out = plan.plan(runtime.engine, Window(DAY, TODAY), TODAY)
    return {i["title"]: i for i in out["items"] if i["kind"] in plan.TRAINING_KINDS}


def test_core_next_to_strength_each_take_the_activity_that_fits(runtime) -> None:
    """Garmin has no core type: the core session is recorded as strength, next to the real
    strength session. Two strength activities, a strength and a core session planned."""
    items = _plan(
        runtime,
        [
            ("Kracht", "WeightTraining", "strength", STRENGTH),
            ("Core", "WeightTraining", "core", CORE),
        ],
        [("strength_training", "Kracht", 3300), ("strength_training", "Core", 1200)],
    )
    assert items["Kracht"]["status"] in ("done", "changed")
    assert items["Core"]["status"] in ("done", "changed")
    assert items["Kracht"]["done_by"][0]["elapsed_s"] == 3300
    assert items["Core"]["done_by"][0]["elapsed_s"] == 1200


def test_one_pilates_activity_does_not_satisfy_a_pilates_and_a_core_session(runtime) -> None:
    items = _plan(
        runtime,
        [("Pilates", "Yoga", "mobility", PILATES), ("Core", "WeightTraining", "core", CORE)],
        [("pilates", "Pilates", 3600)],
    )
    assert items["Pilates"]["status"] in ("done", "changed")
    assert items["Core"]["status"] == "missed"
    assert items["Core"]["done_by"] == []


def test_a_skipped_pilates_leaves_the_core_session_done_by_the_pilates_activity(runtime) -> None:
    """The swap: the pilates class is skipped, a core session takes its day."""
    items = _plan(
        runtime,
        [("Pilates", "Yoga", "mobility", PILATES), ("Core", "WeightTraining", "core", CORE)],
        [("pilates", "Pilates", 1500)],
        skip="Pilates",
    )
    assert "Pilates" not in items
    assert items["Core"]["status"] in ("done", "changed")


def test_without_a_difference_to_tell_them_apart_it_stays_uncertain(runtime) -> None:
    """Two strength activities of the same length for a strength and a core session: which
    is which cannot be told, so both stay uncertain."""
    items = _plan(
        runtime,
        [
            ("Kracht", "WeightTraining", "strength", STRENGTH.replace("55m", "40m")),
            ("Core", "WeightTraining", "core", CORE.replace("20m", "40m")),
        ],
        [("strength_training", "A", 2400), ("strength_training", "B", 2400)],
    )
    assert {i["status"] for i in items.values()} == {"uncertain"}


@pytest.mark.parametrize("activities", [[("strength_training", "Core", 1200)] * 2])
def test_two_core_sessions_and_two_activities_stay_uncertain(runtime, activities) -> None:
    items = _plan(
        runtime,
        [("Core", "WeightTraining", "core", CORE), ("Core 2", "WeightTraining", "core-2", CORE)],
        activities,
    )
    assert {i["status"] for i in items.values()} == {"uncertain"}


RUN_SHORT = "Easy.\n\n- 60m free"
RUN_LONG = "Long.\n\n- 90m free"


def test_two_runs_of_clearly_different_length_each_take_their_session(runtime) -> None:
    """Two runs planned and two runs done on one day: the lengths tell them apart."""
    items = _plan(
        runtime,
        [("Short run", "Run", "run", RUN_SHORT), ("Long run", "Run", "run-2", RUN_LONG)],
        [("running", "Evening", 4700), ("running", "Morning", 3500)],
    )
    assert items["Short run"]["status"] in ("done", "changed")
    assert items["Long run"]["status"] in ("done", "changed")
    assert items["Short run"]["done_by"][0]["elapsed_s"] == 3500
    assert items["Long run"]["done_by"][0]["elapsed_s"] == 4700


def test_two_runs_of_alike_length_stay_uncertain(runtime) -> None:
    """Lengths too close to tell which run did which session: both stay uncertain, with
    both activities as candidates."""
    items = _plan(
        runtime,
        [("Short run", "Run", "run", RUN_SHORT), ("Long run", "Run", "run-2", RUN_LONG)],
        [("running", "A", 4400), ("running", "B", 4500)],
    )
    assert {i["status"] for i in items.values()} == {"uncertain"}
    assert all(len(i["completion_match"]["candidates"]) == 2 for i in items.values())


def test_an_uncertain_session_tells_the_ai_coach_which_activities_it_could_be(runtime) -> None:
    from vibesynergy.coach_runner import context

    _plan(
        runtime,
        [("Short run", "Run", "run", RUN_SHORT), ("Long run", "Run", "run-2", RUN_LONG)],
        [("running", "A", 4400), ("running", "B", 4500)],
    )
    rows = context._plan_match(runtime, DAY, {})
    assert [r["match"] for r in rows] == ["uncertain", "uncertain"]
    for row in rows:
        assert [c["name"] for c in row["could_be"]] == ["A", "B"]
        assert [c["minutes"] for c in row["could_be"]] == [73, 75]
        assert row["match_is"] == context.MATCH_UNSURE
        assert row["done"] is None
    # The talk about one activity gets the sessions it could have done, not none.
    one = rows[0]["could_be"][0]["id"]
    cache = {"function_id": "activity", "activity_ids": [one], "activity_day": DAY}
    assert len(context._plan_match(runtime, DAY, cache)) == 2
