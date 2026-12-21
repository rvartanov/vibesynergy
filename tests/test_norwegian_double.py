"""#805: the Norwegian method's double threshold day reaches the plan.

Built from the seed knowledge base with synthetic settings only."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
import sqlalchemy as sa

from vibesynergy.query import kb_seeds, plan_audit, plan_builder, plan_methods
from vibesynergy.store import schema as sc


@pytest.fixture(scope="module")
def season() -> dict:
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
        c
        for c in plan_audit.base_cases(defs)
        if c.method == "norwegian" and c.sport == "run" and c.distance == "marathon"
    )
    with (
        tempfile.TemporaryDirectory() as tmp,
        plan_builder.pending(plan_builder.validate(case.settings())),
    ):
        return plan_builder.draft(engine, Path(tmp), plan_audit.TODAY)


def test_a_build_load_week_has_the_double_threshold_day(season: dict) -> None:
    week = next(w for w in season["weeks"] if w["phase"] == "build" and w["kind"] == "load")
    keys = [s for s in week["sessions"] if s.get("role") in ("key1", "key2")]
    assert not any(s.get("eased_for") for s in keys)
    by_day: dict[str, list[dict]] = {}
    for s in keys:
        by_day.setdefault(s["date"], []).append(s)
    doubles = [v for v in by_day.values() if len(v) == 2]
    assert len(doubles) == 2
    for pair in doubles:
        assert {s["role"]: s["time"] for s in pair} == {"key1": "morning", "key2": "evening"}
        assert all(s["double"] for s in pair)


def test_the_one_hard_day_check_accepts_the_double_day(season: dict) -> None:
    from vibesynergy.query import plan_invariants

    found = plan_invariants._one_hard(None, None, season, None, None)  # pyright: ignore[reportPrivateUsage]
    assert found == []
