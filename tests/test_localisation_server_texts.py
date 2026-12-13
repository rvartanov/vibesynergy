"""Server display preferences and the metric values beside them, using synthetic inputs."""

import json
from datetime import date

import pytest
from test_plan_model import EVENTS, _put

from vibesynergy.coach_runner import context, functions
from vibesynergy.core import localisation
from vibesynergy.portal import prefs
from vibesynergy.query import (
    athlete_threshold,
    booklet,
    exercise_library,
    plan_export,
    plan_match,
    plan_model,
    publication_format,
    race_mirror,
    strength_load,
    units,
    workout_method,
    workout_model,
    workouts,
)


@pytest.fixture
def us(settings):
    prefs.save(settings.data_dir, {"localisation": {"region": "us"}})
    localisation.activate(settings)
    yield
    localisation.activate(None)


def test_running_threshold_and_zone_exports(runtime, us):
    assert localisation.threshold_pace(300.9, localisation.region_defaults("nl")) == "5:00/km"
    assert localisation.threshold_pace(300.9) == "8:04/mi"
    assert localisation.distance_value(1609.344) == 1

    proposed = athlete_threshold.propose_threshold(
        runtime.engine,
        sport="run",
        metric="threshold_pace",
        value=300,
        unit="s/km",
        method="manual",
    )
    athlete_threshold.confirm_threshold(runtime.engine, proposed["id"])
    day = date(2026, 11, 10)
    sections = {s["key"]: s for s in plan_export.extras(runtime.engine, day)}
    rows = sections["thresholds"]["rows"]
    assert ["run", "threshold_pace", "8:03/mi", ""] in rows
    zones = [r[2] for r in rows if "pace zone" in r[1]]
    assert zones and all("/mi" in span and "/km" not in span for span in zones)
    assert "8:03 /mi" in booklet.render(booklet.data(runtime.engine, day), "en")


def test_offline_steps_and_device_syntax(runtime, us):
    description = "Main set 2x\n- 1600mtr Z2 HR"
    _put(runtime, [*EVENTS[:2], {**EVENTS[2], "description": description}])
    plan_model.import_from_intervals(runtime.engine, prefix="race27")
    assert "0.99 mi Z2 HR" in plan_model.export_csv(runtime.engine)
    parsed = workout_model.parse_intervals(description)
    row = {"sport": "run", "workout": {"steps": parsed.steps}}
    assert "0.99 mi Z2 HR" in plan_model.session_text(row, display=True)
    assert "1.6km Z2 HR" in plan_model.session_text(row)
    assert workout_model.parse_intervals(plan_model.session_text(row)).steps == parsed.steps
    assert parsed.steps[0]["steps"][0]["distance_m"] == 1600


def test_publication_weather_and_stats(us):
    fmt = publication_format
    assert fmt.weather_line(None, 10, 18) == "🌡️ 50°F, 11 mph"
    assert "32-50°F" in fmt.stats_lines({"temp_min": 0, "temp_max": 10})[0]
    assert "50°F" in fmt.strava_stats_lines({"temp_avg": 10})[0]
    assert "10°C" in fmt.strava_stats_lines({"temp_avg": 10}, temperature="c")[0]


def test_coach_activity_and_plan_context(runtime, us):
    athlete = context._athlete(runtime, date(2026, 11, 10), {})
    assert athlete["profile"]["localisation"]["distance"] == "mi"
    assert "declared units" in athlete["profile"]["unit_guidance"]
    row = {"avg_speed": 1609.344 / 480, "distance_m": 1609.344}
    shown = units.presentation("running", row)
    assert (shown["distance"], shown["pace_or_speed"]) == ("1.00 mi", "8:00/mi")
    assert units.speed_text("cycling", 10) == "22.4 mph"
    assert units.speed_text("rowing", 4) == "2:05/500m"
    assert "1.00 mi" in plan_match.done_line({"done_by": [{"sport": "running", **row}]})
    (bucket,) = context._volume({"buckets": [row]})
    assert bucket["mi"] == 1 and "km" not in bucket

    facts = functions.race_facts({"extra": {"distance": 10000}}, "run")
    race = {"value": "race", "name": "Test race", "date": "2026-11-10", **facts}
    text = functions.plan_describe({"goal": "race"}, {"options": {"goal": [race]}})
    assert "afstand 6.21 mi" in text
    assert race["distance_km"] == 10 and row["distance_m"] == 1609.344


def test_mirrored_race_description(us):
    assert race_mirror.description({"distance_m": 10000}) == "Distance: 6.21 mi"


def test_gear_warning_uses_miles_but_reports_metric_total(runtime, us):
    runtime.raw.put(
        source="strava",
        dataset="gear",
        item_key="current",
        payload=json.dumps({"g1": {"distance": 820000}}).encode(),
        content_type="application/json",
    )
    (item,) = workouts.gear(runtime.engine, runtime.raw, date(2026, 11, 10))["gear"]
    assert item["warning"] == "510 mi: past the usual 373-497 mi for running shoes"
    assert item["total_km"] == 820 and item["life_km"] == 800


def test_strength_load_explanation_and_device_tokens(us):
    day = date(2026, 11, 10)
    history = strength_load.History(day)
    history.records["back_squat"] = [strength_load.Record("back_squat", day, 60, 5, 2, "session")]
    method = strength_load.load(None)
    library = exercise_library.load(None)
    for exercise in ("back_squat", "goblet_squat"):
        result = strength_load.suggest(method, library, history, exercise, reps=8)
        assert "132.3 lb" in result["why"] and "11/10/2026" in result["why"]
        assert result["from"]["weight_kg"] == 60
        assert result["tokens"].startswith(f"weight={result['weight_kg']:g}kg ")


def test_race_pace_cue_uses_seconds_per_mile(us):
    entry = {"race_pace": ["10k"], "offset_s_km": -5}
    assert localisation.pace_offset(5) == "+8.0 s/mi"
    assert workout_method.annotation(entry, "en") == "10k race pace -8.0 s/mi"
    assert entry["offset_s_km"] == -5


def test_unconfigured_install_keeps_original_server_text(settings):
    localisation.activate(settings)
    try:
        assert localisation.configured() is None
        shown = units.presentation("running", {"distance_m": 12345})
        assert shown["distance"] == "12.35 km"
        assert race_mirror.description({"distance_m": 12345}) == "Distance: 12.345 km"
        assert localisation.pace_offset(-5) == "-5 s/km"
        prefs.save(settings.data_dir, {"localisation": {"region": "nl"}})
        assert localisation.configured() == localisation.region_defaults("nl")
        assert units.presentation("running", {"distance_m": 12345})["distance"] == "12,35 km"
    finally:
        localisation.activate(None)
