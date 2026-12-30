"""Injury rules per complaint and per sport (#328).

Every hard rule still rests the whole day; an unknown pattern stays strict; only high pain
that is explicitly short, intermittent and movement-specific rests just the sports that load
the region (from the knowledge base), with no hard work for the rest of the day. Old entries
keep their meaning and a missing value is never read as 0. All examples are made up.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from vibesynergy.coach_runner import contract, triggers
from vibesynergy.core.config import Settings
from vibesynergy.i18n import Translator
from vibesynergy.query import (
    dashboard,
    injury_method,
    injury_reassess,
    journal,
    knowledge,
    safety_floor,
)
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import injury_log, plan, plan_session, plan_version

TODAY = date(2026, 9, 25)

METHOD_MD = """# Injury method (test)

```toml
[scoped]
max_pain = 8

[resume]
en = "the provoking movement hurts at most 2/10 and the next morning is not worse."
nl = "de uitlokkende beweging doet hooguit 2/10 pijn en de volgende ochtend is niet erger."

[regions.calf]
sports = ["run", "walk"]
exercises = ["calf raises", "jumps"]
```
"""
METHOD = injury_method.parse(METHOD_MD) | {"_version": 1}

# Short, intermittent, only with one movement, quiet at rest: the narrow case.
SCOPED = {
    "pain_rest": 1,
    "pain_movement": 8,
    "frequency": "intermittent",
    "duration": "seconds",
    "pain_night": False,
    "provoking": ["push-off"],
}


def _item(pain=8, pattern=None, *, method=METHOD, flags=(), part="calf", affects=False):
    latest = {"date": str(TODAY), "pain": pain, "timing": "rest", "affects_movement": affects}
    latest.update(pattern or {})
    return {
        "id": "inj_test",
        "title": "Left calf",
        "body_part": part,
        "latest_pain": pain,
        "latest": latest,
        "flags": [{"level": "warn", "rule": r} for r in flags],
        "injury_method": {
            "version": method.get("_version"),
            "max_pain": injury_method.max_pain(method),
            "region": injury_method.region(method, part),
            "resume": {"en": injury_method.resume(method, "en")}
            if injury_method.resume(method)
            else None,
        },
    }


def _floor(*items, **signals):
    return safety_floor.evaluate({"injuries": list(items), "tags": [], **signals})


# --- hard rules: the whole day ---------------------------------------------------------------


@pytest.mark.parametrize(
    "signals",
    [
        {"sick": True},
        {"tags": ["fever"]},
        {"tags": ["chest_pain"]},
    ],
)
def test_illness_and_red_flags_rest_the_whole_day_even_beside_a_scoped_complaint(signals):
    floor = safety_floor.evaluate({"injuries": [_item(pattern=SCOPED)], "tags": [], **signals})
    assert floor["level"] == "refuse"
    assert set(floor["rules"]) & {"sick", "red_flag_note"}


def test_pain_that_changes_movement_rests_the_whole_day():
    item = _item(pattern=SCOPED, affects=True)
    item["flags"] = [{"level": "stop", "rule": "affects_movement"}]
    floor = _floor(item)
    assert floor["level"] == "refuse" and "affects_movement" in floor["rules"]
    assert "pain_scoped" not in floor["rules"]  # never narrowed


def test_worsening_is_hard_and_never_scoped():
    floor = _floor(_item(pattern=SCOPED, flags=("worsening",)))
    assert floor["level"] == "refuse"
    assert {"pain_7", "pain_worsening"} <= set(floor["rules"])
    said_worse = _floor(_item(pattern={**SCOPED, "course": "worse"}))
    assert said_worse["level"] == "refuse" and "pain_scoped" not in said_worse["rules"]
    moderate = _floor(_item(pain=4, flags=("worsening",)))
    assert moderate["level"] == "flag" and "pain_worsening" in moderate["rules"]
    assert "pain_worsening" in safety_floor.HARD_RULES
    assert not {"pain_7", "pain_scoped"} & safety_floor.HARD_RULES  # signals, not blocks


@pytest.mark.parametrize(
    "change",
    [
        {"frequency": "continuous"},
        {"frequency": "frequent"},
        {"duration": "hours"},
        {"duration": "persistent"},
        {"pain_rest": 7},
        {"pain_exercise": 8},
        {"pain_after": 7},
        {"pain_night": True},
        {"character": ["radiating"]},
        {"character": ["electric"]},
        {"pain_movement": 5},  # the high score is not the movement's
        # Values that are not what the registration stores are never read as narrower.
        {"pain_night": 1},
        {"pain_night": "true"},
        {"character": "radiating"},
    ],
)
def test_continuous_rest_exercise_and_other_patterns_rest_the_whole_day(change):
    floor = _floor(_item(pattern={**SCOPED, **change}))
    assert floor["level"] == "refuse" and "pain_7" in floor["rules"]
    assert not floor["sports"] and "pain_scoped" not in floor["rules"]
    reason = next(r for r in floor["reasons"] if r["rule"] == "pain_7")
    assert reason["key"] == "Pain {n}/10 {why}, so rest today." and reason["why"]


@pytest.mark.parametrize(
    "bad",
    [{"pain_rest": -1}, {"pain_exercise": True}, {"pain_after": "8"}, {"pain_movement": 11}],
)
def test_a_value_that_is_not_a_score_stays_strict(bad):
    floor = _floor(_item(pattern={**SCOPED, **bad}))
    assert floor["level"] == "refuse" and "pain_scoped" not in floor["rules"]


def test_a_kb_region_without_a_list_of_sports_is_no_rule():
    item = _item(pattern=SCOPED)
    for broken in ({"sports": [], "exercises": []}, {"sports": "run", "exercises": []}):
        item["injury_method"] = {**item["injury_method"], "region": broken}
        floor = _floor(item)
        assert floor["level"] == "refuse" and floor["sports"] == {}


def test_movement_pain_in_the_entry_rests_the_day_even_without_its_flag():
    item = _item(pain=3, pattern=SCOPED | {"pain_movement": 3}, affects=True)
    assert _floor(item)["level"] == "refuse"


@pytest.mark.parametrize(
    "missing", ["frequency", "duration", "pain_rest", "pain_movement", "pain_night"]
)
def test_an_unknown_pattern_stays_strict(missing):
    pattern = {k: v for k, v in SCOPED.items() if k != missing}
    floor = _floor(_item(pattern=pattern))
    assert floor["level"] == "refuse" and "pain_7" in floor["rules"]
    assert "unknown" in next(r for r in floor["reasons"] if r["rule"] == "pain_7")["why"]


def test_an_old_entry_keeps_its_meaning():
    """One score and a timing, as before #328: the same rule and the same sentence."""
    floor = _floor(_item(pattern=None))
    assert floor["level"] == "refuse" and floor["rules"] == ["pain_7"]
    assert floor["reasons"] == [{"key": "Pain is high, so rest today.", "rule": "pain_7"}]
    assert floor["sports"] == {}
    moderate = _floor(_item(pain=4))
    assert moderate["level"] == "ok" and moderate["rules"] == []
    assert [n["rule"] for n in moderate["notes"]] == ["injury_open"]
    assert _floor(_item(pain=2))["level"] == "ok"


# --- the narrow case -------------------------------------------------------------------------


def test_intermittent_movement_pain_rests_only_the_sports_that_load_the_region():
    floor = _floor(_item(pattern=SCOPED))
    assert floor["level"] == "flag"  # the rest of the day: no hard work
    assert floor["rules"] == ["pain_scoped"]
    assert floor["sports"] == {
        "run": {"level": "refuse", "rules": ["pain_scoped"]},
        "walk": {"level": "refuse", "rules": ["pain_scoped"]},
    }
    assert safety_floor.sport_level(floor, "Run") == "refuse"
    assert safety_floor.sport_level(floor, "TrailRun") == "refuse"
    assert safety_floor.sport_level(floor, "Swim") == "flag"
    assert safety_floor.sport_level(floor, "Ride") == "flag"
    # A sport that fits no family might load the region: the strictest sport level.
    assert safety_floor.sport_level(floor, "Workout") == "refuse"
    found = floor["restrictions"][0]
    assert found["outcome"] == "scoped" and found["assessment"] is True
    assert found["exercises"] == ["calf raises", "jumps"]


def test_without_the_kb_rule_the_narrow_case_rests_the_whole_day_and_names_the_rule():
    floor = _floor(_item(pattern=SCOPED, method={"_version": None}))
    assert floor["level"] == "refuse" and floor["rules"] == ["pain_7"]
    reason = floor["reasons"][0]
    assert "knowledge base has no rule" in reason["key"]
    assert reason["missing_rule"] == "injury-method [scoped] max_pain, [regions.calf]"
    other_part = _floor(_item(pattern=SCOPED, part="knee"))
    assert other_part["level"] == "refuse"
    assert other_part["restrictions"][0]["missing_rule"] == "injury-method [regions.knee]"


def test_pain_above_the_kb_maximum_rests_the_whole_day():
    floor = _floor(_item(pain=9, pattern={**SCOPED, "pain_movement": 9}))
    assert floor["level"] == "refuse" and "pain_scoped" not in floor["rules"]
    assert floor["restrictions"][0]["above_scoped_max"] == 8


def test_a_whole_day_complaint_beside_a_scoped_one_still_rests_the_day():
    knee = {**_item(pain=8), "id": "inj_other", "body_part": "knee"}
    floor = _floor(_item(pattern=SCOPED), knee)
    assert floor["level"] == "refuse"
    assert {"pain_7", "pain_scoped"} <= set(floor["rules"])
    assert floor["sports"]["run"]["level"] == "refuse"


# --- the explanation -------------------------------------------------------------------------


def _plan(*sessions):
    return {
        "today": [{"status": "today", **s} for s in sessions],
        "next_race": None,
        "plan_phase": None,
    }


def test_the_advice_skips_the_restricted_session_and_keeps_the_rest():
    floor = _floor(_item(pattern=SCOPED))
    text = dashboard._advice(
        "amber",
        _plan({"title": "Easy run", "sport": "Run"}, {"title": "Easy swim", "sport": "Swim"}),
        floor=floor,
    )
    assert "Skip Easy run today: it loads a complaint." in text
    assert "Easy swim" in text
    only = dashboard._advice("amber", _plan({"title": "Easy run", "sport": "Run"}), floor=floor)
    assert only.startswith("Skip Easy run today") and "Other training stays easy." in only


def test_the_restrictions_say_what_triggered_what_and_how_to_resume_in_dutch():
    floor = _floor(_item(pattern=SCOPED))
    lines = dashboard.restriction_view(floor["restrictions"], Translator("nl"))[0]["lines"]
    text = " ".join(lines)
    assert "looptrainingen en wandelingen belasten dit gebied" in text.lower()
    assert "Laat weg: calf raises, jumps." in lines
    assert "fysiotherapeut of arts" in text
    view = dashboard.restriction_view(floor["restrictions"], Translator("en"))
    english = " ".join(view[0]["lines"])
    assert "Before runs and walks return: the provoking movement hurts" in english
    assert "zwemtrainingen" in text and "fysiotherapeut" in text
    # The default title is in the reader's language; one you wrote stays as it is.
    left = {**_item(pattern=SCOPED), "side": "left"}
    for title, shown in (("Left calf", "Kuit links"), (None, "Kuit links"), ("My calf", "My calf")):
        restrictions = _floor({**left, "title": title})["restrictions"]
        found = dashboard.restriction_view(restrictions, Translator("nl"))[0]
        assert found["title"] == shown and shown in " ".join(found["lines"])
        assert "Left calf" not in " ".join(found["lines"])
    strict = _floor(_item(pattern={**SCOPED, "pain_rest": 8}))
    why = dashboard._floor_reason(strict["reasons"][0], Translator("en"))
    assert why == "Pain 8/10 at rest, so rest today."


# --- the AI coach may not soften it ----------------------------------------------------------


def test_pain_signals_are_weighed_not_blocked_and_red_flags_stay_hard():
    milder = {"level": "ok", "colour": "green", "reasons": ["feels fine"], "override_reason": "x"}
    for rule in ("pain_7", "pain_scoped"):
        floor = {"level": "flag", "rules": [rule], "restricted_sessions": ["Easy run"]}
        # An autonomous AI coach may weigh the pain, with its reason on record.
        assert contract.check_safety(milder, floor, autonomous=True)["override_reason"] == "x"
        no_reason = {k: v for k, v in milder.items() if k != "override_reason"}
        with pytest.raises(contract.ContractError, match="override_reason"):
            contract.check_safety(no_reason, floor, autonomous=True)
    for rule in ("pain_worsening", "affects_movement", "sick", "red_flag_note"):
        floor = {"level": "refuse", "rules": [rule]}
        with pytest.raises(contract.ContractError, match=f"{rule} can never be softened"):
            contract.check_safety(milder, floor, autonomous=True)


def test_keeping_a_restricted_session_needs_a_reason():
    floor = {"level": "flag", "rules": ["pain_scoped"], "restricted_sessions": ["Easy run"]}
    keep = [{"title": "easy run", "decision": "keep"}]
    assert contract.check_restricted_sessions(keep, floor)
    why = [{"title": "easy run", "decision": "keep", "note": "legs only, spares the shoulder"}]
    assert not contract.check_restricted_sessions(why, floor)
    skipped = [{"title": "Easy run", "decision": "skip"}]
    assert not contract.check_restricted_sessions(skipped, floor)
    adapted = [{"title": "Easy run", "decision": "adjust"}, {"title": "Swim", "decision": "keep"}]
    assert not contract.check_restricted_sessions(adapted, floor)


# --- registration ----------------------------------------------------------------------------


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


def test_a_pattern_is_stored_and_unknown_stays_null(engine):
    out = journal.log_injury(
        engine,
        today=TODAY,
        body_part="calf",
        side="left",
        pattern={**SCOPED, "character": ["sharp"], "pain_rest": 0},
    )
    assert out["latest_pain"] == 8  # the maximum follows from the pattern
    latest = out["latest"]
    assert latest["pain_rest"] == 0  # a real 0 stays 0
    assert latest["timing"] == "during"
    assert latest["pain_night"] is False  # an explicit "no" stays a no
    assert "pain_exercise" not in latest and "course" not in latest  # unknown: left out
    with engine.connect() as conn:
        row = conn.execute(select(injury_log)).mappings().one()
    assert row["pain_exercise"] is None and row["pain_after"] is None and row["course"] is None
    assert row["pain_rest"] == 0 and row["character"] == ["sharp"]


def test_the_old_way_of_logging_is_unchanged(engine):
    out = journal.log_injury(
        engine, today=TODAY, body_part="knee", side="right", pain=4, timing="after"
    )
    latest = out["latest"]
    assert latest["pain"] == 4 and latest["timing"] == "after"
    assert not set(latest) & set(journal.PATTERN_FIELDS)
    assert out["injury_method"]["region"] is None  # no KB article


def test_pattern_validation(engine):
    with pytest.raises(ValueError, match="cannot be lower"):
        journal.log_injury(
            engine, today=TODAY, body_part="calf", pain=5, pattern={"pain_movement": 8}
        )
    with pytest.raises(ValueError, match="frequency must be one of"):
        journal.log_injury(
            engine, today=TODAY, body_part="calf", pain=5, pattern={"frequency": "sometimes"}
        )
    with pytest.raises(ValueError, match="unknown pain field"):
        journal.log_injury(engine, today=TODAY, body_part="calf", pain=5, pattern={"pain_max": 5})
    with pytest.raises(ValueError, match="pain_night is true or false"):
        journal.log_injury(
            engine, today=TODAY, body_part="calf", pain=5, pattern={"pain_night": "yes"}
        )


def test_the_kb_article_drives_the_assessment_end_to_end(engine):
    journal.log_injury(engine, today=TODAY, body_part="calf", side="left", pattern=SCOPED)
    before = safety_floor.evaluate({"injuries": journal.injuries(engine, TODAY), "tags": []})
    assert before["level"] == "refuse"  # no article yet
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
    after = safety_floor.evaluate({"injuries": journal.injuries(engine, TODAY), "tags": []})
    assert after["level"] == "flag" and after["sports"]["run"]["level"] == "refuse"


# --- reassessment ----------------------------------------------------------------------------


def test_the_injury_fingerprint_of_an_old_entry_does_not_change():
    old = ("inj_1", TODAY, 4, "rest", False, *([None] * len(journal.PATTERN_FIELDS)))
    assert triggers._pain_row(old) == ("inj_1", TODAY, 4, "rest", False)
    new = ("inj_1", TODAY, 4, "rest", False, 1, *([None] * (len(journal.PATTERN_FIELDS) - 1)))
    assert triggers._pain_row(new) != triggers._pain_row(old)


def test_skips_from_an_older_reading_are_marked_to_reconsider_never_undone(engine):
    journal.log_injury(engine, today=TODAY - timedelta(days=1), body_part="calf", pain=8)
    _plan_with_skips(engine, datetime(2026, 9, 24, 12, tzinfo=UTC))
    # A newer entry: short, intermittent, movement-specific.
    journal.log_injury(engine, today=TODAY, body_part="calf", pattern=SCOPED)
    floor = {"level": "flag", "sports": {"run": {"level": "refuse", "rules": ["pain_scoped"]}}}
    found = injury_reassess.skips_to_reconsider(engine, TODAY, floor)
    # The AI coach's swim skip; its run skip still rests; the athlete's own skip is his.
    assert [f["title"] for f in found] == ["Easy swim"]
    assert found[0]["reconsider"] is True and found[0]["skipped_by"] == "ai:runner"
    with engine.connect() as conn:
        statuses = set(conn.execute(select(plan_session.c.status)).scalars())
    assert statuses == {"skipped"}  # nothing is put back
    whole_day = {"level": "refuse", "sports": {}}
    assert injury_reassess.skips_to_reconsider(engine, TODAY, whole_day) == []


def _plan_with_skips(engine, at):
    with engine.begin() as conn:
        conn.execute(
            plan.insert().values(
                id="plan_t",
                subject_id=1,
                name="Test plan",
                start=TODAY - timedelta(days=30),
                status="active",
                current_version=3,
                updated_at=at,
            )
        )
        for n, session_id, author in (
            (1, "ses_swim", "ai:runner"),
            (2, "ses_run", "ai:runner"),
            (3, "ses_own", "portal"),
        ):
            conn.execute(
                plan_version.insert().values(
                    plan_id="plan_t",
                    n=n,
                    created_at=at,
                    author=author,
                    reason="calf pain",
                    summary={"skip": session_id},
                )
            )
            conn.execute(
                plan_session.insert().values(
                    id=session_id,
                    plan_id="plan_t",
                    date=TODAY + timedelta(days=1),
                    sport={"ses_swim": "Swim", "ses_run": "Run", "ses_own": "Ride"}[session_id],
                    name={"ses_swim": "Easy swim", "ses_run": "Easy run", "ses_own": "Long ride"}[
                        session_id
                    ],
                    workout={},
                    status="skipped",
                    version=n,
                )
            )
