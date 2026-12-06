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


def _item(pain=8, pattern=None, *, part="shoulder", flags=(), assessment=None, span=None):
    latest = {"date": str(TODAY), "pain": pain, "timing": "during", "affects_movement": False}
    latest.update(pattern or {})
    return {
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
    assert floor["restrictions"][0]["why"] == ["assessed_rest"]


def test_a_session_that_spares_the_region_stays_possible():
    floor = _floor(_item(pattern=SCOPED))
    assert floor["sports"]["swim"]["level"] == "refuse"
    assert safety_floor.session_level(floor, "Swim", "Easy swim") == "refuse"
    assert safety_floor.session_level(floor, "Swim", "Kick session") == "flag"
    # A kick drill in the description of a full swim does not count; a cue line does.
    assert (
        safety_floor.session_level(
            floor,
            "Swim",
            injury_method.sparing_text("Easy swim", "Warm-up: 4x50 kick\nMain: 8x100 freestyle"),
        )
        == "refuse"
    )
    cue = "Aangepast voor een klacht: zwemmen alleen als beenslagsets met een plank (alleen benen)."
    assert safety_floor.session_level(
        floor, "Swim", injury_method.sparing_text("Easy swim", f"400 m\n{cue}")
    )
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
    assert low["level"] == "flag" and "injury_warning" in low["rules"]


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
