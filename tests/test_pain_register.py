"""One meaning for a pain score and for the load flag on every screen and path (#684).

Pain 3/10 has no diary warning (that starts above 3) but keeps today's hard work off in the
day's assessment: a deliberate difference, defined once in ``injury_assessment`` and pinned here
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


@pytest.mark.parametrize(
    ("score", "diary", "day"),
    [
        (None, False, "ok"),
        (0, False, "ok"),
        (2, False, "ok"),
        (3, False, "flag"),
        (4, True, "flag"),
        (6, True, "flag"),
        (7, True, "high"),
        (10, True, "high"),
    ],
)
def test_pain_meaning_per_score(score, diary, day) -> None:
    meaning = injury_assessment.pain_meaning(score)
    assert (meaning["diary_warning"], meaning["day"]) == (diary, day)


@pytest.mark.parametrize("score", [0, 2, 3, 4, 6, 7, 10])
def test_the_diary_path_follows_the_register(engine, score) -> None:  # noqa: F811
    out = journal.log_injury(
        engine, today=PAIN_TODAY, body_part="achilles", side="right", pain=score, when=PAIN_TODAY
    )
    warned = "pain_above_3" in {f["rule"] for f in out["flags"]}
    assert warned == injury_assessment.pain_meaning(score)["diary_warning"]


@pytest.mark.parametrize("score", [0, 2, 3, 4, 6, 7, 10])
def test_the_day_path_follows_the_register(score) -> None:
    # The same score through the safety floor, without the diary's warning flag at 3.
    floor = safety_floor.evaluate({"injuries": [_item(pain=score, method=METHOD)], "tags": []})
    expected = injury_assessment.pain_meaning(score)["day"]
    # A score without a pattern (an old entry) is never narrowed: high pain rests the day.
    assert floor["level"] == {"ok": "ok", "flag": "flag", "high": "refuse"}[expected]


def test_three_is_explained_as_a_step_before_the_diary_warning() -> None:
    floor = safety_floor.evaluate({"injuries": [_item(pain=3)], "tags": []})
    assert floor["rules"] == ["injury_warning"]
    reason = floor["reasons"][0]
    assert "{flag}" in reason["key"] and reason["values"] == {"n": 3, "flag": 3}
    four = safety_floor.evaluate({"injuries": [_item(pain=4, flags=("pain_above_3",))]})
    assert four["reasons"][0]["key"] == "An open complaint means keeping hard work easy."


@pytest.mark.parametrize("worse", ["course", "diary"])
def test_low_pain_that_gets_worse_is_not_explained_by_the_threshold(worse) -> None:
    item = _item(pain=2, flags=("worsening",) if worse == "diary" else ())
    if worse == "course":
        item["latest"]["course"] = "worse"
    floor = safety_floor.evaluate({"injuries": [item], "tags": []})
    assert set(floor["rules"]) == {"injury_warning", "pain_worsening"}
    assert floor["reasons"][0]["key"] == "An open complaint means keeping hard work easy."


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
