"""Injury rules, part two (#328): night pain kind, a professional's assessment, sessions that
spare the region, exercise codes and cues like Limits, retrospective periods, and the
knowledge-base article in the repository.

One test group per point of "Done when"; all complaints are made up.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from vibesynergy.coach_runner import triggers
from vibesynergy.core.config import Settings
from vibesynergy.i18n import Translator
from vibesynergy.query import (
    coach_brief,
    dashboard,
    injury_assessment,
    injury_method,
    journal,
    knowledge,
    safety_floor,
)
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import injury, injury_span

TODAY = date(2026, 9, 25)
REPO_ARTICLE = Path(__file__).resolve().parents[1] / "docs" / "kb" / "injury-method.md"

METHOD_MD = """# Injury method (test)

```toml
[scoped]
max_pain = 8

[resume]
en = "the provoking movement hurts at most 2/10."
nl = "de uitlokkende beweging doet hooguit 2/10 pijn."

[rehab]
en = "pain-free range of motion."
nl = "pijnvrije bewegingsuitslag."

[regions.shoulder]
sports = ["swim", "strength", "core"]
exercises = ["push-ups"]
leave_out = ["PUSH_UP", "SHOULDER_PRESS"]

[regions.shoulder.spare.swim]
words = ["kick", "alleen benen"]
en = "kick sets with a board"
nl = "beenslagsets met een plank"

[regions.calf]
sports = ["run", "walk"]
exercises = ["calf raises"]
```
"""
METHOD = injury_method.parse(METHOD_MD) | {"_version": 1}

SCOPED = {
    "pain_rest": 1,
    "pain_movement": 8,
    "frequency": "intermittent",
    "duration": "seconds",
    "pain_night": False,
    "provoking": ["reaching overhead"],
}


def _item(pain=8, pattern=None, *, part="shoulder", flags=(), assessment=None, span=None, log=None):
    latest = {"date": str(TODAY), "pain": pain, "timing": "during", "affects_movement": False}
    latest.update(pattern or {})
    # What a verdict saw (#328): by default the same pain, before the verdict's date.
    earlier = [{**latest, "date": "2026-09-19"}] if log is None else log
    return {
        "pain_log": [*earlier, latest],
        "id": f"inj_{part}",
        "title": "Made-up complaint",
        "body_part": part,
        "status": "active",
        "latest_pain": pain,
        "latest": latest,
        "flags": [{"level": "warn", "rule": r} for r in flags],
        "assessment": assessment,
        "span_now": span,
        "injury_method": {
            "version": 1,
            "max_pain": injury_method.max_pain(METHOD),
            "region": injury_method.region(METHOD, part),
            "resume": {"en": injury_method.resume(METHOD, "en")},
        },
    }


def _floor(*items, **signals):
    return safety_floor.evaluate({"injuries": list(items), "tags": [], **signals})


CLEARED = {"by": "physiotherapist", "on": "2026-09-20", "verdict": "train", "advice": "keep going"}


# --- Done when 1: intermittent, movement-specific pain is told apart -------------------------


def test_positional_night_pain_may_still_be_scoped():
    floor = _floor(_item(pattern={**SCOPED, "pain_night": True, "pain_night_kind": "positional"}))
    assert floor["level"] == "flag" and floor["rules"] == ["pain_scoped"]
    assert floor["restrictions"][0]["night_positional"] is True


@pytest.mark.parametrize("kind", ["wakes", "constant", None])
def test_night_pain_that_wakes_is_constant_or_of_unknown_kind_rests_the_whole_day(kind):
    pattern = {**SCOPED, "pain_night": True}
    if kind:
        pattern["pain_night_kind"] = kind
    floor = _floor(_item(pattern=pattern))
    assert floor["level"] == "refuse" and "pain_scoped" not in floor["rules"]
    assert "night" in floor["restrictions"][0]["why"]


# --- Done when 2: per sport, not one maximum; partial restrictions ---------------------------


def test_a_professional_clearance_lets_radiating_or_night_pain_be_scoped():
    pattern = {**SCOPED, "character": ["radiating"], "pain_night": True, "pain_night_kind": "wakes"}
    before = _floor(_item(pattern=pattern))
    assert before["level"] == "refuse"
    after = _floor(_item(pattern=pattern, assessment=CLEARED))
    assert after["level"] == "flag" and after["rules"] == ["pain_scoped"]
    found = after["restrictions"][0]
    assert found["cleared"] == ["nerve", "night"]
    avoid = _floor(_item(pattern=pattern, assessment={**CLEARED, "verdict": "avoid"}))
    assert avoid["level"] == "flag"


def test_a_professional_verdict_to_rest_keeps_the_whole_day():
    floor = _floor(_item(pattern=SCOPED, assessment={**CLEARED, "verdict": "rest"}))
    assert floor["level"] == "refuse"
    assert floor["restrictions"][0]["assessed_rest"] is True
    assert "assessed_rest" in floor["rules"]


def test_a_session_that_spares_the_region_stays_possible():
    floor = _floor(_item(pattern=SCOPED))
    assert floor["sports"]["swim"]["level"] == "refuse"
    assert safety_floor.session_level(floor, "Swim", "Easy swim") == "refuse"
    assert safety_floor.session_level(floor, "Swim", "Kick session") == "flag"
    # A kick drill or the complaint's cue in the description does not count: the title does.
    for description in (
        "Warm-up: 4x50 kick\nMain: 8x100 freestyle",
        "Aangepast voor een klacht: zwemmen alleen als beenslagsets (alleen benen).",
    ):
        text = injury_method.sparing_text("Easy swim", description)
        assert safety_floor.session_level(floor, "Swim", text) == "refuse"
    # Strength has no sparing rule for this region: it rests, and the advice says so.
    assert safety_floor.session_level(floor, "WeightTraining", "Upper body") == "refuse"
    lines = " ".join(
        dashboard.restriction_view(floor["restrictions"], Translator("en"))[0]["lines"]
    )
    assert "Swims stay possible as a session that spares the region: kick sets" in lines
    assert "no session yet that spares this region for strength sessions and core" in lines


def test_a_sparing_session_must_spare_every_complaint_that_rests_its_sport():
    other = _item(pattern=SCOPED, part="calf")
    floor = _floor(
        _item(pattern=SCOPED),
        {
            **other,
            "injury_method": {
                **other["injury_method"],
                "region": {"sports": ["swim", "run"], "exercises": []},  # no sparing rule
            },
        },
    )
    assert safety_floor.session_level(floor, "Swim", "Kick session") == "refuse"


def test_a_restricted_session_in_the_brief_and_the_advice_follows_the_sparing_rule():
    floor = _floor(_item(pattern=SCOPED))
    rows = [
        {"title": "Kick session", "sport": "Swim", "status": "today"},
        {"title": "Easy swim", "sport": "Swim", "status": "today"},
        {"title": "Easy run", "sport": "Run", "status": "today"},
    ]
    assert coach_brief._restricted_sessions(floor, rows) == ["Easy swim"]
    assert dashboard._restricted(rows[0], floor) is False
    assert dashboard._restricted(rows[1], floor) is True


def test_exercises_are_named_like_limits_and_the_cue_holds_only_the_instruction():
    floor = _floor(_item(pattern=SCOPED))
    found = floor["restrictions"][0]
    assert found["leave_out"] == ["PUSH_UP", "SHOULDER_PRESS"]
    assert found["cue"]["en"] == (
        "Adjusted for a complaint: swims only as kick sets with a board; "
        "without push-ups, overhead pressing."
    )
    assert found["cue"]["nl"].startswith("Aangepast voor een klacht:")
    for text in found["cue"].values():
        assert "Made-up complaint" not in text and "shoulder" not in text.lower()
    view = dashboard.restriction_view(floor["restrictions"], Translator("nl"))[0]
    assert "Laat weg: opdrukken, drukken boven het hoofd." in view["lines"]
    assert view["cue"] == found["cue"]["nl"]
    rehab = [line for line in view["lines"] if "pijnvrije bewegingsuitslag" in line]
    assert rehab


def test_without_the_new_kb_tables_the_advice_names_the_fallback():
    method = {"scoped": {"max_pain": 8}, "regions": {"calf": {"sports": ["run"]}}}
    item = _item(pattern=SCOPED, part="calf")
    item["injury_method"] = {
        "version": 1,
        "max_pain": 8,
        "region": injury_method.region(method, "calf"),
    }
    floor = _floor(item)
    assert floor["level"] == "flag"
    lines = " ".join(
        dashboard.restriction_view(floor["restrictions"], Translator("en"))[0]["lines"]
    )
    assert "Rehab and mobility: the knowledge base has no rule for this region yet" in lines
    assert "no session yet that spares this region for runs" in lines
    assert "cue" not in floor["restrictions"][0]


# --- Done when 3: missing data is never "no symptoms" ----------------------------------------


def test_an_open_period_without_a_newer_entry_stands_for_today_and_stays_strict():
    span = {"start": "2026-08-01", "start_precision": "month", "pain_low": 3, "pain_high": 8}
    item = _item(pattern=SCOPED, span=span)
    floor = _floor(item)
    assert floor["level"] == "refuse" and floor["rules"] == ["pain_7"]
    found = floor["restrictions"][0]
    assert found["span"]["pain_high"] == 8 and found["pattern_known"] is False
    line = dashboard.restriction_view(floor["restrictions"], Translator("en"))[0]["lines"][0]
    assert "pain 3-8/10 since about Aug 2026" in line and "Log today's pain" in line
    low = _floor(_item(pattern=SCOPED, span={**span, "pain_high": 4, "pain_low": 2}))
    # A lower period never lowers today's entry (#363 review): its 8/10 and pattern stand.
    assert low["rules"] == ["pain_scoped"] and low["restrictions"][0]["pain"] == 8


def test_assessment_and_night_kind_never_fill_in_unknown_fields():
    pattern = {k: v for k, v in SCOPED.items() if k != "pain_rest"}
    floor = _floor(_item(pattern=pattern, assessment=CLEARED))
    assert floor["level"] == "refuse" and "unknown" in floor["restrictions"][0]["why"]


# --- Done when 4: red flags stay hard and still give rest ------------------------------------


@pytest.mark.parametrize(
    "signals",
    [
        {"sick": True},
        {"tags": ["sick"]},
        {"tags": ["fever"]},
        {"tags": ["chest_pain"]},
        {"tags": ["dizzy"]},
        {"tags": ["dizziness"]},
    ],
)
def test_each_red_flag_still_rests_beside_a_cleared_scoped_complaint(signals):
    item = _item(
        pattern={**SCOPED, "pain_night": True, "pain_night_kind": "positional"}, assessment=CLEARED
    )
    floor = safety_floor.evaluate({"injuries": [item], "tags": [], **signals})
    assert floor["level"] == "refuse"
    assert set(floor["rules"]) & {"sick", "red_flag_note"} <= safety_floor.HARD_RULES


@pytest.mark.parametrize(
    "change",
    [
        {"affects_movement": True},
        {"course": "worse"},
        {"frequency": "continuous"},
        {"frequency": "frequent"},
        {"duration": "hours"},
        {"pain_rest": 8},
        {"pain_exercise": 8},
        {"pain_after": 8},
    ],
)
def test_a_clearance_never_softens_a_red_flag_or_strict_pattern(change):
    item = _item(pattern={**SCOPED, **change}, assessment=CLEARED)
    if change.get("affects_movement"):
        item["flags"] = [{"level": "stop", "rule": "affects_movement"}]
    floor = _floor(item)
    assert floor["level"] == "refuse"
    assert "pain_scoped" not in floor["rules"]
    assert set(floor["rules"]) <= safety_floor.HARD_RULES | {"injury_warning"}


def test_worsening_over_days_stays_hard_even_when_cleared():
    floor = _floor(_item(pattern=SCOPED, flags=("worsening",), assessment=CLEARED))
    assert floor["level"] == "refuse"
    assert {"pain_7", "pain_worsening"} <= set(floor["rules"]) <= safety_floor.HARD_RULES


# --- Done when 5: reasons visible, old records keep working ----------------------------------


def test_the_reasons_name_the_assessment_and_positional_night_pain():
    pattern = {
        **SCOPED,
        "pain_night": True,
        "pain_night_kind": "positional",
        "character": ["radiating"],
        "functional": ["lifting the arm"],
    }
    floor = _floor(_item(pattern=pattern, assessment=CLEARED))
    lines = dashboard.restriction_view(floor["restrictions"], Translator("en"))[0]["lines"]
    text = " ".join(lines)
    assert "Night pain only when lying on it" in text
    assert "Assessed by a professional, so that radiates or feels electric no longer" in text
    assert "A physiotherapist assessed it on 20-9-2026: keep training. Advice: keep going" in text
    assert "In daily life it limits: lifting the arm." in text
    assert "Have it assessed" not in text  # already assessed
    dutch = " ".join(
        dashboard.restriction_view(floor["restrictions"], Translator("nl"))[0]["lines"]
    )
    assert "fysiotherapeut" in dutch.lower() and "Night pain" not in dutch


def test_an_old_record_keeps_its_meaning():
    old = _item(pain=8)
    old["latest"] = {"date": str(TODAY), "pain": 8, "timing": "rest", "affects_movement": False}
    old["assessment"] = None
    found = injury_assessment.assess(old, high=7, flag=3)
    assert found["outcome"] == "whole_day" and found["pattern_known"] is False


# --- registration, storage and reassessment --------------------------------------------------


@pytest.fixture
def engine(tmp_path):
    settings = Settings(
        config_path=tmp_path / "config.toml",
        data_dir=tmp_path / "data",
        timezone="Europe/Amsterdam",
        sources={},
    )
    rt = Runtime.open(settings)
    rt.migrate()
    yield rt.engine
    rt.close()


def test_night_kind_and_functional_limits_are_stored(engine):
    out = journal.log_injury(
        engine,
        today=TODAY,
        body_part="shoulder",
        side="left",
        pattern={
            **SCOPED,
            "pain_night": None,
            "pain_night_kind": "positional",
            "functional": ["lifting the arm", " lifting the arm "],
        },
    )
    latest = out["latest"]
    assert latest["pain_night"] is True and latest["pain_night_kind"] == "positional"
    assert latest["functional"] == ["lifting the arm"]
    with pytest.raises(ValueError, match="goes with pain at night"):
        journal.log_injury(
            engine,
            today=TODAY,
            injury_id=out["id"],
            pain=5,
            pattern={"pain_night": False, "pain_night_kind": "wakes"},
        )
    with pytest.raises(ValueError, match="pain_night_kind must be one of"):
        journal.log_injury(
            engine, today=TODAY, injury_id=out["id"], pain=5, pattern={"pain_night_kind": "often"}
        )


def test_an_assessment_is_stored_and_moves_the_fingerprint(engine, tmp_path):
    out = journal.log_injury(engine, today=TODAY, body_part="shoulder", side="left", pain=4)
    with engine.connect() as conn:
        before = conn.execute(select(injury.c.updated_at)).scalar()
    saved = journal.log_injury(
        engine,
        today=TODAY,
        injury_id=out["id"],
        **journal.injury_extras(
            {
                "assessed_by": "Physiotherapist",
                "assessed_verdict": "avoid",
                "assessed_advice": "no overhead work",
                "assessed_on": "",
            }
        ),
    )
    assert saved["assessment"] == {
        "by": "physiotherapist",
        "on": str(TODAY),
        "verdict": "avoid",
        "advice": "no overhead work",
    }
    with engine.connect() as conn:
        assert conn.execute(select(injury.c.updated_at)).scalar() > before
    with pytest.raises(ValueError, match="needs by"):
        journal.log_injury(engine, today=TODAY, injury_id=out["id"], assessment={"verdict": "x"})
    with pytest.raises(ValueError, match="in the future"):
        journal.log_injury(
            engine,
            today=TODAY,
            injury_id=out["id"],
            assessment={"by": "doctor", "verdict": "rest", "on": "2026-10-01"},
        )


def test_a_retrospective_period_keeps_its_range_and_approximate_start(engine):
    out = journal.log_injury(
        engine,
        today=TODAY,
        body_part="knee",
        side="right",
        span={"start": "2026-07", "pain_low": 2, "pain_high": 5, "note": "on and off"},
    )
    assert out["onset"] == "2026-07-01" and out["onset_precision"] == "month"
    assert out["pain_log"] == [] and out["latest_pain"] is None  # no daily scores invented
    assert out["spans"][0]["pain_high"] == 5 and out["spans"][0]["start_precision"] == "month"
    assert out["span_now"]["pain_low"] == 2
    with engine.connect() as conn:
        assert conn.execute(select(injury_span.c.end)).scalar() is None
    # A daily entry after it is the newer information.
    later = journal.log_injury(engine, today=TODAY + timedelta(days=1), injury_id=out["id"], pain=3)
    assert later["span_now"] is None
    with pytest.raises(ValueError, match="ends before it starts"):
        journal.log_injury(
            engine,
            today=TODAY,
            injury_id=out["id"],
            span={"start": "2026-09-10", "end": "2026-09-01", "pain_high": 4},
        )
    with pytest.raises(ValueError, match="give pain_high"):
        journal.log_injury(engine, today=TODAY, injury_id=out["id"], span={"start": "2026-09-01"})
    with pytest.raises(ValueError, match="cannot be in the future"):
        journal.log_injury(
            engine, today=TODAY, injury_id=out["id"], span={"start": "2026-10", "pain_high": 4}
        )


def test_an_exact_onset_can_be_marked_approximate(engine):
    out = journal.log_injury(
        engine,
        today=TODAY,
        body_part="hip",
        pain=3,
        when=TODAY - timedelta(days=20),
        onset_precision="week",
    )
    assert out["onset_precision"] == "week"
    again = journal.log_injury(engine, today=TODAY, injury_id=out["id"], onset_precision="day")
    assert again["onset_precision"] is None


def test_the_new_pattern_fields_change_the_fingerprint_but_old_rows_do_not():
    width = len(journal.PATTERN_FIELDS)
    old = ("inj_1", TODAY, 4, "rest", False, *([None] * width))
    assert triggers._pain_row(old) == ("inj_1", TODAY, 4, "rest", False)
    kind = journal.PATTERN_FIELDS.index("pain_night_kind")
    new = list(old)
    new[5 + kind] = "positional"
    assert triggers._pain_row(tuple(new)) != triggers._pain_row(old)


def test_the_kb_article_with_part_two_drives_it_end_to_end(engine):
    knowledge.upsert_article(
        engine,
        slug=injury_method.SLUG,
        author="test",
        title="Injury method",
        body_md=METHOD_MD,
        topic="injury-method",
        evidence_grade="C",
        status="active",
    )
    journal.log_injury(
        engine,
        today=TODAY,
        body_part="shoulder",
        side="left",
        pattern={**SCOPED, "character": ["radiating"]},
        assessment={"by": "doctor", "verdict": "train"},
    )
    floor = safety_floor.evaluate({"injuries": journal.injuries(engine, TODAY), "tags": []})
    assert floor["level"] == "flag" and floor["sports"]["swim"]["spare"]
    assert safety_floor.session_level(floor, "Swim", "Kick session") == "flag"


def test_the_injuries_page_shows_each_complaints_restriction(engine):
    from vibesynergy.portal.routes.data import complaint_restriction

    knowledge.upsert_article(
        engine,
        slug=injury_method.SLUG,
        author="test",
        title="Injury method",
        body_md=METHOD_MD,
        topic="injury-method",
        evidence_grade="C",
        status="active",
    )
    journal.log_injury(engine, today=TODAY, body_part="shoulder", side="left", pattern=SCOPED)
    journal.log_injury(engine, today=TODAY, body_part="knee", side="left", pain=2)
    items = {i["body_part"]: i for i in journal.injuries(engine, TODAY)}
    shown = complaint_restriction(items["shoulder"], Translator("nl"))
    assert shown["outcome"] == "scoped" and shown["cue"].startswith("Aangepast voor een klacht")
    assert complaint_restriction(items["knee"], Translator("nl")) is None


# --- the knowledge base ----------------------------------------------------------------------


def test_the_repository_article_parses_and_passes_the_lint():
    method = injury_method.parse(REPO_ARTICLE.read_text(encoding="utf-8"))
    assert injury_method.lint(method) == []
    assert injury_method.max_pain(method) == 8
    for part in journal.BODY_PARTS:
        found = injury_method.region(method, part)
        if part in ("head", "chest", "abdomen", "other"):
            assert found is None  # deliberately: the whole day rests
            continue
        assert found and found["rehab"]["nl"] and found["rehab"]["en"]
        for spare in (found.get("spare") or {}).values():
            assert spare["words"] and spare["nl"] and spare["en"]
    shoulder = injury_method.region(method, "shoulder")
    assert shoulder["spare"]["swim"]["en"] == "kick sets with a board"
    assert "PUSH_UP" in shoulder["leave_out"]
    assert "INJ-1" in REPO_ARTICLE.read_text(encoding="utf-8")


def test_the_lint_names_what_is_wrong():
    bad = {
        "scoped": {"max_pain": 12},
        "regions": {
            "elbowz": {"sports": ["run"]},
            "knee": {
                "sports": ["run", "rowing"],
                "leave_out": ["squat"],
                "spare": {"swim": {"words": ["pull"]}, "run": {}},
            },
        },
    }
    problems = injury_method.lint(bad)
    assert "[scoped] max_pain is not a score from 0 to 10" in problems
    assert "[regions.elbowz]: unknown body part" in problems
    assert any("sport 'rowing'" in p for p in problems)
    assert any("leave_out 'squat'" in p for p in problems)
    assert "[regions.knee].spare.swim: the sport does not rest for this region" in problems
    assert "[regions.knee].spare.run: no words" in problems


# --- Review fixes (#363) -----------------------------------------------------------------------


def _span(high, low=None):
    return {"start": "2026-08-01", "start_precision": "month", "pain_low": low, "pain_high": high}


def test_a_later_period_never_lowers_todays_pain():
    """Fix 1: pain 9 continuous today, then a period 'up to 4' saved: still a whole-day rest."""
    strict = {**SCOPED, "frequency": "continuous", "pain_movement": 9}
    floor = _floor(_item(9, strict, span=_span(4, 2)))
    assert floor["level"] == "refuse"
    found = floor["restrictions"][0]
    assert found["pain"] == 9 and "continuous" in found["why"]
    # A period higher than today's score raises it, with an unknown pattern.
    higher = _floor(_item(5, SCOPED, span=_span(9)))["restrictions"][0]
    assert higher["pain"] == 9 and higher["outcome"] == "whole_day"
    # A lower period next to a scoped entry keeps the entry and its narrow outcome.
    assert _floor(_item(8, SCOPED, span=_span(3)))["rules"] == ["pain_scoped"]


RADIATING = {**SCOPED, "character": ["radiating"]}


@pytest.mark.parametrize(
    ("seen", "now", "pain"),
    [
        (RADIATING, {**RADIATING, "pain_movement": 9}, 9),  # a higher score
        (SCOPED, RADIATING, 8),  # new radiating pain
        (SCOPED, {**SCOPED, "pain_night": True, "pain_night_kind": "wakes"}, 8),  # new night pain
        (RADIATING, {**RADIATING, "course": "worse"}, 8),  # getting worse
    ],
)
def test_a_verdict_goes_stale_for_a_later_entry_that_is_worse(seen, now, pain):
    """Fix 2: a verdict covers entries on or before its date; a later, worse entry is judged
    without it and the advice asks for a new assessment."""
    old = {**seen, "pain": 8, "date": "2026-09-19"}
    floor = _floor(_item(pain, now, assessment=CLEARED, log=[old]))
    assert floor["level"] == "refuse"
    found = floor["restrictions"][0]
    assert found["assessment_stale"] == "2026-09-20"
    lines = " ".join(dashboard.restriction_view([found], Translator("en"))[0]["lines"])
    assert "New since the assessment of" in lines and "have it assessed again" in lines


def test_an_entry_on_or_before_the_verdict_date_stays_cleared():
    pattern = {**SCOPED, "character": ["radiating"]}
    item = _item(pattern=pattern, assessment={**CLEARED, "on": str(TODAY)})
    floor = _floor(item)
    assert floor["rules"] == ["pain_scoped"]
    assert "assessment_stale" not in floor["restrictions"][0]
    # A later entry that is not worse keeps the verdict.
    same = _item(
        pattern=pattern, assessment=CLEARED, log=[{**pattern, "pain": 8, "date": "2026-09-19"}]
    )
    assert _floor(same)["rules"] == ["pain_scoped"]


def test_constant_night_pain_is_never_cleared_wakes_may_be_positional_stays_relaxed():
    """Fix 3: positional relaxed; wakes cleared by train/avoid; constant always strict."""
    night = {**SCOPED, "pain_night": True}
    for verdict in ("train", "avoid"):
        verdict_on = {**CLEARED, "verdict": verdict}
        wakes = _floor(_item(pattern={**night, "pain_night_kind": "wakes"}, assessment=verdict_on))
        assert wakes["rules"] == ["pain_scoped"]
        constant = _floor(
            _item(pattern={**night, "pain_night_kind": "constant"}, assessment=verdict_on)
        )
        assert constant["level"] == "refuse"
        assert "night" in constant["restrictions"][0]["why"]
        unknown = _floor(_item(pattern=night, assessment=verdict_on))
        assert unknown["level"] == "refuse"
    positional = _floor(_item(pattern={**night, "pain_night_kind": "positional"}))
    assert positional["rules"] == ["pain_scoped"]


def test_unknown_pain_during_and_after_exercise_is_never_none():
    """Fix 4: both unknown, rest known low, intermittent: only the region's sports rest, and
    the advice says how it reacts to load is unknown; a known high one rests the day."""
    floor = _floor(_item(pattern=SCOPED))
    assert floor["rules"] == ["pain_scoped"]
    found = floor["restrictions"][0]
    assert found["load_unknown"] == ["pain_exercise", "pain_after"]
    assert set(found["sports"]) == {"swim", "strength", "core"}
    lines = " ".join(dashboard.restriction_view([found], Translator("en"))[0]["lines"])
    assert "How it reacts to load (during or after exercise) is unknown" in lines
    known = _floor(_item(pattern={**SCOPED, "pain_exercise": 1, "pain_after": 0}))
    assert "load_unknown" not in known["restrictions"][0]
    high = _floor(_item(pattern={**SCOPED, "pain_exercise": 8}))
    assert high["level"] == "refuse" and "exercise_high" in high["restrictions"][0]["why"]


@pytest.mark.parametrize("pain", [0, 3, None])
def test_a_rest_verdict_rests_the_whole_day_at_any_pain(pain):
    """Fix 5: a professional's rest verdict, at any score or with no entry at all."""
    item = _item(
        pain, SCOPED if pain is not None else None, assessment={**CLEARED, "verdict": "rest"}
    )
    if pain is None:
        item = {**item, "latest": None, "latest_pain": None, "pain_log": []}
    floor = _floor(item)
    assert floor["level"] == "refuse" and "assessed_rest" in floor["rules"]
    assert "assessed_rest" in safety_floor.HARD_RULES
    lines = " ".join(
        dashboard.restriction_view(floor["restrictions"], Translator("en"))[0]["lines"]
    )
    assert "until that advice is changed or ended" in lines


def test_a_rest_verdict_is_ended_and_the_complaint_is_judged_again(engine):
    out = journal.log_injury(
        engine,
        today=TODAY,
        body_part="shoulder",
        side="left",
        pain=2,
        assessment={"by": "doctor", "verdict": "rest"},
    )
    assert out["assessment"]["verdict"] == "rest"
    ended = journal.log_injury(
        engine, today=TODAY, injury_id=out["id"], assessment={"verdict": journal.END_VERDICT}
    )
    assert ended["assessment"] is None


@pytest.mark.parametrize(
    ("title", "spared"),
    [
        ("Kick session", True),
        ("Kick-off swim (full stroke)", False),
        ("Swim: no kick, pull buoy", False),
        ("No pull buoy today", False),
        ("Not kick only", False),
        ("Zwemmen: geen beenslag, alleen benen", False),
        ("Zwemmen alleen benen", True),
        ("Kickboxing", False),
    ],
)
def test_sparing_by_title_takes_whole_words_and_refuses_negations(title, spared):
    """Fix 7: whole words only; a negation in the title never spares."""
    floor = _floor(_item(pattern=SCOPED))
    level = safety_floor.session_level(floor, "Swim", title)
    assert level == ("flag" if spared else "refuse"), title


def test_a_structured_spares_field_wins_over_the_title():
    floor = _floor(_item(pattern=SCOPED))
    row = {"title": "Easy swim", "sport": "Swim", "spares": ["shoulder"]}
    assert injury_method.session_spares(row) == ["shoulder"]
    assert safety_floor.session_level(floor, "Swim", "Easy swim", ["shoulder"]) == "flag"
    # Structured and naming another part: the title's "kick" no longer counts.
    assert safety_floor.session_level(floor, "Swim", "Kick session", ["hip"]) == "refuse"
    assert dashboard._restricted(row, floor) is False
    assert coach_brief._restricted_sessions(floor, [{**row, "status": "today"}]) == []
    assert injury_method.session_spares({"extra": {"spares": "shoulder"}}) == ["shoulder"]
    assert injury_method.session_spares({"title": "Kick"}) is None
