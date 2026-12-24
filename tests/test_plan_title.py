"""Length and distance read from a plan workout's title (#686 U02); synthetic titles."""

import pytest

from vibesynergy.query import plan, plan_title


def item(title, **extra):
    return {"title": title, "sport": "running", "extra": extra}


@pytest.mark.parametrize(
    ("title", "minutes"),
    [
        ("Duur 1 uur 30 min", 90),
        ("Duur 1 uur 30 minuten", 90),
        ("Duur 1 uur en 30 min", 90),
        ("Run 2 hours 15 minutes", 135),
        ("Run 2 hours and 15 minutes", 135),
        ("Rustig 1h30", 90),
        ("Rustig 1u30", 90),
        ("Duur 1,5 uur", 90),
        ("Run 1.5 hours", 90),
        ("Duur 90 min", 90),
        ("Easy 45 minutes", 45),
        ("Duur 1 uur", 60),
        ("Duur 1 uur 5 km", 60),
    ],
)
def test_composite_and_plain_durations(title, minutes):
    assert plan.planned_duration_s(item(title)) == minutes * 60


@pytest.mark.parametrize(
    ("title", "core_s"),
    [
        ("6 x 3 min", 1080),
        ("6x3 min", 1080),
        ("6 \u00d7 3 minuten", 1080),
        ("6 x 3,5 min", 1260),
        ("8 x 30 sec", 240),
        ("Warming-up 10 min, 6 x 3 min, uitlopen 10 min", 1080),
    ],
)
def test_a_repeat_gives_the_core_and_no_total(title, core_s):
    detail = plan.planned_duration_detail(item(title))
    assert detail["value"] is None and plan.planned_duration_s(item(title)) is None
    assert detail["core_s"] == core_s


def test_repeated_distance():
    detail = plan.planned_distance_detail(item("4 x 1 km"))
    assert detail["value"] is None and detail["core_m"] == 4000
    assert plan.planned_distance_detail(item("10 \u00d7 400 m"))["core_m"] == 4000
    # A repeat in minutes leaves a plain distance in the title alone.
    both = item("6 x 3 min over 10 km")
    assert plan.planned_distance_m(both) == 10000 and plan.planned_duration_s(both) is None


def test_distance_with_decimal_comma_and_point():
    assert plan.planned_distance_m(item("Tempoloop 13,5 km")) == 13500
    assert plan.planned_distance_m(item("Tempoloop 13.5 km")) == 13500


def test_source_and_confidence():
    assert plan.planned_duration_detail(item("Duur 90 min")) == {
        "value": 5400.0,
        "source": "title",
        "confidence": "high",
        "core_s": None,
    }
    assert plan.planned_duration_detail(item("x", duration_s=600))["source"] == "field"
    # Two lengths and no repeat: the longest, flagged as a guess.
    guess = plan.planned_duration_detail(item("Warming-up 10 min, daarna 1 uur kern"))
    assert guess["value"] == 3600 and guess["confidence"] == "low"
    assert plan.planned_duration_detail(item("Rustige duurloop"))["value"] is None


def test_explicit_fields_win_over_a_contradicting_title():
    contra = item("Duur 1 uur 30 min", duration_s=1800, distance_m=5000)
    assert plan.planned_duration_s(contra) == 1800
    assert plan.planned_distance_m({**contra, "title": "4 x 1 km"}) == 5000
    assert plan.planned_duration_s(item("6 x 3 min", duration_s=2700)) == 2700


@pytest.mark.parametrize(
    ("title", "seconds", "confidence"),
    [
        ("Run 1 uur 30 min of 2 uur", 7200, "low"),
        ("Run 1h30 or 45 min", 5400, "low"),
        ("Run 1 uur 30 min", 5400, "high"),
    ],
)
def test_a_composite_duration_competes_with_another_one(title, seconds, confidence) -> None:
    """#969: ``1 uur 30 min of 2 uur`` names two lengths, so the longest is a guess."""
    found = plan_title.parse_title(title).duration
    assert (found.value, found.confidence) == (seconds, confidence)
