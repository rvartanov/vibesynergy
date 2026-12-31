"""One calendar day and one language order for every entry point (#686 U04); synthetic data."""

from datetime import date

import pytest
from typer.testing import CliRunner

from vibesynergy.cli.main import app
from vibesynergy.coach_runner import report
from vibesynergy.core import localisation, user_datetime
from vibesynergy.portal import prefs
from vibesynergy.query import (
    coach_profiles,
    group_training,
    race_mirror,
    sleep_quality,
    training,
)


def test_load_show_uses_the_users_day_not_the_servers(env, monkeypatch):
    seen = {}
    runner = CliRunner()
    assert runner.invoke(app, ["init"]).exit_code == 0
    monkeypatch.setattr("vibesynergy.core.timeutil.today_in", lambda zone: date(2026, 3, 29))

    def fake_loads(engine, window, athlete, parquet=None):
        seen["window"] = window
        return []

    monkeypatch.setattr(training, "activity_loads", fake_loads)
    # The server date (today) is never used: the window ends on the user's day.
    result = runner.invoke(app, ["load", "show", "--days", "3"])
    assert result.exit_code == 0, result.output
    assert (seen["window"].start, seen["window"].end) == (date(2026, 3, 27), date(2026, 3, 29))


CLOCK_24 = localisation.region_defaults("nl")
CLOCK_12 = localisation.region_defaults("us")


def _use(monkeypatch, loc) -> None:
    monkeypatch.setattr(user_datetime, "active", lambda: loc)


def test_a_stored_sleep_check_follows_the_clock_choice_of_now(monkeypatch):
    """A night is checked once and shown later: the clock chosen since then counts (#1178)."""

    def reason():
        bed, wake = sleep_quality._clock_from_noon(690), sleep_quality._clock_from_noon(1125)
        values = {"start": bed, "end": wake, "bed": bed, "wake": wake}
        return {"key": sleep_quality.TEXTS["window_off"], "values": values}

    texts = []
    for checked in (CLOCK_24, CLOCK_12):
        _use(monkeypatch, checked)
        stored = reason()
        for shown in (CLOCK_24, CLOCK_12):
            _use(monkeypatch, shown)
            texts.append(sleep_quality.reason_text(stored))
    assert texts[0] == texts[2] and "from 23:30 to 06:45" in texts[0]
    assert texts[1] == texts[3] and "from 11:30 PM to 6:45 AM" in texts[1]


def test_a_sleep_check_stored_in_12_hour_notation_is_read_too(monkeypatch):
    """Checks stored before the notation became a matter of showing."""
    old = {
        "key": sleep_quality.TEXTS["hrv_partial"],
        "values": {"from": "11:05 PM", "to": "12:10 AM"},
    }
    _use(monkeypatch, CLOCK_24)
    assert sleep_quality.reason_text(old) == "HRV measured only from 23:05 to 00:10"
    _use(monkeypatch, CLOCK_12)
    assert sleep_quality.reason_text(old) == "HRV measured only from 11:05 PM to 12:10 AM"


def test_a_race_copy_and_a_group_training_follow_the_clock_choice(monkeypatch):
    proposal = {"date": "2026-11-17", "start": "19:00"}
    _use(monkeypatch, CLOCK_24)
    assert race_mirror.description({"start_time": "19:00"}) == "Start: 19:00"
    assert group_training.when(proposal) == "Tue 17-11-2026 19:00"
    _use(monkeypatch, CLOCK_12)
    assert race_mirror.description({"start_time": "19:00"}) == "Start: 7:00 PM"
    assert group_training.when(proposal) == "Tue 11/17/2026 7:00 PM"


@pytest.mark.parametrize(
    ("saved", "expected"),
    [(None, "nl"), ({}, "nl"), ({"language": "auto"}, "nl"), ({"language": "en"}, "en")],
)
def test_background_language_follows_the_portal_and_survives_a_missing_profile(
    settings, saved, expected
):
    if saved is not None:
        prefs.save(settings.data_dir, saved)
    assert report.language(settings) == expected


def test_profile_block_is_empty_without_a_profile(runtime):
    # No chosen coach profile: nothing to say, whatever the portal language is.
    assert coach_profiles.block(runtime.engine, "en") == ""


# --- the user's day around both clock changes (#686 U04) -------------------------------------

AMSTERDAM = "Europe/Amsterdam"
NEW_YORK = "America/New_York"


@pytest.mark.parametrize(
    ("zone", "instant", "day"),
    [
        # Spring forward, Amsterdam 28-03-2027 (02:00 becomes 03:00 at 01:00 UTC).
        (AMSTERDAM, "2027-03-27T22:59:00+00:00", date(2027, 3, 27)),
        (AMSTERDAM, "2027-03-27T23:00:00+00:00", date(2027, 3, 28)),
        (AMSTERDAM, "2027-03-28T00:59:00+00:00", date(2027, 3, 28)),
        (AMSTERDAM, "2027-03-28T01:00:00+00:00", date(2027, 3, 28)),
        # The day is 23 hours long: it ends at 22:00 UTC, not 23:00.
        (AMSTERDAM, "2027-03-28T21:59:00+00:00", date(2027, 3, 28)),
        (AMSTERDAM, "2027-03-28T22:00:00+00:00", date(2027, 3, 29)),
        # Fall back, Amsterdam 25-10-2026 (03:00 becomes 02:00 at 01:00 UTC).
        (AMSTERDAM, "2026-10-24T21:59:00+00:00", date(2026, 10, 24)),
        (AMSTERDAM, "2026-10-24T22:00:00+00:00", date(2026, 10, 25)),
        (AMSTERDAM, "2026-10-25T01:30:00+00:00", date(2026, 10, 25)),
        # The day is 25 hours long: it ends at 23:00 UTC.
        (AMSTERDAM, "2026-10-25T22:59:00+00:00", date(2026, 10, 25)),
        (AMSTERDAM, "2026-10-25T23:00:00+00:00", date(2026, 10, 26)),
        # A zone behind UTC: the user's day is the earlier date for part of the UTC day.
        (NEW_YORK, "2027-03-14T04:59:00+00:00", date(2027, 3, 13)),
        (NEW_YORK, "2027-03-14T05:00:00+00:00", date(2027, 3, 14)),
        (NEW_YORK, "2027-03-14T03:59:00+00:00", date(2027, 3, 13)),
        (NEW_YORK, "2026-11-01T03:59:00+00:00", date(2026, 10, 31)),
        (NEW_YORK, "2026-11-01T04:00:00+00:00", date(2026, 11, 1)),
        (NEW_YORK, "2026-11-02T04:59:00+00:00", date(2026, 11, 1)),
        (NEW_YORK, "2026-11-02T05:00:00+00:00", date(2026, 11, 2)),
    ],
)
def test_user_today_follows_the_zone_through_both_clock_changes(zone, instant, day):
    from datetime import datetime

    from vibesynergy.core.timeutil import user_today

    assert user_today(zone, now=datetime.fromisoformat(instant)) == day


def test_user_today_defaults_to_the_active_install_zone(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from vibesynergy.core import timeutil
    from vibesynergy.core.timeutil import user_today

    monkeypatch.setattr(timeutil, "utc_now", lambda: datetime(2027, 3, 27, 23, 30, tzinfo=UTC))
    monkeypatch.setattr(localisation, "_active", None)
    assert user_today() == date(2027, 3, 27)  # no install: UTC
    monkeypatch.setattr(localisation, "_active", SimpleNamespace(timezone=AMSTERDAM))
    assert user_today() == date(2027, 3, 28)  # already the next day in the user's zone
    assert user_today("UTC") == date(2027, 3, 27)


# --- one language order (#686 U04, #273) -------------------------------------------------------


@pytest.mark.parametrize(
    ("choices", "expected"),
    [
        (("en", "nl"), "en"),
        (("nl", "en"), "nl"),
        (("auto", "en"), "en"),
        ((None, "en"), "en"),
        ((None, None), "nl"),
        (("auto", None), "nl"),
        (("de", "fr"), "nl"),
        ((), "nl"),
    ],
)
def test_pick_language_is_the_one_order(choices, expected):
    from vibesynergy.query import kb_language

    assert kb_language.pick_language(*choices) == expected


@pytest.mark.parametrize(
    ("portal", "coach", "expected"),
    [
        (None, None, "nl"),
        ("auto", "auto", "nl"),
        ("en", "auto", "en"),
        ("nl", "en", "en"),  # an explicit coach language beats the portal
        ("en", "nl", "nl"),
        (None, "en", "en"),
    ],
)
def test_coach_language_order(runtime, portal, coach, expected):
    if portal is not None:
        prefs.save(runtime.settings.data_dir, {"language": portal})
    if coach is not None:
        coach_profiles.choose(runtime.engine, {"language": coach})
    assert coach_profiles.coach_language(runtime.engine, runtime.settings) == expected
    assert report.language(runtime.settings, runtime.engine) == expected


def test_english_works_with_a_missing_profile(runtime):
    from vibesynergy.coach_runner import context

    coach_profiles.choose(runtime.engine, {"language": "en"})
    # No profile chosen: the profile block is empty, yet the coach is told to write English

    assert coach_profiles.block(runtime.engine, "nl") == ""
    assert "English" in context._communication(runtime, date(2027, 3, 28), None)


def test_dutch_adds_no_language_line(runtime):
    from vibesynergy.coach_runner import context

    assert "Taal van alles" not in context._communication(runtime, date(2027, 3, 28), None)


def test_publication_language_uses_the_same_order(runtime, monkeypatch):
    from vibesynergy.query import publication_auto

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    monkeypatch.setattr(publication_auto, "_settings", lambda rt: {})
    assert publication_auto.language(runtime) == "en"
    monkeypatch.setattr(publication_auto, "_settings", lambda rt: {"language": "nl"})
    assert publication_auto.language(runtime) == "nl"
