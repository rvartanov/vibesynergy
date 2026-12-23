"""The name an AI gives a planned session has no health detail (#937); all made up."""

from datetime import timedelta

import pytest
from sqlalchemy import select, update
from test_event_workout import STEPS
from test_event_workout import _plan as event_plan
from test_plan_concepts import MONDAY, RUN, _mcp, _open, _plan
from test_plan_concepts import frozen as frozen
from test_race_series import TUESDAY, _next, _series, _today

from vibesynergy.coach_runner import chat, functions
from vibesynergy.query import own_workouts, plan_concepts, public_health, workout_library
from vibesynergy.store.schema import plan_session

DAY = (MONDAY + timedelta(days=2)).isoformat()
BAD = "Easy run, calf still sore"


def test_no_shipped_workout_has_a_refused_name() -> None:
    for lang in ("nl", "en"):
        for item in workout_library.catalogue(lang):
            assert public_health.found(item["name"]) == set(), item["name"]


def test_a_session_name_is_checked_and_its_description_is_not(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    args = {"reason": "Made up", "date": DAY, "sport": "Run"}
    said = call("vibesynergy_plan_session_set", error=True, name=BAD, description=STEPS, **args)
    assert "INS-2" in said and "sore" not in said
    call(
        "vibesynergy_plan_session_set",
        name="Easy run 60'",
        description=f"Stop if your calf hurts.\n\n{STEPS}",
        **args,
    )


def test_a_concept_and_a_revision_check_the_name(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident = _open(call)
    said = call(
        "vibesynergy_plan_concept_write",
        error=True,
        concept_id=ident,
        sessions=[{**RUN, "date": DAY, "name": BAD}],
    )
    assert "INS-2" in said
    # The replan run (vibesynergy_revision_tune) reads its sessions the same way.
    with pytest.raises(ValueError, match="INS-2"):
        plan_concepts.parse_items(
            runtime.engine, sessions=[{**RUN, "date": DAY, "name": BAD}], weeks=None, targets=None
        )


def test_the_name_the_athlete_gave_may_stay(runtime, frozen) -> None:
    _plan(runtime)
    with runtime.engine.begin() as conn:
        ident = conn.scalars(select(plan_session.c.id)).first()
        conn.execute(update(plan_session).where(plan_session.c.id == ident).values(name=BAD))
    public_health.check_session_name(runtime.engine, BAD, ident)
    public_health.check_session_name(runtime.engine, "Easy run 30', calf still sore", ident)
    with pytest.raises(ValueError, match="INS-2"):
        public_health.check_session_name(runtime.engine, "Easy run after the flu", ident)
    with pytest.raises(ValueError, match="INS-2"):
        public_health.check_session_name(runtime.engine, BAD)


def test_the_workout_of_an_event_and_an_own_workout(runtime) -> None:
    event_plan(runtime)
    tuesday = _next(_today(runtime) + timedelta(days=1), 1)
    ident = _series(runtime, start=tuesday, rule={"byday": TUESDAY})
    said = _mcp(runtime)(
        "vibesynergy_event_workout",
        error=True,
        reason="Made up",
        race_id=f"{ident}@{tuesday.isoformat()}",
        name=BAD,
        description=STEPS,
    )
    assert "INS-2" in said
    fn = functions.FUNCTIONS["workout"]
    save = {"name": BAD, "purpose": "Made up.", "sport": "run", "text": "- 30m free"}
    said, failed = chat.save_workout(runtime, fn, save, {})
    assert failed and "INS-2" in said and own_workouts.listing(runtime.engine) == []
    # The athlete named an own workout so: the AI coach may change its steps.
    made = own_workouts.write(runtime.engine, author="user", **save)
    changed = {**save, "text": "- 20m free", "workout_id": made["id"]}
    said, failed = chat.save_workout(runtime, fn, changed, {})
    assert not failed, said
