"""A workout whose Garmin copy has no Garmin figures (an indoor app such as MyWhoosh uploads
the ride to Garmin Connect without a training effect) is still published: with Strava's own
figures, or the activity's own basics when there are none anywhere. Synthetic data only."""

from dataclasses import replace

from test_evidence import put
from test_publication import garmin_activity
from test_publication_icu import offline, providers, strava_only  # noqa: F401
from test_publication_targets import FakeStrava

from vibesynergy.query import annotations, publication, publication_format


def no_figures(**changes):
    """A Garmin copy uploaded by an indoor app: no training effect, load or temperatures."""
    return replace(
        garmin_activity(),
        name="MyWhoosh ride",
        sport="virtual_ride",
        aerobic_te=None,
        anaerobic_te=None,
        training_load=None,
        extra={},
        **changes,
    )


def test_a_garmin_copy_without_figures_takes_stravas_figures(runtime, monkeypatch):
    providers(monkeypatch, FakeStrava())
    put(runtime, "garmin", no_figures())
    put(runtime, "strava", strava_only())
    block = annotations.preview(runtime, "garmin:1", language="nl")
    assert block["state"] == "preview" and block["stats_source"] == "strava"
    assert any("Relatieve inspanning: 42" in line for line in block["stats"])
    item = publication.preview(runtime, "garmin:1", "strava", language="nl")
    assert item["state"] == "ready"
    assert "Arbeid: 655 kJ" in item["owned_block"]


def test_no_figures_anywhere_publishes_the_activitys_basics(runtime, monkeypatch):
    providers(monkeypatch, FakeStrava())
    put(runtime, "garmin", no_figures(elapsed_s=3600, moving_s=3600, distance_m=30000))
    put(runtime, "strava", replace(strava_only(), extra={"trainer": True}))
    block = annotations.preview(runtime, "garmin:1", language="nl")
    assert block["state"] == "preview" and block["stats_source"] == "activity"
    assert any(line.endswith("Tijd: 1:00:00") for line in block["stats"]), block["stats"]
    assert any("Afstand: 30.00 km" in line for line in block["stats"]), block["stats"]
    item = publication.preview(runtime, "garmin:1", "strava", language="nl")
    assert item["state"] == "ready"


def test_basics_leave_out_what_is_missing_or_not_sane():
    lines = publication_format.activity_stats_lines(
        {
            "sport": "virtual_ride",
            "elapsed_s": 1800,
            "distance_m": 0,
            "avg_hr": 400,
            "avg_power": 180,
        },
        "en",
    )
    assert lines == ["⏱️ Time: 30:00", "🚴 Avg power: 180 W"]
    assert publication_format.activity_stats_lines({}, "en") == []
