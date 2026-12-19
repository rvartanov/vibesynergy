"""The plan builder's warnings follow the athlete's language (#273); Dutch stays as stored."""

from __future__ import annotations

from typing import Any

import pytest

from vibesynergy.query import plan_builder, plan_changes, plan_texts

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
