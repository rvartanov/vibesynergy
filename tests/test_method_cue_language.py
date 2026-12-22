"""Step cues and exercise labels of the workout methods in Dutch and English (#273)."""

from __future__ import annotations

from typing import Any

import pytest

from vibesynergy.query import (
    exercise_library,
    garmin_endurance,
    kb_seeds,
    workout_library,
    workout_method,
)

METHODS = [s for s in kb_seeds.load() if s.slug == "workout-method" or s.slug.startswith("method-")]


def _words(value: Any):
    """Every ``cue`` and ``label`` of a step or exercise (a template's own cue has no step)."""
    for table in value.values() if isinstance(value, dict) else value:
        if not isinstance(table, (dict, list)):
            continue
        step = set(table) & set(workout_method.STEP_FIELDS) if isinstance(table, dict) else set()
        if (
            isinstance(table, dict)
            and "purpose" not in table
            and (step & {"cue"} or "label" in table)
        ):
            yield table.get("label", table.get("cue"))
        yield from _words(table)


@pytest.mark.parametrize("seed", METHODS, ids=lambda s: s.slug)
def test_every_step_cue_and_label_has_both_languages(seed: kb_seeds.Seed) -> None:
    data, _errors = workout_method.parse(seed.body_md)
    one_language = [w for w in _words(data or {}) if isinstance(w, str) and w]
    assert not one_language


def test_a_translated_label_names_the_same_exercise() -> None:
    library = exercise_library.load(None)
    data, _errors = workout_method.parse(workout_method.seed_body())
    for template in (data or {}).values():
        for ex in template.get("exercises") or []:
            label = ex.get("label")
            if not label:
                continue
            code = ex["code"]
            dutch = exercise_library.resolve(library, code, label["nl"])
            assert exercise_library.resolve(library, code, label["en"]) == dutch, label["en"]


@pytest.mark.parametrize("template", ["swim_technique", "swim_endurance", "swim_css_test"])
def test_a_swim_has_the_same_watch_intensities_in_both_languages(template: str) -> None:
    method = workout_method.load(None)
    table = method.settings[workout_method.GARMIN_SWIM]
    found: dict[str, list[str | None]] = {}
    for lang in ("nl", "en"):
        v = workout_method.Values(template, method.values(template), lang, method.settings)
        params = dict(v.get("params") or {})
        steps = workout_library.BY_ID[template].build(v, **params)
        found[lang] = [
            garmin_endurance.swim_intensity(step, table) for step in workout_library._leaves(steps)
        ]
    assert found["nl"] == found["en"]


def test_an_english_strength_session_names_its_exercises_in_english() -> None:
    method = workout_method.load(None)
    english = workout_library.render("strength_aa", method=method, lang="en")["text"]
    dutch = workout_library.render("strength_aa", method=method, lang="nl")["text"]
    assert "Romanian deadlift" in english and "Easy cycling or rowing" in english
    assert "Roemeense deadlift" in dutch and "Rustig fietsen of roeien" in dutch
