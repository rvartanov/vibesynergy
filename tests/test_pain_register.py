"""One meaning for a pain score and for the load flag on every screen and path (#684).

Pain 3/10 has no diary warning (that starts above 3) but is named beside today's advice as
something to weigh: a deliberate difference, defined once in ``injury_assessment`` and pinned here
for each path. The ACWR flag is the same number everywhere it is read.
"""

from __future__ import annotations

from datetime import date

import pytest
from test_injury_assessment import METHOD, _item
from test_journal import engine  # noqa: F401  (the fixture)

from vibesynergy.query import dashboard, injury_assessment, journal, safety_floor

PAIN_TODAY = date(2026, 9, 28)


def test_the_register_is_the_one_definition() -> None:
    assert journal.PAIN_FLAG_ABOVE == injury_assessment.JOURNAL_WARNING_ABOVE
    assert safety_floor.THRESHOLDS["pain_flag"] == injury_assessment.DAY_FLAG_FROM
    assert safety_floor.THRESHOLDS["pain_refuse"] == injury_assessment.DAY_HIGH_FROM
    assert safety_floor.THRESHOLDS["acwr_high"] == dashboard.ACWR_HIGH


@pytest.mark.parametrize("score", [0, 2, 3, 4, 6, 7, 10])
def test_the_diary_path_follows_the_register(engine, score) -> None:  # noqa: F811
    out = journal.log_injury(
        engine, today=PAIN_TODAY, body_part="achilles", side="right", pain=score, when=PAIN_TODAY
    )
    warned = "pain_above_3" in {f["rule"] for f in out["flags"]}
    assert warned == (score > injury_assessment.JOURNAL_WARNING_ABOVE)


@pytest.mark.parametrize("score", [0, 2, 3, 4, 6, 7, 10])
def test_the_day_path_follows_the_register(score) -> None:
    # The same score through the safety floor, without the diary's warning flag at 3.
    floor = safety_floor.evaluate({"injuries": [_item(pain=score, method=METHOD)], "tags": []})
    expected = "high" if score >= 7 else "consider" if score >= 3 else "ok"
    # A score without a pattern (an old entry) is never narrowed: high pain rests the day.
    assert floor["level"] == {"ok": "ok", "consider": "ok", "high": "refuse"}[expected]
    named = [n["values"] for n in floor["notes"] if n["rule"] == "injury_open"]
    assert named == ([{"n": score}] if expected == "consider" else [])


def test_a_mild_steady_complaint_is_something_to_weigh_not_a_limit() -> None:
    """The athlete decides: the complaint is named, the day's level and reasons stay."""
    floor = safety_floor.evaluate({"injuries": [_item(pain=4, flags=("pain_above_3",))]})
    assert floor["level"] == "ok" and floor["rules"] == [] and floor["reasons"] == []
    assert "You decide" in floor["notes"][0]["key"]


@pytest.mark.parametrize("worse", ["course", "diary"])
def test_low_pain_that_gets_worse_is_not_explained_by_the_threshold(worse) -> None:
    item = _item(pain=2, flags=("worsening",) if worse == "diary" else ())
    if worse == "course":
        item["latest"]["course"] = "worse"
    floor = safety_floor.evaluate({"injuries": [item], "tags": []})
    assert set(floor["rules"]) == {"pain_worsening"}
    assert floor["level"] == "flag" and not floor["notes"]


def test_unknown_pain_is_never_read_as_none_or_flag() -> None:
    item = _item(pain=None)
    item["latest_pain"] = None
    item["latest"]["pain"] = None
    assert safety_floor.evaluate({"injuries": [item], "tags": []})["level"] == "ok"


# --- the load flag: one threshold, the same cause ----------------------------------------------


@pytest.mark.parametrize(
    ("acwr", "flagged"), [(None, False), (1.0, False), (1.5, False), (1.51, True), (2.4, True)]
)
def test_acwr_alone_only_flags(acwr, flagged) -> None:
    floor = safety_floor.evaluate({"acwr": acwr, "tags": []})
    assert ("acwr_high" in floor["rules"]) is flagged
    assert floor["level"] == ("flag" if flagged else "ok")  # never refuse or ease by itself


def test_acwr_beside_a_complaint_keeps_the_stricter_level() -> None:
    both = safety_floor.evaluate({"acwr": 1.8, "injuries": [_item(pain=8)], "tags": []})
    assert both["level"] == "refuse"
    assert {"acwr_high", "pain_7"} <= set(both["rules"])
