"""The sport family of a plan session or an activity (#686 U03); synthetic sport names."""

import pytest

from vibesynergy.query import plan


@pytest.mark.parametrize(
    ("sport", "family"),
    [
        ("running", "run"),
        ("trail_running", "run"),
        ("trail", "run"),
        ("Trail", "run"),
        ("treadmill_running", "run"),
        ("trail_walking", "walk"),
        ("trail_hiking", "walk"),
        ("trail_cycling", "ride"),
        ("virtual_ride", "ride"),
        ("indoor_cycling", "ride"),
        ("walking", "walk"),
        ("hiking", "walk"),
        ("open_water_swimming", "swim"),
        ("lap_swimming", "swim"),
        ("strength_training", "strength"),
        ("pilates", "pilates"),
        ("yoga", "mobility"),
        # No family: nothing is guessed for these.
        ("rowing", None),
        ("multisport", None),
        ("unknown_made_up_sport", None),
        ("", None),
        (None, None),
    ],
)
def test_family_of_a_sport(sport, family):
    assert plan.family(sport) == family


def test_a_pilates_class_typed_yoga_stays_pilates_and_reports_under_core():
    item = {"sport": "Yoga", "title": "Pilates mat class"}
    assert plan.item_family(item) == "pilates"
    assert plan.report_family("pilates") == "core"
    # A session of the plan keeps its Garmin block in extra until the plan is put together.
    block = {"description": "- 45m Pilates mat work"}
    assert (
        plan.item_family({"sport": "Yoga", "title": "Evening class", "extra": block}) == "pilates"
    )
    assert plan.item_family({"sport": "Yoga", "title": "Mobility flow"}) == "mobility"


def test_the_sport_code_wins_over_words_in_the_title():
    # Only a Yoga-typed session is looked at for Pilates; a run titled Pilates is a run.
    assert plan.item_family({"sport": "running", "title": "Pilates day"}) == "run"
    assert plan.item_family({"sport": "trail_cycling", "title": "Trail run"}) == "ride"
