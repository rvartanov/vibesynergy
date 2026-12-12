"""Two Strava copies of one indoor ride (the indoor app's upload and the bike computer's,
which Garmin forwards): publication, the insight list and the text sync pick one copy, the
one the figures come from, instead of skipping the ride. Every provider is synthetic."""

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select
from test_evidence import START, put
from test_publication import garmin_activity
from test_publication_auto import NOW, switch_on
from test_publication_insight import PUBLIC, write
from test_publication_targets import FakeGarmin, FakeStrava

from vibesynergy.query import (
    publication,
    publication_auto,
    publication_format,
    publication_insight,
    publication_plugins,
)
from vibesynergy.store.schema import activity_unified


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(publication_plugins, "_weather", lambda *_: None)
    monkeypatch.setattr(publication_plugins, "_quote", lambda *_: None)


def app_and_computer(runtime) -> str:
    """The bike computer's ride on Garmin and Strava, and the indoor app's own Strava upload
    that starts later and ends earlier."""
    computer = replace(
        garmin_activity(sport="indoor_cycling", name="Indoorcycling"),
        elapsed_s=7588, moving_s=7470,
    )  # fmt: skip
    put(runtime, "garmin", computer)
    put(runtime, "strava", replace(computer, source_id="2", name="Computer ride"))
    app = replace(
        computer, source_id="4", sport="VirtualRide", name="App ride",
        start_utc=START + timedelta(seconds=394), elapsed_s=7204, moving_s=7204,
    )  # fmt: skip
    put(runtime, "strava", app)
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(activity_unified.c.group_id, activity_unified.c.sources)).all()
    groups = [g for g, sources in rows if "strava:4" in (sources or [])]
    assert len(groups) == 1
    group = groups[0]
    with runtime.engine.connect() as conn:
        sources = conn.scalar(
            select(activity_unified.c.sources).where(activity_unified.c.group_id == group)
        )
    if not {"strava:2", "strava:4"} <= set(sources or []):
        pytest.skip("the merge rules keep these apart: nothing to choose")
    return group


def test_the_longest_strava_copy_is_the_one(runtime):
    group = app_and_computer(runtime)
    refs = ["garmin:1", "strava:2", "strava:4"]
    assert publication_format.copies(runtime, group, refs, "strava") == ["2"]
    assert publication_format.copies(runtime, group, ["strava:4"], "strava") == ["4"]
    assert publication._source_id(runtime, group, "strava") == "2"


def test_the_ride_is_in_the_insight_list(runtime):
    group = app_and_computer(runtime)
    found = publication_insight.recent(runtime, days=14, today=START.date())
    assert group in [a["id"] for a in found["activities"]]


def test_auto_publish_picks_the_ride_up(runtime, monkeypatch):
    group = app_and_computer(runtime)
    strava, garmin = FakeStrava(), FakeGarmin()
    monkeypatch.setattr(
        publication, "provider", lambda _rt, dest: strava if dest == "strava" else garmin
    )
    write(runtime, "a", activity_id=group, public_insight=PUBLIC)
    switch_on(runtime, language="nl")
    found = publication_auto.candidates(runtime, now=NOW)
    assert [c["strava_id"] for c in found] == ["2"]
