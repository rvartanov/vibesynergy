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
    'PLANK/SIDE_PLANK sets=3 time=30s side=both rest=30s "Zijplank"\n\n- 20m free'
)
STRENGTH = (
    'Kracht.\n\n[garmin]\nSQUAT/GOBLET_SQUAT sets=3 reps=10 rest=60s "Goblet squat"\n\n- 55m free'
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
