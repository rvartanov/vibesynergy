"""#789: key sessions build up over the load weeks of a phase, by the season method's
``[progression]``. Synthetic data only."""

from __future__ import annotations

from pathlib import Path

import pytest

from vibesynergy.query import season_method, workout_library, workout_method

RULES = season_method.parse(
    (Path(__file__).parents[1] / "docs/kb/season-method.md").read_text(encoding="utf-8")
)["progression"]


@pytest.mark.parametrize("template", sorted(RULES))
def test_every_rule_fits_its_template(template: str) -> None:
    """A rule of a workout-method template names its parameters, with steps that never go
    down; ``share`` only for a template with a ``scale``."""
    method = workout_method.seed_method()
    for name, values in RULES[template].items():
        assert values == sorted(values)
        if not method.has(template):
            continue  # a training method's own template
        if name == "share":
            assert method.values(template).get("scale")
        else:
            assert name in workout_library.defaults(template, method)


def test_the_steps_count_back_from_the_end_of_the_phase() -> None:
    rule = {"reps": [3, 3, 4, 4, 5, 5]}

    def reps(left: int) -> int:
        return workout_library.progressed("run_intervals", {"reps": 4}, rule, left)["reps"]

    assert [reps(n) for n in (9, 6, 5, 3, 1)] == [3, 3, 3, 4, 5]


def test_a_session_sized_by_the_week_takes_only_a_share() -> None:
    method = workout_method.seed_method()
    params = {"reps": 10, "metres": 100}
    share = workout_library.progressed(
        "swim_css", params, {"share": [0.8, 1.0]}, 2, method, sized_by_week=True
    )
    assert share == {"reps": 8, "metres": 100}
    fixed = workout_library.progressed(
        "swim_css", params, {"reps": [6, 7]}, 1, method, sized_by_week=True
    )
    assert fixed == params


def test_no_rule_or_a_wrong_one_keeps_the_session() -> None:
    params = {"reps": 4}
    for rule in (None, {"nope": [1]}, {"reps": []}, {"reps": ["x"]}):
        assert workout_library.progressed("run_intervals", params, rule, 1) == params
