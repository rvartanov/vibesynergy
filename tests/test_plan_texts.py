"""The plan builder's warnings follow the athlete's language (#273); Dutch stays as stored."""

from __future__ import annotations

from typing import Any

import pytest

from vibesynergy.query import plan_builder, plan_changes, plan_preferences, plan_texts

WEEKS = ["2026-03-02", "2026-03-09"]


def _flags() -> list[dict[str, Any]]:
    below = {"run": [("2026-03-02", 300.0), ("2026-03-09", 240.0)]}
    weeks = [
        {
            "start": "2026-03-02",
            "checks": [{"kind": "dropped", "sport": "run", "role": "key1", "why": "hard_days"}],
        }
    ]
    mob = {"per_week": 2, "minutes": 15, "placement": "after_easy"}
    return [
        *plan_builder.completeness_notes(weeks, 3, below),
        {
            "kind": "mobility",
            **mob,
            "from_method": list(plan_builder.MOBILITY_KEYS),
            "text": plan_builder.mobility_text(mob, list(plan_builder.MOBILITY_KEYS)),
        },
        {
            "kind": "core",
            **mob,
            "from_method": ["minutes"],
            "text": plan_builder.core_text(mob, ["minutes"]),
        },
        {
            "kind": "setting",
            "setting": "taper_weeks",
            "chosen": 3,
            "used": 1,
            "race": "Test Marathon",
        },
        {
            "kind": "setting",
            "setting": "core.per_week",
            "from_method": 2,
            "placement": "after_easy",
            "days": None,
            "used": 1,
            "weeks": 2,
            "text": "Core en stabiliteit 2 keer per week, zoals je methode zegt (na een rustige "
            "training), paste in 2 weken niet: daar minder, minstens 1 keer.",
        },
    ]


def test_dutch_is_the_stored_text():
    flags = _flags()
    dutch = plan_changes._warnings(flags, "nl")  # pyright: ignore[reportPrivateUsage]
    assert dutch == plan_changes._warnings(flags)  # pyright: ignore[reportPrivateUsage]
    assert [w["text"] for w in dutch if w["kind"] != "setting"] == [
        f["text"] for f in flags if f["kind"] != "setting"
    ]
    assert "Je gekozen afbouw van 3 weken paste niet vóór Test Marathon" in dutch[-2]["text"]


def test_english_warnings_have_no_dutch_and_no_kb_keys():
    english = plan_changes._warnings(_flags(), "en")  # pyright: ignore[reportPrivateUsage]
    kinds = [w["kind"] for w in english]
    assert kinds == ["relocated", "incomplete", "limits", "mobility", "core", "setting", "setting"]
    texts = [w["text"] for w in english]
    assert texts[0].startswith("3 sessions could not go on their day")
    assert "key session running did not fit anywhere (the hard-day rule)" in texts[1]
    assert "Weeks of 02-03-2026." in texts[1]
    assert texts[2].startswith("Your hours target is higher than the sessions can hold in 2 weeks")
    assert "running up to 5.0 h under the target (02-03-2026, 09-03-2026)" in texts[2]
    assert texts[3] == (
        "Mobility: 2 per week, 15 minutes, after an easy session. "
        "This is the training method's default."
    )
    assert "From the training method: length." in texts[4]
    assert (
        texts[5] == "Your chosen taper of 3 weeks did not fit before Test Marathon: 1 week instead."
    )
    assert texts[6].startswith("Core and stability 2 per week, as your method says (after an easy")
    for text in texts:
        for dutch in (" je ", "Je ", " de ", "sessie ", "uur", " weken ", "[", "kennisbank"):
            assert dutch not in text.replace("knowledge base", ""), (dutch, text)


def test_one_session_is_singular_in_english():
    text = plan_texts.text({"kind": "relocated", "count": 1, "text": "x"}, "en")
    assert text.startswith("1 session could not go on its day")
    assert "and is on another free day" in text


def test_a_flag_without_its_values_keeps_the_stored_text():
    old = {"kind": "incomplete", "problem": "dropped", "text": "Oude tekst."}
    assert plan_texts.text(old, "en") == "Oude tekst."
    assert plan_texts.text({"kind": "limits", "text": "Oud."}, "en") == "Oud."


@pytest.mark.parametrize("problem", sorted(plan_builder.PROBLEM_TEXT))
def test_every_problem_has_english(problem: str):
    assert problem in plan_texts.PROBLEM


def test_every_why_and_role_has_english():
    assert set(plan_builder.WHY_TEXT) == set(plan_texts.WHY)
    assert set(plan_builder.ROLE_TEXT) == set(plan_texts.ROLE)
    assert set(plan_builder.SPORT_TEXT) == set(plan_texts.SPORT)
    assert set(plan_builder.PLACEMENT_TEXT) | set(plan_builder.CORE_PLACEMENT_TEXT) <= set(
        plan_texts.PLACEMENT
    )


def test_plan_language_follows_the_portal_choice(tmp_path):
    from vibesynergy.portal import prefs

    assert plan_changes.plan_language(tmp_path) == "nl"
    prefs.save(tmp_path, {"language": "en"})
    assert plan_changes.plan_language(tmp_path) == "en"
    prefs.save(tmp_path, {"language": "auto"})
    assert plan_changes.plan_language(tmp_path) == "nl"


# --- rules, blocks, floors and the entry text (#273, second slice) -------------------------

DUTCH_WORDS = (" je ", "Je ", " de ", "De ", "sessie ", " weken ", "kennisbank", "wedstrijd")


def _no_dutch(text: str) -> None:
    for dutch in DUTCH_WORDS:
        assert dutch not in text.replace("knowledge base", ""), (dutch, text)


def _rule_flags() -> list[dict[str, Any]]:
    rules = [f"races.A.{k}" for k in plan_builder.RACE_RULE_TEXT if k != "minutes_per_km"]
    rules.append("race_length.minutes_per_km")
    flags = [plan_builder.race_rule_note(rule) for rule in rules]
    flags += [
        {"kind": "kb_rule_missing", "rule": r, "text": t}
        for r, t in plan_builder.TEST_RULE_TEXT.items()
    ]
    flags += [
        {
            "kind": "kb_rule_missing",
            "rule": rule,
            "text": plan_builder._missing_text(rule),  # pyright: ignore[reportPrivateUsage]
        }
        for rule in ("mobility", "mobility.rotation.run")
    ]
    flags += [
        {
            "kind": "kb_rule_missing",
            "rule": rule,
            "text": plan_builder._core_missing_text(rule),  # pyright: ignore[reportPrivateUsage]
        }
        for rule in ("core", "core.rotation.ride")
    ]
    flags += [
        {"kind": "kb_rule_missing", "rule": r, "text": "Nederlands."}
        for r in (
            "limits",
            "limits.run.key1",
            "limits.run.easy",
            "limits.run.long.grow.step",
            "race_sim.long_share",
        )
    ]
    return flags


def test_every_rule_text_has_english():
    assert set(plan_builder.RACE_RULE_TEXT) == set(plan_texts.RACE_RULE)
    assert set(plan_builder.TEST_RULE_TEXT) == set(plan_texts.TEST_RULE)


def test_missing_rules_follow_the_language_and_dutch_is_stored():
    flags = _rule_flags()
    dutch = plan_changes._warnings(flags, "nl")  # pyright: ignore[reportPrivateUsage]
    assert [w["text"] for w in dutch] == [f["text"] for f in flags]
    english = plan_changes._warnings(flags, "en")  # pyright: ignore[reportPrivateUsage]
    assert len(english) == len(flags)
    for flag, warning in zip(flags, english, strict=True):
        assert warning["text"] != flag["text"], flag["rule"]
        _no_dutch(warning["text"])
        assert "{" not in warning["text"]
    by_rule = {f["rule"]: w["text"] for f, w in zip(flags, english, strict=True)}
    assert by_rule["races.A.long_share"].startswith(
        "The knowledge base does not say how much of the long session stays in the week of a A race"
    )
    assert "no mobility sessions" in by_rule["mobility.rotation.run"]
    assert "no core sessions" in by_rule["core"]
    assert "key sessions together, limits.run.key" in by_rule["limits.run.key1"]
    assert (
        "long running session (limits.run.long.grow.step)" in by_rule["limits.run.long.grow.step"]
    )


def test_a_rule_without_text_or_unknown_keeps_what_is_stored():
    assert plan_texts.text({"kind": "kb_rule_missing", "rule": "blocks"}, "en") is None
    old = {"kind": "kb_rule_missing", "rule": "unknown.rule", "text": "Oud."}
    assert plan_texts.text(old, "en") == "Oud."


def test_blocks_methods_and_floors_in_english():
    race = {"title": "Test Marathon", "priority": "B", "sport": "run"}
    flags = [
        {"kind": "block", "reason": "sport", "race": {**race, "sport": "triathlon"}, "text": "x"},
        {"kind": "block", "reason": "distance", "race": race, "text": "x"},
        {"kind": "block", "reason": "accepted", "race": race, "text": "x"},
        {
            "kind": "block",
            "reason": "weeks",
            "reasons": ["weeks", "hours"],
            "race": race,
            "choices": [{"choice": "accept"}],
            "text": "x",
        },
        {"kind": "method", "rule": "method", "missing": ["b", "a"], "name": "Test", "text": "x"},
    ]
    texts = [w["text"] for w in plan_changes._warnings(flags, "en")]  # pyright: ignore
    assert texts[0].startswith("Test Marathon (B) is a triathlon: the plan makes no block")
    assert texts[1].startswith("Test Marathon has no distance")
    assert "you accept that risk" in texts[2]
    assert texts[3].startswith(
        "Test Marathon (B): the weeks until the race and your hours per week are too tight"
    )
    assert texts[4] == (
        "The method Test lacks in the knowledge base: a, b; those sessions are not in the plan."
    )
    assert plan_changes._warnings(flags, "nl")[3]["choices"] == [  # pyright: ignore
        {"choice": "accept"}
    ]
    floor = {"kind": "recent_floor", "sports": ["run", "swim"], "text": "x"}
    assert plan_texts.text(floor, "en").startswith("The first weeks keep running, swimming")


def test_the_builder_blocks_have_english_for_every_reason():
    from vibesynergy.query import race_blocks

    race = {"title": "Test Race", "priority": "B", "sport": "run"}
    block = {
        "race": race,
        "goal": "finish",
        "fits": True,
        "short_weeks": [1],
        "needed_ratio": 1.4,
        "eased_specific": True,
        "specific_per_week": 2,
        "has_finish": True,
        "key": "k",
    }
    (flag,) = race_blocks.finish_notes([block], {"hours_max": 8, "hours_min": 6})
    english = plan_texts.text(flag, "en")
    assert english and "too tight for the whole block" in english
    _no_dutch(english)


def test_the_entry_text_and_unused_preferences_follow_the_language():
    from vibesynergy.query import plan_revision

    flags = [
        {"kind": "no_clear_cause"},
        {"kind": "large_beyond_horizon"},
        {"kind": "setting", "setting": "hours_min", "chosen": 6, "used": 4.5},
        {"kind": "setting", "setting": "x.y", "chosen": 1, "used": 2},
        {"kind": "interrupted"},
        {"kind": "kb_rule_missing", "rule": "blocks"},
        {"kind": "kb_rule_missing", "rule": "tests.retest_weeks", "text": "Nederlands."},
    ]
    dutch = plan_revision._entry_text("Reden", flags)  # pyright: ignore[reportPrivateUsage]
    assert dutch == plan_revision._entry_text("Reden", flags, "nl")  # pyright: ignore
    assert "Zonder duidelijke aanleiding." in dutch and "Nederlands." in dutch
    english = plan_revision._entry_text("Reden", flags, "en")  # pyright: ignore
    lines = english.split("\n")
    assert lines[1:3] == ["No clear cause.", "Large change beyond the horizon."]
    assert lines[3].startswith("Your chosen minimum of 6 h")
    assert lines[4] == "Your chosen setting x.y (1) did not fit: 2 instead."
    assert lines[5].startswith("Interrupted: a newer change came first")
    assert lines[6] == "Rule missing in the season method: blocks."
    assert lines[7].startswith("The knowledge base does not say after how many weeks")
    before = {"doubles": True, "mobility": {"on": True, "per_week": 2}}
    dutch_w = plan_changes._unused_preferences(before, {})  # pyright: ignore
    english_w = plan_changes._unused_preferences(before, {}, "en")  # pyright: ignore
    assert dutch_w[0]["text"].startswith("Niet meer gebruikt in de schemabouwer: twee sessies")
    assert english_w[0]["text"] == (
        "No longer used in the plan builder: two sessions on one day, "
        "mobility: how often and when; this change removes them."
    )
    assert set(plan_preferences.UNUSED_LABEL) == set(plan_preferences.UNUSED_LABEL_EN)
