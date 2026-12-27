"""A public insight never quotes the athlete's private words (#937); all of it is made up."""

from dataclasses import replace
from datetime import timedelta

import pytest
from test_evidence import START, put
from test_publication import garmin_activity

from vibesynergy import ai_view
from vibesynergy.query import coach_workouts, journal, private_quotes, public_health, workout_texts

DAY = START.date()
GROUP = "garmin:1"
SECRET = "Bad news from the bank, the mortgage was turned down."
QUOTE = "Easy run in zone 2 after bad news from the bank."
OWN = "Easy run in zone 2, right on plan."

# What a diary says about training, and what an AI coach says about it in its own words.
TRAINING_NOTES = """
Lange duurloop van 24 km, vanaf kilometer 18 werd het zwaar maar ik hield het tempo vast.
Vandaag voor het eerst weer op de baan, 8 x 400 in 1:35.
Rit van 80 km met veel wind, laatste uur op karakter.
Uitlopen na de wedstrijd van gisteren, benen nog zwaar.
Goede sessie met drie blokken van tien minuten op drempel.
Trail over de heide, veel los zand en een paar steile klimmetjes.
Zwemtraining: 10 x 100 crawl met korte rust, armslag voelde lang en ontspannen.
Koppeltraining, de overgang van fiets naar lopen ging soepel.
Rustig begonnen en elke kilometer iets sneller geworden.
Lekker buiten gefietst in de zon, tempo was bijzaak.
Hartslag bleef de hele duurloop onder de 140.
Heuveltraining, zes keer omhoog en rustig naar beneden.
Long run of 24 km, from kilometre 18 it got hard but I held the pace.
First time back on the track, 8 x 400 in 1:35.
80 km ride with lots of wind, the last hour was a grind.
Shake-out after yesterday's race, legs still heavy.
Good session with three blocks of ten minutes at threshold.
Trail over the heath, loose sand and a few steep climbs.
Swim: 10 x 100 freestyle on short rest, stroke felt long and relaxed.
Brick session, the change from bike to run was smooth.
Started easy and got a little faster every kilometre.
Nice ride in the sun, pace did not matter.
Heart rate stayed under 140 for the whole run.
Hill session, six times up hard and easy on the way down.
""".strip().splitlines()
LINES = """
Lange duurloop van 24 km waarin je het tempo ook na kilometer 18 goed vasthield.
Baantraining met 8 x 400 meter, allemaal binnen twee seconden van elkaar.
Rit van 80 km met veel wind; het vermogen bleef tot het laatste uur gelijk.
Rustig uitlopen na de wedstrijd van gisteren, precies wat het plan vroeg.
Drie blokken van tien minuten op drempel, elk blok iets sneller dan het vorige.
Trail met een paar steile klimmetjes en een rustige hartslag op de vlakke stukken.
Zwemtraining van 10 x 100 crawl met korte rust, heel regelmatig gezwommen.
Koppeltraining: de overgang van fiets naar lopen ging soepel en het looptempo klopte meteen.
Rustig begonnen en elke kilometer iets sneller: een mooie progressieve duurloop.
Ontspannen rit in de zon met een lage intensiteit.
De hartslag bleef de hele duurloop onder de 140, een echte rustige training.
Heuveltraining met zes herhalingen omhoog, rustig naar beneden gelopen.
Long run of 24 km, and the pace held up well after kilometre 18.
Track session of 8 x 400 m, all within two seconds of each other.
80 km ride with lots of wind; power stayed even until the last hour.
Easy shake-out after yesterday's race, just what the plan asked for.
Three blocks of ten minutes at threshold, each a little faster than the one before.
Trail run with a few steep climbs and an easy heart rate on the flat parts.
Swim of 10 x 100 freestyle on short rest, very regular splits.
Brick session: the change from bike to run was smooth and the run pace was right at once.
Started easy and got a little faster every kilometre: a textbook progression run.
Relaxed ride in the sun at low intensity.
Heart rate stayed under 140 for the whole run, a truly easy day.
Hill session with six repeats, hard up and easy on the way down.
""".strip().splitlines()
# Private matters, and lines that copy words from them.
PRIVATE_NOTES = """
Slecht nieuws van de bank gekregen, hypotheek gaat niet door.
Met de therapeut besproken dat ik te streng voor mezelf ben.
De buurman was er ook bij, die praat alleen over zichzelf.
Stiekem eerder weggegaan van kantoor om te trainen.
Verjaardag van mama gevierd, drie stukken taart op.
Bang dat ik de selectie niet haal, trainer keek erg kritisch.
Bad news from the bank, the mortgage was turned down.
Talked with my therapist about being too strict with myself.
The neighbour joined us, he only talks about himself.
Sneaked out of the office early to train.
Mum's birthday party, had three pieces of cake.
Afraid I will not make the team, the coach looked very critical.
Ruzie gehad met mijn broer over het huis, daarna een rondje gelopen om af te koelen.
Baas belde tijdens de duurloop, ik krijg misschien ontslag.
Oma ligt in het hospice, hoofd zat er niet bij.
Samen met de buurvrouw gefietst, zij gaat scheiden.
Te veel gegeten op het feest van gisteren, liep als een zak aardappels.
Argument with my sister about money before the run.
My boss called during the ride, I might lose my job.
Rode with the neighbour, who is getting divorced.
Too much food at the party yesterday, ran like a sack of potatoes.
""".strip().splitlines()
QUOTES = """
Sterke duurloop, ook al gaat de hypotheek niet door: slecht nieuws van de bank gekregen.
Vandaag stiekem eerder weggegaan van kantoor voor deze tempoloop.
Goed tempo, zelfs met drie stukken taart op.
Mooie intervallen, al was je bang dat ik de selectie niet haal.
Strong run despite bad news from the bank.
Easy run after you talked with my therapist about it.
Group ride where he only talks about himself.
Sneaked out of the office early for this tempo run.
Good pace after three pieces of cake.
Good intervals, though the coach looked very critical.
Rustig rondje na ruzie gehad met mijn broer over het huis.
Duurloop, ik krijg misschien ontslag, toch volgens plan.
Sterk gedaan, terwijl oma ligt in het hospice.
Rit met de buurvrouw gefietst, zij gaat scheiden.
Hij liep als een zak aardappels, maar het tempo klopte.
Ran well after an argument with my sister about money.
Steady ride even though I might lose my job.
Ride with the neighbour, who is getting divorced.
Ran like a sack of potatoes, but on pace.
""".strip().splitlines()


def _write(runtime, **kwargs):
    values = {
        "entry_type": "activity_assessment",
        "summary": "Made up.",
        "for_date": DAY,
        "author": "client:synthetic",
        "activity_id": GROUP,
    }
    return coach_workouts.coach_write(runtime.engine, **(values | kwargs))


@pytest.mark.parametrize("line", QUOTES)
def test_copied_private_words_are_found(line) -> None:
    assert any(private_quotes.copied(line, note) for note in PRIVATE_NOTES)


@pytest.mark.parametrize("line", LINES)
def test_ordinary_training_words_pass(line) -> None:
    """Also where the diary says the same about the same session."""
    hit = [n for n in TRAINING_NOTES + PRIVATE_NOTES if private_quotes.copied(line, n)]
    assert hit == []


def test_case_marks_and_invisible_characters_do_not_hide_a_quote() -> None:
    for line in (QUOTE.upper(), "Run, bad news - from the bank!", "Bad ne\u200bws from the bank"):
        assert private_quotes.copied(line, SECRET)
    assert not private_quotes.copied(QUOTE, SECRET, public=f"Ran after {SECRET}")
    assert not private_quotes.copied("", SECRET) and not private_quotes.copied(QUOTE, "")


@pytest.mark.parametrize("where", ["note", "period", "tied", "checkin", "private"])
def test_an_insight_that_quotes_is_refused(runtime, where) -> None:
    put(runtime, "garmin", garmin_activity())
    engine = runtime.engine
    if where == "note":
        journal.add_note(engine, text=SECRET, start=DAY)
    elif where == "period":
        journal.add_note(
            engine, text=SECRET, start=DAY - timedelta(days=3), end=DAY + timedelta(days=1)
        )
    elif where == "tied":
        journal.add_note(engine, text=SECRET, start=DAY + timedelta(days=2), activity_id=GROUP)
    elif where == "checkin":
        journal.set_checkin(engine, DAY, note=SECRET)
    else:
        workout_texts.set_texts(engine, GROUP, private=SECRET)
    with pytest.raises(ValueError, match="public_insight copies"):
        _write(runtime, public_insight=QUOTE)
    with pytest.raises(ValueError, match="workout_name copies"):
        _write(runtime, public_insight=OWN, workout_name="Bad news from the bank")
    assert _write(runtime, public_insight=OWN)["meta"]["public_insight"] == OWN


def test_a_whole_plain_sentence_of_the_private_text_is_a_quote_too(runtime) -> None:
    put(runtime, "garmin", garmin_activity())
    said = "Felt low all week and it was tough."
    workout_texts.set_texts(runtime.engine, GROUP, private=said)
    with pytest.raises(ValueError, match="copies"):
        _write(runtime, public_insight=f"Easy run. {said}")


def test_an_earlier_private_text_counts_too(runtime) -> None:
    put(runtime, "garmin", garmin_activity())
    said = "Felt low all week and it was tough."
    workout_texts.set_texts(runtime.engine, GROUP, private=said)
    workout_texts.set_texts(runtime.engine, GROUP, private="")
    with pytest.raises(ValueError, match="copies"):
        _write(runtime, public_insight=f"Easy run. {said}")


def test_a_complaint_is_private_too(runtime) -> None:
    put(runtime, "garmin", garmin_activity())
    journal.log_injury(
        runtime.engine, today=DAY, body_part="knee", when=DAY, pain=2, note_text=SECRET
    )
    with pytest.raises(ValueError, match="public_insight copies"):
        _write(runtime, public_insight=QUOTE)


def test_the_facts_of_a_correction_may_come_back_but_not_its_sentence(runtime) -> None:
    put(runtime, "garmin", garmin_activity())
    said = "The stop halfway was for a broken chain, my own fault as always."
    workout_texts.set_correction(runtime.engine, GROUP, said)
    with pytest.raises(ValueError, match="copies"):
        _write(runtime, public_insight=f"Steady ride. {said}")
    assert _write(runtime, public_insight="Steady ride; the stop was for a broken chain.")


def test_an_ai_that_does_not_see_the_workout_is_checked_too(runtime) -> None:
    put(runtime, "strava", replace(garmin_activity(), source_id="7"))
    journal.add_note(runtime.engine, text=SECRET, start=DAY)
    with pytest.raises(ValueError, match="copies"):
        coach_workouts.coach_write(
            ai_view.engine(runtime.engine),
            entry_type="activity_assessment",
            summary=QUOTE,
            details="public_insight",
            evidence_refs=["strava:7"],
            for_date=DAY,
        )


def test_the_earlier_way_to_write_a_public_line_is_checked(runtime) -> None:
    put(runtime, "garmin", garmin_activity())
    journal.add_note(runtime.engine, text=SECRET, start=DAY)
    old = {"activity_id": None, "details": "public_insight", "evidence_refs": [GROUP]}
    padded = QUOTE.replace(" bad", " " * 320 + "bad")
    for summary in (QUOTE, f"\n{QUOTE}", f"  \r\n{QUOTE}\nMore.", padded):
        with pytest.raises(ValueError, match="copies"):
            _write(runtime, summary=summary, **old)
    assert _write(runtime, summary=OWN, **old)
    # A private assessment may quote.
    assert _write(runtime, summary=QUOTE)


def test_another_day_and_public_words_do_not_count(runtime) -> None:
    put(runtime, "garmin", garmin_activity())
    journal.add_note(runtime.engine, text=SECRET, start=DAY - timedelta(days=5))
    assert _write(runtime, public_insight=QUOTE)
    journal.add_note(runtime.engine, text=SECRET, start=DAY)
    workout_texts.set_texts(runtime.engine, GROUP, public=SECRET)
    assert _write(runtime, public_insight=QUOTE)


def test_a_name_or_public_text_is_checked_like_an_insight(runtime) -> None:
    put(runtime, "garmin", garmin_activity())
    engine = runtime.engine
    journal.add_note(engine, text=SECRET, start=DAY)
    for field in ("name", "public"):
        with pytest.raises(ValueError, match="copies"):
            public_health.check_texts(engine, GROUP, **{field: QUOTE})
        public_health.check_texts(engine, GROUP, **{field: OWN})
    workout_texts.set_texts(engine, GROUP, public=SECRET)  # the athlete made it public
    public_health.check_texts(engine, GROUP, public=f"{SECRET} Easy run.")


def test_an_activity_that_is_not_there_yet_gets_no_public_line(runtime) -> None:
    old = {"activity_id": None, "details": "public_insight", "summary": OWN}
    with pytest.raises(ValueError, match="not there"):
        _write(runtime, evidence_refs=["garmin:999"], **old)
