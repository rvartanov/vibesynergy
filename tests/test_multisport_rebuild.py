"""#806: a rebuild keeps a planned multisport whole.

A group (parts ``ms1-…``, ``ms2-…``, ``ms3-…`` on one day) with one hand-made part keeps every
part, also the one that carries a template stamp, and the builder adds no loose session of a
sport the kept group covers that day. Built from the seed knowledge base, synthetic data."""

from __future__ import annotations

import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa

from vibesynergy.query import kb_seeds, plan_audit, plan_builder, plan_methods, plan_model
from vibesynergy.store import schema as sc


@pytest.fixture(scope="module")
def built():
    engine = sa.create_engine("sqlite://")
    sc.metadata.create_all(engine)
    kb_seeds.sync(engine, create_only=True)
    defs = {
        d.id: d
        for d in (
            plan_methods.definition(x)
            for x in plan_audit.current_articles(engine)
            if x["slug"].startswith("method-")
        )
    }
    case = next(
        c for c in plan_audit.base_cases(defs) if c.method == "friel" and c.distance == "full"
    )
    plan_model.create_plan(
        engine, name="Season", start=case.start, end=case.race_date, reason="test", author="athlete"
    )
    day = case.start + timedelta(days=7 * 13 + 5)
    parts = [
        ("ms1-swim", "Swim", 12, None),
        ("ms2-ride", "Ride", 150, {"id": "ride_endurance", "params": {"minutes": 150}}),
        ("ms3-run", "Run", 33, None),
    ]
    for slot, sport, mins, template in parts:
        plan_model.set_session(
            engine,
            session_id=None,
            day=day,
            slot=slot,
            sport=sport,
            description=f"Main set\n- {mins}m free",
            name=f"Custom {sport}",
            author="athlete",
            reason="test",
            template=template,
        )
    with (
        tempfile.TemporaryDirectory() as tmp,
        plan_builder.pending(plan_builder.validate(case.settings())),
    ):
        plan_builder.apply(
            engine,
            Path(tmp),
            plan_audit.TODAY,
            reason="test",
            author="athlete",
            horizon_end=case.race_date,
        )
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(sc.plan_session).where(sc.plan_session.c.date == day)
        ).mappings()
        return sorted((r["slot"], r["status"]) for r in rows)


def test_the_stamped_part_of_a_group_is_not_replaced(built) -> None:
    by_slot = dict(built)
    assert by_slot["ms1-swim"] == by_slot["ms2-ride"] == by_slot["ms3-run"] == "planned"


def test_no_loose_session_of_a_covered_sport_is_added(built) -> None:
    assert [slot for slot, _ in built] == ["ms1-swim", "ms2-ride", "ms3-run"]


def _week(*slots: str) -> dict:
    return {
        "weeks": [
            {"sessions": [{"date": "2026-11-10", "slot": slot, "sport": "run"} for slot in slots]}
        ]
    }


def test_the_check_names_a_group_with_a_hole_or_a_doubled_part() -> None:
    from vibesynergy.query import plan_invariants

    check = plan_invariants._multisport_whole  # pyright: ignore[reportPrivateUsage]
    assert check(None, None, _week("ms1-swim", "ms2-ride", "ms3-run"), None, None) == []
    assert check(None, None, _week("run", "ride"), None, None) == []
    assert check(None, None, _week("ms1-swim"), None, None) == []
    (hole,) = check(None, None, _week("ms1-swim", "ms3-run"), None, None)
    assert hole.invariant == "multisport.whole" and hole.seen == "parts 1,3"
    (double,) = check(None, None, _week("ms1-swim", "ms1-run", "ms2-ride"), None, None)
    assert double.seen == "parts 1,1,2"
    # A second group of the day (a letter after ms) is its own group.
    assert (
        check(None, None, _week("ms1-swim", "ms2-run", "msb1-swim", "msb2-run"), None, None) == []
    )
