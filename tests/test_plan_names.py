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
from vibesynergy.query import (
    own_workouts,
    plan_concepts,
    public_health,
    publication_insight,
    race_events,
    workout_library,
)
from vibesynergy.store.schema import plan_session

DAY = (MONDAY + timedelta(days=2)).isoformat()
BAD = "Easy run, calf still sore"
REFUSED = """
Easy run, calf still sore
Easy run, knee
Easy run, focus knee
Rustige duurloop, focus: kuit
Interval, achilles
Herstelloop na de griep
Easy run after the flu
Calves tight, short run
Strength (calf tight)
Mobility: stiff hips
Kracht, kuit ontzien
Kracht zonder knie
Strength, easy on the calves
Strength: protect your knee
Kracht vanwege kuit
Knie test
Test the calf
Calf-friendly strength
Kracht linkerkuit
Strength left calf
Tendons felt good
Sore tendons
Achilles rehab
Kracht na blessure
Kuit hield het goed
Swim, shoulder recovery
Pijnvrij lopen
Slechte nacht, rustig fietsen
Low HRV easy ride
Kracht, rug ontzien
Kracht zonder rug
Strength, protect your back
Easy run, back still tight
Duurloop, rug nog stijf
Rustige duurloop, rug voorzichtig
Short run because of the back
Easy run, foot
Duurloop, voet
Easy run, hip
Easy run, foot check
Rustige loop, voet testen
Zwemmen, nek ontzien
Swim, neck still stiff
Kuitvriendelijke duurloop
Knievriendelijke kracht
Rugvriendelijke kracht
Kuitherstel
Strength: bad knee
Kracht: kuit rechts
Strength: calf (right)
Low impact voor de knie
Kracht zonder springen (knie)
Lopersknie oefeningen
Easy run \u2013 foot
Easy run \u2014 foot
Easy run, back \u2013 still tight
Easy run / foot
Easy run. Foot
Easy spin, knee
Knierevalidatie
""".strip().splitlines()
FINE = """
Easy run 60'
Kracht: kuiten
Strength: calves and hamstrings
Krachttraining eigen gewicht
Bodyweight strength
Kuitspieren versterken
Onderrug versterken
Hamstrings 20 min
Kuiten (20')
Stretchen kuiten en hamstrings
Foam rollen kuiten
Strength - calves and hamstrings
Kracht A (kuiten, hamstrings, billen)
Blessurepreventie
Injury prevention routine
Strength base: tendons and technique
Kracht: pezen en techniek
Focus enkel en kuit 15'
Mobiliteit heupen en hamstrings 15'
Easy run and calf strength
Duurloop met heuvels
Threshold test 30 min
Recovery run 40'
Herstelloop
High knees and strides
Core and hips
Long ride, tight corners
Out and back test ride
Back to back long runs
Easy run, relaxed shoulders
Run: quick feet
Swim: shoulder rotation
Easy run + calves
Duurloop en kuiten
Walking lunges and calves
Hamstring walkouts
Calf holds 5x45"
Calves: rest 60 s between sets
Hips stable, core on
Left and right calf raises
Calf raises left/right 3x12
Rug en schouders
Swim: kick, back, free
Zwemmen: borst, rug
Easy run \u2013 60 min
Back and shoulders
""".strip().splitlines()


@pytest.mark.parametrize("name", REFUSED)
def test_a_name_with_a_health_detail_is_refused(name) -> None:
    assert publication_insight.name_words(name)


@pytest.mark.parametrize("name", FINE)
def test_an_ordinary_training_name_passes(name) -> None:
    assert publication_insight.name_words(name) == set()


def test_no_shipped_workout_has_a_refused_name() -> None:
    for lang in ("nl", "en"):
        for item in workout_library.catalogue(lang):
            assert publication_insight.name_words(item["name"]) == set(), item["name"]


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


def test_a_known_word_is_not_free_for_another_part(runtime) -> None:
    public_health.check_plan_name(runtime.engine, "Strength 20', calf sore", "Strength, calf sore")
    with pytest.raises(ValueError, match="INS-2"):
        public_health.check_plan_name(runtime.engine, "Strength, knee sore", "Strength, calf sore")


def test_an_unknown_session_or_event_is_not_an_error_here(runtime) -> None:
    public_health.check_session_name(runtime.engine, "Easy run", "nope")
    public_health.check_event_workout_name(runtime.engine, "Easy run", "nope@2030-01-01")


def test_the_workout_of_an_event_and_an_own_workout(runtime) -> None:
    event_plan(runtime)
    tuesday = _next(_today(runtime) + timedelta(days=1), 1)
    session = {"sport": "run", "duration_min": 60}
    ident = _series(runtime, start=tuesday, rule={"byday": TUESDAY}, session=session)
    said = _mcp(runtime)(
        "vibesynergy_event_workout",
        error=True,
        reason="Made up",
        race_id=f"{ident}@{tuesday.isoformat()}",
        name=BAD,
        description=STEPS,
    )
    assert "INS-2" in said
    # The name its workout has already may stay.
    on_day = f"{ident}@{tuesday.isoformat()}"
    race_events.make_workout(runtime.engine, on_day, name=BAD, description=STEPS, author="user")
    public_health.check_event_workout_name(runtime.engine, BAD, on_day)
    with pytest.raises(ValueError, match="INS-2"):
        public_health.check_event_workout_name(runtime.engine, "Easy run after the flu", on_day)
    fn = functions.FUNCTIONS["workout"]
    save = {"name": BAD, "purpose": "Made up.", "sport": "run", "text": "- 30m free"}
    said, failed = chat.save_workout(runtime, fn, save, {})
    assert failed and "INS-2" in said and own_workouts.listing(runtime.engine) == []
    # The athlete named an own workout so: the AI coach may change its steps.
    made = own_workouts.write(runtime.engine, author="user", **save)
    changed = {**save, "text": "- 20m free", "workout_id": made["id"]}
    said, failed = chat.save_workout(runtime, fn, changed, {})
    assert not failed, said


def test_a_name_taken_from_an_own_workout_or_an_event_is_checked(runtime, frozen) -> None:
    call = _mcp(runtime)
    event_plan(runtime)
    save = {"name": BAD, "purpose": "Made up.", "sport": "run", "text": "- 30m free"}
    made = own_workouts.write(runtime.engine, author="user", **save)
    args = {"reason": "Made up", "date": DAY, "template_id": f"own:{made['id']}"}
    if str(made["id"]).startswith("own:"):
        args["template_id"] = made["id"]
    said = call("vibesynergy_plan_session_set", error=True, **args)
    assert "INS-2" in said and "Pass a name" in said
    call("vibesynergy_plan_session_set", name="Easy run", **args)

    tuesday = _next(_today(runtime) + timedelta(days=1), 1)
    session = {"sport": "run", "duration_min": 60}
    ident = _series(
        runtime, start=tuesday, rule={"byday": TUESDAY}, session=session, name="Physio run"
    )
    on_day = f"{ident}@{tuesday.isoformat()}"
    for given in ({"template_id": args["template_id"]}, {"description": STEPS}):
        said = call(
            "vibesynergy_event_workout", error=True, reason="Made up", race_id=on_day, **given
        )
        assert "INS-2" in said
    public_health.check_event_workout_name(runtime.engine, "Easy run", on_day)
