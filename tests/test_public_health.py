"""Health details stay out of every public text an AI writes (INS-2, #922); all made up."""

import json
from dataclasses import replace

import pytest
from test_evidence import put
from test_publication import garmin_activity
from test_publication_auto import NOW
from test_publication_insight import PUBLIC, write
from test_publication_targets import FakeGarmin, FakeStrava

from vibesynergy import ai_view
from vibesynergy.coach_runner import chat, functions
from vibesynergy.query import (
    public_health,
    publication,
    publication_auto,
    publication_insight,
    publication_plugins,
    workout_texts,
)
from vibesynergy.store.schema import publication_ledger

DETAILS = """\
Rustige duurloop, de kuit hield zich goed.
Netjes rustig gelopen, ook al had je slecht geslapen.
Mooie rustige loop, zonder kuitklachten.
Pijnvrij en soepel gelopen in Z2.
Knap volgehouden na een korte nacht.
Blessurevrij de week door.
Rustige duurloop, spierpijn viel mee.
Goed gedoseerd met je gevoelige achillespees.
Rustig aan na de griep.
Je onderrug bleef ontspannen.
Je heup voelde goed.
Sterk gereden ondanks je lage body battery.
Easy run, your calf held up well.
Pain-free and relaxed in Z2.
Good control after you slept badly.
Smart easy run while you recover from the flu.
Relaxed pace and no soreness.
Steady ride with a stiff neck.
Je buik speelde weer op.
De enkel voelde goed.
Kuit en hamstring voelden goed.
Je trainingsparaatheid was laag.
No hip trouble today.
Good run, knee and calf are fine.
Geen last van kuit en achilles.
Knie en kuit zijn weer in orde.
Calf and achilles holding up well.
Easy run to spare the knee and calf.
Kuit en knie deden zeer.
Calf, knee still swollen.
Mobility: knee is much better.
Heel lifts hurt.
Core: knee still sore.
Tendons felt good.
Pezen belasten.
Je pezen hielden het.
Easy run, focus knee
Good session. Focus achilles.
Core: knee
Kracht: knie
Solid run, strength calf.
Rustige duurloop, focus: kuit
Calf, knee 20 min
Linkerkuit bleef rustig.
Calf. Held up well.
Your stomach was upset in the second half.
Still a slight ache in the hip.
First run on the new meds.
Rustig gelopen, geen p\u00adijn.""".splitlines()

# What the workout itself shows is public, and so are ordinary training words.
FINE = """\
Korte, rustige loop van 1,5 km in 10 minuten met een gemiddelde hartslag van 130.
De inspanning voelde heel licht (RPE 1), dus vooral loslopen.
Herstelloopje van 10:00 bij gemiddeld 130 bpm, aeroob effect van 1,9.
Heel rustige herstelrit; zelfde vermogen bij een lagere hartslag.
Sterke benen in de laatste herhaling, wind in de rug op de terugweg.
Zwemtraining met heupen hoog en schouders laag, gebroken series op tempo.
Rondje Pijnacker met muziek in de zon.
Kuitheffen, heupmobiliteit en core.
Hoge knieën en loopscholing, daarna op gevoel naar huis.
Europees parcours, strak verdeeld.
Avondloop in de kou, de zon scheen nog net.
Recovery run at an average heart rate of 128, RPE 2.
Back-to-back long runs; you held back early and came back strong.
Calf raises, hip thrusts and weight training.
What lies ahead is the build phase; I'll take this one.
A short night run in the cold.
Threshold ride with a training stress score of 85.
Hamstrings and glutes
Morning ride in Spain, painted roads.
Your hips were stable on the climbs.
Kuiten 3x15 en core
Legs: quads, hamstrings, calves
Mobiliteit: heupen, enkels, schouders
Nordic hamstrings, ankle weights walk
Your back was straight on every climb and your shoulders felt relaxed.
Bosloop Pijnenburg met AV Achilles
Stiff head wind and pain cave intervals
Medicine ball circuit and bodyweight squats.""".splitlines()


@pytest.mark.parametrize("line", DETAILS)
def test_a_health_detail_is_refused_in_any_form(line) -> None:
    with pytest.raises(publication_insight.InsightError, match="INS-2") as caught:
        publication_insight.validate(line)
    for word in public_health.found(line):  # refusals are logged
        assert word not in str(caught.value).casefold() or word in public_health.REFUSED
    with pytest.raises(publication_insight.InsightError):
        publication_insight.validate_name(line)


@pytest.mark.parametrize("line", FINE)
def test_the_workouts_own_figures_and_training_words_are_fine(line) -> None:
    assert publication_insight.private_words(line) == set()
    assert publication_insight.validate(line) == line


@pytest.fixture
def fakes(runtime, monkeypatch):
    monkeypatch.setattr(publication_plugins, "_weather", lambda *_: None)
    monkeypatch.setattr(publication_plugins, "_quote", lambda *_: None)
    a = garmin_activity()
    put(runtime, "garmin", a)
    put(runtime, "strava", replace(a, source_id="2"))
    strava, garmin = FakeStrava(), FakeGarmin()
    monkeypatch.setattr(
        publication, "provider", lambda _rt, dest: strava if dest == "strava" else garmin
    )
    return strava, garmin


def _stored_before(runtime, monkeypatch, line: str) -> None:
    """An insight written before the wider check existed."""
    with monkeypatch.context() as before:
        before.setattr(public_health, "found", lambda _text: set())
        write(runtime, "old", activity_id="garmin:1", public_insight=line)


def _put(
    runtime, source: str, source_id: str, *, owned_block: str, base="", state="verified"
) -> None:
    with runtime.engine.begin() as conn:
        conn.execute(
            publication_ledger.insert().values(
                source=source,
                source_id=source_id,
                assessment_id="a",
                preview_version="v",
                owned_block=owned_block,
                base_description=base,
                description=owned_block,
                state=state,
                updated_at=NOW,
            )
        )


def test_an_older_line_is_not_published_any_more(runtime, fakes, monkeypatch) -> None:
    _stored_before(runtime, monkeypatch, DETAILS[0])
    assert publication_insight.for_activity(runtime.engine, "garmin:1") is None
    assert publication_insight.versions(runtime.engine, "garmin:1")[0]["text"] is None
    assert DETAILS[0] not in publication.preview(runtime, "garmin:1", "strava")["description"]


def test_a_published_line_stays_where_it_is_and_goes_nowhere_else(
    runtime, fakes, monkeypatch
) -> None:
    strava, _garmin = fakes
    line = DETAILS[0]
    with monkeypatch.context() as before:
        before.setattr(public_health, "found", lambda _text: set())
        write(runtime, "old", activity_id="garmin:1", public_insight=line)
        item = publication.preview(runtime, "garmin:1", "strava")
        publication.publish(
            runtime, "garmin:1", "strava", expected_version=item["preview_version"], others=False
        )
    assert line in strava.text
    found = publication_insight.for_activity(runtime.engine, "garmin:1")
    assert found and found["text"] == line  # so no new insight is asked for
    seen = ai_view.runtime(runtime)  # an AI's view hides Strava's copy, not that it is there
    assert publication_insight.for_activity(seen.engine, "garmin:1")["text"] == line
    assert publication.preview(runtime, "garmin:1", "strava")["already_published"]
    assert line not in publication.preview(runtime, "garmin:1", "garmin")["description"]
    assert publication_auto.refresh_candidates(runtime, now=NOW) == []
    write(runtime, "new", activity_id="garmin:1", public_insight=PUBLIC)  # a new one replaces it
    assert publication_insight.for_activity(runtime.engine, "garmin:1")["text"] == PUBLIC


def test_a_text_from_the_chat_is_checked(runtime, fakes) -> None:
    fn = functions.FUNCTIONS["texts"]
    item: dict = {}
    args = {"activity_id": "garmin:1", "name": "Duurloop", "public": DETAILS[0]}
    said, failed = chat.propose_texts(runtime, fn, args, item)
    assert failed and "INS-2" in said and item == {}
    assert workout_texts.history(runtime.engine, "garmin:1") == []
    said, failed = chat.propose_texts(runtime, fn, {**args, "public": FINE[0]}, item)
    assert not failed and json.loads(said) and item["result"]["texts"]["public"] == FINE[0]


def test_what_the_athlete_made_public_may_stay(runtime, fakes) -> None:
    engine = runtime.engine
    workout_texts.set_texts(engine, "garmin:1", public="Kuit hield het, lekker gelopen")
    public_health.check_texts(engine, "garmin:1", public="Kuit hield het. Lekker gelopen!")
    with pytest.raises(ValueError, match="INS-2"):
        public_health.check_texts(engine, "garmin:1", public="Kuit hield het, slecht geslapen.")
    public_health.check_texts(engine, "garmin:1", name=None, public="")


def test_a_public_detail_may_not_grow(runtime, fakes) -> None:
    engine = runtime.engine
    workout_texts.set_texts(engine, "garmin:1", public="Good sleep before this one. Easy run.")
    for fine in ("Good sleep before this one. Longer run than planned.", "Good sleep. Easy run."):
        public_health.check_texts(engine, "garmin:1", public=fine)
    with pytest.raises(ValueError, match="INS-2"):
        public_health.check_texts(engine, "garmin:1", public="Only 3 hours of sleep. Easy run.")


@pytest.mark.parametrize(
    "text",
    ["Body weight 72 kg", "Lichaamsgewicht: 72,5 kg", "Bodyweight is 160 lbs", "72 kg body weight"],
)
def test_the_own_weight_is_a_detail_everywhere(text) -> None:
    assert public_health.found(text) and public_health.found_in_name(text)


@pytest.mark.parametrize(
    "text", ["Waist 33.0 in", "Waist: 33 in.", "Taille 84,0 cm", "Hips 38.5 in now"]
)
def test_a_girth_in_inches_is_a_detail(text) -> None:
    assert public_health.found(text)


@pytest.mark.parametrize(
    "text",
    ["Bodyweight squats 3x10", "Eigen gewicht 20 min", "Legs 30 in the gym", "Arms 3 in a row"],
)
def test_exercise_words_near_a_number_pass(text) -> None:
    assert public_health.found_in_name(text) == set() == public_health.found(text)


def test_a_refused_later_line_leaves_the_clean_one(runtime, fakes, monkeypatch) -> None:
    write(runtime, "clean", activity_id="garmin:1", public_insight=PUBLIC)
    _stored_before(runtime, monkeypatch, DETAILS[0])
    assert publication_insight.for_activity(runtime.engine, "garmin:1")["text"] == PUBLIC


def test_an_unfinished_write_is_not_published_text(runtime, fakes, monkeypatch) -> None:
    _stored_before(runtime, monkeypatch, DETAILS[0])
    _put(runtime, "strava", "2", owned_block=DETAILS[0], state="pending")
    assert publication_insight.for_activity(runtime.engine, "garmin:1") is None


def test_a_clean_line_stays_on_the_second_place(runtime, fakes, monkeypatch) -> None:
    """Strava was ahead: it has the line the wider check refuses, Garmin the clean one."""
    write(runtime, "clean", activity_id="garmin:1", public_insight=PUBLIC)
    _put(runtime, "garmin", "1", owned_block=f"-AI: {PUBLIC}")
    _stored_before(runtime, monkeypatch, DETAILS[0])
    _put(runtime, "strava", "2", owned_block=f"-AI: {DETAILS[0]}")
    found = publication_insight.for_activity(runtime.engine, "garmin:1")
    assert found["text"] == DETAILS[0] and [e["text"] for e in found["earlier"]] == [PUBLIC]
    assert publication_insight.for_place(found, PUBLIC)["text"] == PUBLIC
    assert publication_auto.refresh_candidates(runtime, now=NOW) == []


def test_two_older_lines_each_stay_on_their_own_place(runtime, fakes, monkeypatch) -> None:
    for key, line, place in (("one", DETAILS[0], "garmin"), ("two", DETAILS[8], "strava")):
        with monkeypatch.context() as before:
            before.setattr(public_health, "found", lambda _text: set())
            write(runtime, key, activity_id="garmin:1", public_insight=line)
        source_id = "1" if place == "garmin" else "2"
        _put(runtime, place, source_id, owned_block=f"-AI: {line}")
    found = publication_insight.for_activity(runtime.engine, "garmin:1")
    assert publication_insight.for_place(found, DETAILS[0])["text"] == DETAILS[0]
    assert publication_insight.for_place(found, "") is None
    assert publication_auto.refresh_candidates(runtime, now=NOW) == []


def test_an_interrupted_write_brings_the_line_nowhere(runtime, fakes, monkeypatch) -> None:
    _stored_before(runtime, monkeypatch, DETAILS[0])
    _put(runtime, "strava", "2", owned_block=DETAILS[0])
    _put(runtime, "garmin", "1", owned_block=DETAILS[0], base=fakes[1].text, state="pending")
    item = publication.preview(runtime, "garmin:1", "garmin")
    assert DETAILS[0] not in item["description"] and item["insight"] == {"state": "missing"}
