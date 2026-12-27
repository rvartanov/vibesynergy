"""Plain words for the safety codes, and the check for internal names (#766)."""

from __future__ import annotations

import pytest

from vibesynergy.coach_runner import contract
from vibesynergy.query import plain_words, safety_floor


def test_every_level_and_rule_has_a_meaning_in_both_languages():
    rules = {
        "sick",
        "red_flag_note",
        "affects_movement",
        "pain_worsening",
        "pain_7",
        "pain_scoped",
        "deep_fatigue",
        "short_sleep",
        "low_readiness",
        "low_hrv",
        "sore",
        "checkin_low",
        "load_spike",
        "acwr_high",
        "tsb_deep",
    }
    assert rules >= safety_floor.HARD_RULES
    for lang in ("en", "nl"):
        assert set(plain_words.LEVEL_MEANING[lang]) == set(safety_floor.LEVELS)
        assert set(plain_words.RULE_MEANING[lang]) == rules
    assert plain_words.level_meaning("flag", "en") == "take it easy or rest, no hard training"
    assert plain_words.level_meaning("flag", "nl").startswith("rustig aan")
    assert plain_words.level_meaning("flag", "fr") == plain_words.level_meaning("flag", "en")
    assert plain_words.level_meaning("nonsense") is None
    assert plain_words.rule_meanings(["low_hrv", "unknown"], "en") == {
        "low_hrv": "heart rate variability is below your usual range"
    }


@pytest.mark.parametrize(
    "text",
    [
        "Floor is flag door de open klacht",
        "Het niveau is flag vandaag",
        "Level: refuse",
        "The safety floor says rest",
        "Je veiligheidsvloer staat op rood",
        "Zet 'ease' aan",
        "low_hrv en short_sleep wegen mee",
        "Zie settings.coach",
    ],
)
def test_internal_names_are_found(text):
    assert plain_words.internal_words(text)


@pytest.mark.parametrize(
    "text",
    [
        "Doe het rustig aan: geen zware training vandaag.",
        "Take it easy; floor exercises are fine, and a sick day is a rest day.",
        "Je benen zijn sore, dus ease off. Flag it to your physio.",
        "",
        None,
    ],
)
def test_plain_text_is_clean(text):
    assert plain_words.internal_words(text) == []


def test_the_contract_refuses_a_summary_with_internal_names():
    args = {
        "entry_type": "note",
        "for_date": None,
        "today": __import__("datetime").date(2026, 1, 5),
    }
    contract.check_write(summary="Rustig aan vandaag.", **args)
    with pytest.raises(contract.ContractError) as err:
        contract.check_write(summary="Floor is flag door de klacht.", **args)
    assert "internal names" in str(err.value)


def test_the_coach_context_carries_the_meaning_next_to_the_codes(runtime):
    rt = runtime
    """The floor in the coach inputs has the plain meaning of its level and rules."""
    from datetime import date

    from vibesynergy.coach_runner import context

    found = context._safety(rt, date(2026, 1, 5), {})
    floor = found["floor"]
    assert isinstance(floor, dict), floor
    if floor.get("level"):
        assert floor["level_meaning"] == plain_words.level_meaning(floor["level"], "nl")
        assert set(floor["rule_meanings"]) <= set(floor["rules"])
