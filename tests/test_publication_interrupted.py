"""A provider outage during a write never strands a publication; every provider is synthetic."""

from dataclasses import replace
from datetime import timedelta

import pytest
from test_evidence import put
from test_publication import DEFAULT_OPENER, garmin_activity
from test_publication_auto import NOW, switch_on
from test_publication_insight import write as write_insight
from test_publication_targets import FakeGarmin, FakeStrava

from vibesynergy.core import config_edit
from vibesynergy.query import publication, publication_auto, publication_plugins, workout_page

LATER = NOW + timedelta(minutes=31)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(publication_plugins, "_weather", lambda *_: None)
    monkeypatch.setattr(publication_plugins, "_quote", lambda *_: None)


@pytest.fixture
def fakes(runtime, monkeypatch):
    a = garmin_activity()
    put(runtime, "garmin", a)
    put(runtime, "strava", replace(a, source_id="2", name="Strava title"))
    strava, garmin = FakeStrava(), FakeGarmin()
    monkeypatch.setattr(
        publication, "provider", lambda _rt, dest: strava if dest == "strava" else garmin
    )
    return strava, garmin


def outage(monkeypatch, fake, *, landed=False):
    """The next writes answer with a 502; ``landed``: the text was saved all the same."""
    real = type(fake).write

    def broken(source_id, description):
        if landed:
            real(fake, source_id, description)
        raise OSError("HTTP 502")

    monkeypatch.setattr(fake, "write", broken)


def recover(monkeypatch, fake):
    monkeypatch.setattr(fake, "write", type(fake).write.__get__(fake))


def state(runtime, destination="strava", source_id="2"):
    return publication._ledger(runtime, destination, source_id)["state"]


def test_a_failed_first_write_is_retried_with_the_insight_written_since(
    runtime, fakes, monkeypatch
):
    strava, garmin = fakes
    switch_on(runtime)
    outage(monkeypatch, strava)
    assert publication_auto.run(runtime, now=NOW)["failed"] == 1
    assert state(runtime) == "pending" and strava.text == "Strava words"
    write_insight(
        runtime, "one", activity_id="garmin:1", public_insight="Even pace from start to finish."
    )
    recover(monkeypatch, strava)
    assert not publication_auto.due(runtime, now=NOW + timedelta(minutes=5))  # keeps the gap
    assert publication_auto.due(runtime, now=LATER)
    assert publication_auto.run(runtime, now=LATER)["published"] == 1
    assert strava.text.startswith(f"Strava words\n\n{DEFAULT_OPENER}")
    assert strava.text.count(DEFAULT_OPENER) == 1
    assert "Even pace from start to finish." in strava.text
    assert "Even pace from start to finish." in garmin.text
    assert state(runtime) == "verified"
    assert not publication_auto.due(runtime, now=LATER + timedelta(hours=1))


@pytest.mark.parametrize("insight", [None, "Even pace from start to finish."])
def test_a_write_that_landed_without_an_answer_is_verified(runtime, fakes, monkeypatch, insight):
    strava, _ = fakes
    switch_on(runtime)
    outage(monkeypatch, strava, landed=True)
    publication_auto.run(runtime, now=NOW)
    assert state(runtime) == "pending"
    if insight:
        write_insight(runtime, "one", activity_id="garmin:1", public_insight=insight)
    recover(monkeypatch, strava)
    writes = len(strava.writes)
    publication_auto.run(runtime, now=LATER)
    assert state(runtime) == "verified"
    assert strava.text.count(DEFAULT_OPENER) == 1
    assert len(strava.writes) == writes + (1 if insight else 0)
    assert (insight or "") in strava.text


def test_an_outage_never_retries_forever(runtime, fakes, monkeypatch):
    strava, _ = fakes
    switch_on(runtime)
    calls = []

    def broken(*_):
        calls.append(1)
        raise OSError("HTTP 502")

    monkeypatch.setattr(strava, "write", broken)
    when = NOW
    for _ in range(publication_auto.MAX_TRIES + 3):
        publication_auto.run(runtime, now=when)
        when += timedelta(hours=3)
    assert len(calls) == publication_auto.MAX_TRIES
    assert not publication_auto.due(runtime, now=when)


@pytest.mark.parametrize("landed", [False, True])
def test_an_interrupted_insight_update_is_finished(runtime, fakes, monkeypatch, landed):
    strava, garmin = fakes
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    write_insight(runtime, "one", activity_id="garmin:1", public_insight="First sentence.")
    outage(monkeypatch, strava, landed=landed)
    publication_auto.run(runtime, now=NOW + timedelta(minutes=5))
    assert state(runtime) == "pending"
    write_insight(runtime, "two", activity_id="garmin:1", public_insight="Second sentence.")
    recover(monkeypatch, strava)
    publication_auto.run(runtime, now=NOW + timedelta(minutes=40))
    assert state(runtime) == "verified"
    for text in (strava.text, garmin.text):
        assert "Second sentence." in text and "First sentence." not in text
        assert text.count(DEFAULT_OPENER) == 1


def test_the_same_insight_is_retried_after_an_outage(runtime, fakes, monkeypatch):
    strava, _ = fakes
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    write_insight(runtime, "one", activity_id="garmin:1", public_insight="First sentence.")
    outage(monkeypatch, strava)
    publication_auto.run(runtime, now=NOW + timedelta(minutes=5))
    recover(monkeypatch, strava)
    assert not publication_auto.due(runtime, now=NOW + timedelta(minutes=10))
    publication_auto.run(runtime, now=NOW + timedelta(minutes=40))
    assert state(runtime) == "verified" and "First sentence." in strava.text


def test_an_interrupted_write_on_the_other_place_is_finished(runtime, fakes, monkeypatch):
    _, garmin = fakes
    switch_on(runtime)
    outage(monkeypatch, garmin)
    publication_auto.run(runtime, now=NOW)
    assert state(runtime) == "verified" and state(runtime, "garmin", "1") == "pending"
    recover(monkeypatch, garmin)
    publication_auto.run(runtime, now=LATER)
    assert state(runtime, "garmin", "1") == "verified" and DEFAULT_OPENER in garmin.text


def test_text_changed_by_the_athlete_during_the_outage_stays_for_review(
    runtime, fakes, monkeypatch
):
    strava, _ = fakes
    switch_on(runtime)
    outage(monkeypatch, strava)
    publication_auto.run(runtime, now=NOW)
    recover(monkeypatch, strava)
    strava.text = "Mine, edited meanwhile"
    assert publication_auto.run(runtime, now=LATER)["review"] == 1
    assert strava.text == "Mine, edited meanwhile"
    assert not publication_auto.due(runtime, now=LATER + timedelta(hours=3))


def test_a_workout_made_private_is_not_picked_up_again(runtime, fakes, monkeypatch):
    strava, garmin = fakes
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    write_insight(runtime, "one", activity_id="garmin:1", public_insight="First sentence.")
    outage(monkeypatch, strava)
    outage(monkeypatch, garmin)
    publication_auto.run(runtime, now=NOW + timedelta(minutes=5))
    publication_auto.keep_private(runtime, "strava", "2", now=NOW)
    assert not publication_auto.due(runtime, now=NOW + timedelta(hours=3))


def insight(runtime, key, text):
    write_insight(runtime, key, activity_id="garmin:1", public_insight=text)


def interrupt_update(runtime, monkeypatch, fake):
    """Published everywhere, then the update with the first insight fails on ``fake``."""
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    insight(runtime, "one", "First sentence.")
    outage(monkeypatch, fake)
    publication_auto.run(runtime, now=NOW + timedelta(minutes=5))
    recover(monkeypatch, fake)


def run_on(runtime):
    for hours in range(1, 13):
        publication_auto.run(runtime, now=NOW + timedelta(hours=hours))


def test_only_me_holds_on_every_place_after_an_interrupted_update(runtime, fakes, monkeypatch):
    strava, garmin = fakes
    interrupt_update(runtime, monkeypatch, strava)
    assert state(runtime, "garmin", "1") == "verified"
    with pytest.raises(publication.Conflict):  # nothing verified to remove there yet
        workout_page.set_published(runtime, "strava:2", False)
    insight(runtime, "two", "Second sentence.")
    before = len(strava.writes), len(garmin.writes)
    run_on(runtime)
    assert (len(strava.writes), len(garmin.writes)) == before


def test_a_section_removed_with_a_tool_does_not_come_back(runtime, fakes, monkeypatch):
    strava, garmin = fakes
    interrupt_update(runtime, monkeypatch, garmin)
    lang = publication_auto.language(runtime)
    item = publication.preview(runtime, "strava:2", "strava", language=lang)
    publication.unpublish(runtime, "strava:2", "strava", item["preview_version"], language=lang)
    before = len(strava.writes), len(garmin.writes)
    run_on(runtime)
    assert (len(strava.writes), len(garmin.writes)) == before
    assert strava.text == "Strava words"


def test_ticked_again_the_workout_is_followed_again(runtime, fakes, monkeypatch):
    strava, _ = fakes
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    workout_page.set_published(runtime, "strava:2", False)
    outage(monkeypatch, strava)
    with pytest.raises(OSError):
        workout_page.set_published(runtime, "strava:2", True)
    assert state(runtime) == "pending"
    recover(monkeypatch, strava)
    run_on(runtime)
    assert state(runtime) == "verified"
    insight(runtime, "one", "First sentence.")
    run_on(runtime)
    assert "First sentence." in strava.text


def test_an_interrupted_update_has_one_retry_budget(runtime, fakes, monkeypatch):
    strava, _ = fakes
    switch_on(runtime)
    workout_page.set_published(runtime, "strava:2", True)
    insight(runtime, "one", "First sentence.")
    calls = []

    def broken(*_):
        calls.append(1)
        raise OSError("HTTP 502")

    monkeypatch.setattr(strava, "write", broken)
    for hours in range(1, 40):
        publication_auto.run(runtime, now=NOW + timedelta(hours=hours))
    assert len(calls) == publication_auto.MAX_TRIES


@pytest.mark.parametrize("by_hand", [False, True])
def test_putting_a_section_back_survives_an_outage(runtime, fakes, monkeypatch, by_hand):
    strava, _ = fakes
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    strava.text = "Strava words"  # another app saved over the section
    insight(runtime, "one", "First sentence.")
    publication_auto.run(runtime, now=NOW + timedelta(minutes=5))
    outage(monkeypatch, strava)
    with pytest.raises(OSError):
        workout_page.restore_section(runtime, "strava:2", "strava")
    assert state(runtime) == "pending"
    recover(monkeypatch, strava)
    if by_hand:
        workout_page.restore_section(runtime, "strava:2", "strava")
    else:
        run_on(runtime)
    assert state(runtime) == "verified"
    assert strava.text.count(DEFAULT_OPENER) == 1 and "First sentence." in strava.text


def test_unticking_while_the_run_is_writing_wins(runtime, fakes, monkeypatch):
    strava, _ = fakes
    switch_on(runtime)

    def broken(*_):
        publication_auto.keep_private(runtime, "strava", "2")
        raise OSError("HTTP 502")

    monkeypatch.setattr(strava, "write", broken)
    publication_auto.run(runtime, now=NOW)
    recover(monkeypatch, strava)
    run_on(runtime)
    assert strava.writes == [] and strava.text == "Strava words"


def test_unticking_between_the_preview_and_the_write_wins(runtime, fakes, monkeypatch):
    strava, garmin = fakes
    switch_on(runtime)
    real = publication.preview

    def unticked(*args, **kwargs):
        item = real(*args, **kwargs)
        publication_auto.keep_private(runtime, "strava", "2")
        return item

    monkeypatch.setattr(publication, "preview", unticked)
    publication_auto.run(runtime, now=NOW)
    monkeypatch.setattr(publication, "preview", real)
    run_on(runtime)
    assert strava.writes == [] and garmin.writes == []


def test_an_old_only_me_record_does_not_freeze_a_published_workout(runtime, fakes):
    strava, _ = fakes
    switch_on(runtime)
    publication_auto.keep_private(runtime, "strava", "2", now=NOW)
    item = publication.preview(runtime, "strava:2", "strava")
    publication._publish(runtime, "strava:2", "strava", item["preview_version"])
    insight(runtime, "one", "First sentence.")
    run_on(runtime)
    assert "First sentence." in strava.text


def test_a_refused_removal_changes_nothing(runtime, fakes):
    strava, _ = fakes
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    with pytest.raises(publication.Conflict):
        publication.unpublish(runtime, "strava:2", "strava", "old-version")
    insight(runtime, "one", "First sentence.")
    run_on(runtime)
    assert "First sentence." in strava.text


def test_a_refused_publication_does_not_undo_only_me(runtime, fakes):
    strava, _ = fakes
    switch_on(runtime)
    publication_auto.run(runtime, now=NOW)
    workout_page.set_published(runtime, "strava:2", False)
    with pytest.raises(publication.Conflict):
        publication.publish(runtime, "strava:2", "strava", "old-version")
    run_on(runtime)
    assert strava.text == "Strava words"


def test_an_interrupted_restore_is_finished_with_one_place_and_the_switch_off(
    runtime, fakes, monkeypatch
):
    strava, _ = fakes
    config_edit.apply_changes(
        runtime.settings.config_path, {"publication": {"targets": ["strava"]}}
    )
    workout_page.set_published(runtime, "strava:2", True)
    strava.text = "Strava words"
    insight(runtime, "one", "First sentence.")
    publication_auto.run(runtime, now=NOW)
    outage(monkeypatch, strava)
    with pytest.raises(OSError):
        workout_page.restore_section(runtime, "strava:2", "strava")
    publication_auto.run(runtime, now=NOW + timedelta(hours=1))
    assert state(runtime) == "pending"
    recover(monkeypatch, strava)
    run_on(runtime)
    assert state(runtime) == "verified" and "First sentence." in strava.text
