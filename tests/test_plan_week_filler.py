"""No session of the week's pattern goes without a word, and a fixed moment that counts
does not take the week's left-over minutes with it (#810)."""

from __future__ import annotations

from vibesynergy.query import plan_builder


def _render(day, sport, template, params):
    return {
        "date": "2027-01-04",
        "sport": sport,
        "template": template,
        "minutes": params["minutes"],
        "description": f"Main set\n- {params['minutes']}m Z2 HR",
    }


def test_one_session_takes_the_minutes_left_when_every_share_is_too_short() -> None:
    rows = [
        {"date": "2027-01-04", "sport": "run", "template": "run_easy", "minutes": 40, "role": r}
        for r in ("easy", "easy")
    ]
    out = plan_builder._counted_out(rows, {"run": 60}, _render)
    assert [(s["role"], s["minutes"]) for s in out] == [("easy", 20)]
    assert plan_builder._counted_out(rows, {"run": 75}, _render) == []


def test_a_dropped_easy_session_is_named_beyond_the_one_a_fixed_moment_stands_for() -> None:
    specs = [(day, "run", "run_easy", 30, "easy") for day in (0, 2)]
    moment = {"sport": "Run", "fixed": True}
    (named,) = plan_builder._missing_filler([moment], specs, [])
    assert (named["kind"], named["role"], named["count"], named["why"]) == (
        "dropped",
        "easy",
        1,
        "counted",
    )
    there = {"sport": "run", "role": "easy"}
    assert plan_builder._missing_filler([moment, there], specs, []) == []
    assert plan_builder._missing_filler([there], specs, [])[0]["kind"] == "missing"
