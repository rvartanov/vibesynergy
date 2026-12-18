"""The one sport-family mapping behind plan, units and sport_types (#686 U03).

Table-driven over the Garmin type keys, the Strava sport types and the intervals.icu
activity types; synthetic spellings only."""

import pytest

from vibesynergy.query import plan, sport_family, sport_types, units

# key -> (canonical family, plan family, units family)
GARMIN = {
    "running": ("run", "run", "run"),
    "trail_running": ("run", "run", "run"),
    "treadmill_running": ("run", "run", "run"),
    "track_running": ("run", "run", "run"),
    "street_running": ("run", "run", "run"),
    "indoor_running": ("run", "run", "run"),
    "virtual_run": ("run", "run", "run"),
    "ultra_run": ("run", "run", "run"),
    "cycling": ("ride", "ride", "cycle"),
    "road_biking": ("ride", "ride", "cycle"),
    "mountain_biking": ("ride", "ride", "cycle"),
    "gravel_cycling": ("ride", "ride", "cycle"),
    "indoor_cycling": ("ride", "ride", "cycle"),
    "virtual_ride": ("ride", "ride", "cycle"),
    "cyclocross": ("ride", "ride", "cycle"),
    "e_bike_fitness": ("ride", "ride", "cycle"),
    "e_bike_mountain": ("ride", "ride", "cycle"),
    "recumbent_cycling": ("ride", "ride", "cycle"),
    "track_cycling": ("ride", "ride", "cycle"),
    "bmx": (None, None, "other"),
    "swimming": ("swim", "swim", "open_water_swim"),
    "lap_swimming": ("swim", "swim", "pool_swim"),
    "open_water_swimming": ("swim", "swim", "open_water_swim"),
    "walking": ("walk", "walk", "run"),
    "casual_walking": ("walk", "walk", "run"),
    "speed_walking": ("walk", "walk", "run"),
    "hiking": ("walk", "walk", "run"),
    "strength_training": ("strength", "strength", "time"),
    "fitness_equipment": ("strength", "strength", "time"),
    "yoga": ("mobility", "mobility", "time"),
    "mobility": ("mobility", "mobility", "time"),
    "pilates": ("pilates", "pilates", "time"),
    "breathwork": ("conditioning", None, "time"),
    "meditation": ("conditioning", None, "time"),
    "hiit": ("conditioning", None, "time"),
    "cardio": ("conditioning", None, "time"),
    "indoor_cardio": ("conditioning", None, "time"),
    "elliptical": ("conditioning", None, "time"),
    "rowing": ("row", None, "row"),
    "indoor_rowing": ("row", None, "row"),
    "multi_sport": ("multisport", None, "other"),
    "triathlon": ("multisport", None, "other"),
    "swimrun": ("multisport", None, "other"),
    "stair_climbing": (None, None, "other"),
    "stand_up_paddleboarding_v2": (None, None, "other"),
    "kayaking_v2": (None, None, "other"),
    "resort_skiing_snowboarding_ws": (None, None, "other"),
    "cross_country_skiing_ws": (None, None, "other"),
    "other": (None, None, "other"),
    "unknown": (None, None, "other"),
}
STRAVA = {
    "Run": ("run", "run", "run"),
    "TrailRun": ("run", "run", "run"),
    "VirtualRun": ("run", "run", "run"),
    "Ride": ("ride", "ride", "cycle"),
    "VirtualRide": ("ride", "ride", "cycle"),
    "MountainBikeRide": ("ride", "ride", "cycle"),
    "GravelRide": ("ride", "ride", "cycle"),
    "EBikeRide": ("ride", "ride", "cycle"),
    "EMountainBikeRide": ("ride", "ride", "cycle"),
    "Handcycle": ("ride", "ride", "cycle"),
    "Swim": ("swim", "swim", "open_water_swim"),
    "Walk": ("walk", "walk", "run"),
    "Hike": ("walk", "walk", "run"),
    "WeightTraining": ("strength", "strength", "time"),
    "Crossfit": (None, None, "other"),
    "HighIntensityIntervalTraining": ("strength", "strength", "time"),
    "Workout": (None, None, "other"),
    "Yoga": ("mobility", "mobility", "time"),
    "Pilates": ("pilates", "pilates", "time"),
    "Elliptical": ("conditioning", None, "time"),
    "Rowing": ("row", None, "row"),
    "VirtualRow": ("row", None, "row"),
    "StairStepper": (None, None, "other"),
    "NordicSki": (None, None, "other"),
    "AlpineSki": (None, None, "other"),
    "Snowboard": (None, None, "other"),
    "Kayaking": (None, None, "other"),
    "Canoeing": (None, None, "other"),
    "StandUpPaddling": (None, None, "other"),
    "Surfing": (None, None, "other"),
    "Golf": (None, None, "other"),
    "Tennis": (None, None, "other"),
    "Soccer": (None, None, "other"),
    "Wheelchair": (None, None, "other"),
}
INTERVALS = {
    t: expected
    for t, expected in {
        "Run": ("run", "run", "run"),
        "TrailRun": ("run", "run", "run"),
        "VirtualRun": ("run", "run", "run"),
        "Ride": ("ride", "ride", "cycle"),
        "VirtualRide": ("ride", "ride", "cycle"),
        "MountainBikeRide": ("ride", "ride", "cycle"),
        "GravelRide": ("ride", "ride", "cycle"),
        "Swim": ("swim", "swim", "open_water_swim"),
        "OpenWaterSwim": ("swim", "swim", "open_water_swim"),
        "WeightTraining": ("strength", "strength", "time"),
        "Workout": (None, None, "other"),
        "Walk": ("walk", "walk", "run"),
        "Hike": ("walk", "walk", "run"),
        "Yoga": ("mobility", "mobility", "time"),
        "Rowing": ("row", None, "row"),
        "NordicSki": (None, None, "other"),
        "Other": (None, None, "other"),
    }.items()
}
ORDERING = {
    # "trail" is a run only when no other family's word is in the name.
    "trail": ("run", "run", "run"),
    "Trail": ("run", "run", "run"),
    "trail_walking": ("walk", "walk", "run"),
    "trail_hiking": ("walk", "walk", "run"),
    "trail_cycling": ("ride", "ride", "cycle"),
    "trail_swimming": ("swim", "swim", "open_water_swim"),
    # Pilates is its own family; Yoga is mobility; core comes before both.
    "pilates_mat": ("pilates", "pilates", "time"),
    "core_stability": ("core", "core", "time"),
    "yoga_flow": ("mobility", "mobility", "time"),
    "stretching": ("mobility", "mobility", "time"),
    # A bare "run" word still wins when a key only joins words with an underscore.
    "swim_run": ("run", "run", "run"),
    "unknown_made_up_sport": (None, None, "other"),
    "": (None, None, "other"),
    None: (None, None, "other"),
}


def _cases():
    for source, table in (
        ("garmin", GARMIN),
        ("strava", STRAVA),
        ("intervals", INTERVALS),
        ("order", ORDERING),
    ):
        for key, expected in table.items():
            yield pytest.param(key, expected, id=f"{source}:{key}")


@pytest.mark.parametrize(("sport", "expected"), list(_cases()))
def test_every_view_agrees_on_the_family(sport, expected):
    canonical, planned, shown = expected
    assert sport_family.classify(sport) == canonical
    assert plan.family(sport) == planned
    assert units.family(sport) == shown


def test_report_family_groups_pilates_under_core():
    assert plan.report_family(plan.family("pilates")) == "core"
    assert plan.report_family(plan.family("yoga")) == "mobility"


@pytest.mark.parametrize(
    ("sport", "sport_type"),
    [
        ("running", "Run"),
        ("trail_running", "TrailRun"),
        ("indoor_running", "Run"),
        ("road_biking", "Ride"),
        ("indoor_cycling", "VirtualRide"),
        ("lap_swimming", "Swim"),
        ("open_water_swimming", "OpenWaterSwim"),
        ("trail_walking", "Walk"),
        ("strength_training", "WeightTraining"),
        ("yoga", "Yoga"),
        ("pilates", "Yoga"),
        ("core_stability", "WeightTraining"),
        ("indoor_rowing", "Rowing"),
        ("Hike", "Hike"),
    ],
)
def test_sport_types_follow_the_family(sport, sport_type):
    assert sport_types.known(sport) == sport_type


@pytest.mark.parametrize("sport", ["unknown_made_up_sport", "triathlon", "meditation", "golf"])
def test_sport_types_refuse_what_has_no_type(sport):
    assert sport_types.known(sport) is None
    with pytest.raises(ValueError):
        sport_types.normalise(sport)


def test_every_sport_type_has_a_family_or_is_generic():
    for t in sport_types.TYPES:
        family = sport_family.classify(t)
        if family is None:
            assert t in ("Workout", "Other", "NordicSki")
        else:
            assert sport_family.TYPE_OF_FAMILY.get(family) is not None or family == "row"
