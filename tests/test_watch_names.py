"""Every step has an exercise name on the watch, never "Go" (#1066)."""

from __future__ import annotations

from datetime import date

import pytest

from vibesynergy.query import exercise_library, plan_lint, workout_library, workout_method
from vibesynergy.query import garmin_strength as gs
from vibesynergy.query.workouts import _load_catalog


def _block(text: str) -> gs.Block:
    block = gs.parse_block(text)
    assert block is not None
    return block


@pytest.mark.parametrize("lang", ["nl", "en"])
def test_no_template_has_a_step_without_a_name(lang: str) -> None:
    method = workout_method.load(None)
    seen = 0
    for template in workout_library.catalogue(lang, method):
        text = workout_library.render(template["id"], lang, method)["text"]
        if gs.MARKER not in text:
            continue
        block = _block(text)
        seen += sum(s.kind == gs.TIMED for s in block.steps)
        assert gs.name_timed(None, block) == [], template["id"]
    assert seen >= 4


def test_every_code_of_the_library_is_one_of_garmins() -> None:
    known, _ = _load_catalog()
    for entry in exercise_library.load(None).entries.values():
        near = entry.get("garmin_near")
        for code in [*(entry.get("garmin") or []), *([near] if near else [])]:
            assert tuple(code.split("/")) in known, entry["id"]


def test_a_closest_code_does_not_claim_that_exercise() -> None:
    library = exercise_library.load(None)
    assert exercise_library.watch_code(library, "Op één been staan: knie licht") == "POSE/TREE"
    assert "POSE/TREE" not in library.codes
    assert exercise_library.resolve(library, "WARM_UP/STRETCH_CALF") == "calf_wall_stretch"


def test_the_plan_check_names_a_step_that_would_show_as_go() -> None:
    row = {
        "id": "s1",
        "date": date(2026, 1, 5),
        "name": "Core",
        "workout": {
            "garmin_block": "[garmin]\nsport core\n"
            'timed time=30s "Op één been staan: rustig"\ntimed time=30s "Iets onbekends"\n'
        },
    }
    (found,) = plan_lint.check_watch_name(row, None)
    assert found["code"] == "watch_name" and found["params"]["exercise"] == "Iets onbekends"
