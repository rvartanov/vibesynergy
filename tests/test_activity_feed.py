"""The activities list's photos and light route (query/activity_feed.py), with made-up data."""

from __future__ import annotations

from datetime import UTC, datetime

from test_workout_media import _act, picture

from vibesynergy.query import activity_feed, views, workout_media


def test_photos_per_card_count_all_and_show_the_first_three(runtime) -> None:
    key = _act(runtime, "1")
    group = views.resolve_activity(runtime.engine, key)
    added = [
        workout_media.add(runtime.engine, runtime.raw.blobs, key, picture(i)) for i in range(4)
    ]
    workout_media.remove(runtime.engine, key, added[0]["media"])
    found = activity_feed.photos_for(runtime.engine, [group, "nothing"], per=2)
    assert set(found) == {group}
    assert found[group]["count"] == 3
    assert [p["id"] for p in found[group]["photos"]] == [added[1]["media"], added[2]["media"]]
    assert activity_feed.photos_for(runtime.engine, []) == {}


def test_an_activity_without_positions_has_no_route(runtime) -> None:
    key = _act(runtime, "2", start=datetime(2026, 9, 1, 7, tzinfo=UTC))
    group = views.resolve_activity(runtime.engine, key)
    assert activity_feed.route(runtime.engine, runtime.parquet, group) == []
