"""Energy availability and taper wording stays within what the sources support (#683)."""

from __future__ import annotations

import re

from vibesynergy.query import kb_language, kb_seeds

SEEDS = {s.slug: s for s in kb_seeds.load()}


def _grades(slug: str) -> dict[str, str]:
    return {r["id"]: r["grade"] for r in SEEDS[slug].rules}


def _english(slug: str) -> str:
    return kb_language.split(SEEDS[slug].body_md)["en"]


def test_both_articles_have_dutch_and_english_text() -> None:
    for slug in ("evidence-red-s", "evidence-tapering"):
        assert not SEEDS[slug].en_pending
        assert "en" in kb_language.languages(SEEDS[slug].body_md)


def test_energy_availability_is_no_single_cutoff() -> None:
    for text in (SEEDS["evidence-red-s"].body_md, _english("evidence-red-s")):
        assert "30 kcal" in text
        assert re.search(r"continu|diagnos", text)
    nl = kb_language.split(SEEDS["evidence-red-s"].body_md)["nl"]
    assert "<30 kcal" not in nl
    assert "<30 kcal" not in _english("evidence-red-s")
    reds1 = next(r for r in SEEDS["evidence-red-s"].rules if r["id"] == "REDS-1")
    assert "geen eetinstructie" in reds1["text"]


def test_taper_separates_evidence_method_and_individual_choice() -> None:
    english = _english("evidence-tapering")
    for heading in (
        "What the research shows",
        "What is a method choice",
        "What the athlete adjusts",
    ):
        assert heading in english
    assert "41\u201360" in english and "21 days" in english
    assert "\u221240\u201360" not in english


def test_taper_rules_keep_their_grades() -> None:
    grades = _grades("evidence-tapering")
    assert grades == {"TAPER-1": "A", "TAPER-2": "C", "TAPER-3": "C", "TAPER-4": "C"}


def test_long_c_race_keeps_the_extra_rest_days_in_the_rule_manifest() -> None:
    rule = next(r for r in SEEDS["evidence-tapering"].rules if r["id"] == "TAPER-3")
    assert "\u22653 u" in rule["text"] and "ULTRA-1" in rule["text"]
    assert {"TAPER-3", "TAPER-4"} <= kb_seeds.product_rule_ids()
