"""One calendar day and one language order for every entry point (#686 U04); synthetic data."""

from datetime import date

import pytest
from typer.testing import CliRunner

from vibesynergy.cli.main import app
from vibesynergy.coach_runner import report
from vibesynergy.core import localisation, user_datetime
from vibesynergy.portal import prefs
from vibesynergy.query import coach_profiles, sleep_quality, training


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


@pytest.mark.parametrize(("clock", "bed"), [("24", "23:30"), ("12", "11:30 PM")])
def test_usual_bed_time_follows_the_clock_choice(monkeypatch, clock, bed):
    loc = localisation.Localisation(
        region="us" if clock == "12" else "nl", clock=clock, date_order="dmy"
    )
    monkeypatch.setattr(user_datetime, "active", lambda: loc)
    assert sleep_quality._clock_from_noon(11 * 60 + 30) == bed
    assert sleep_quality._clock_from_noon(18 * 60 + 45) == ("6:45 AM" if clock == "12" else "06:45")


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


def test_coach_language_order(runtime):
    # No chosen coach profile: nothing to say, whatever the portal language is.
    assert coach_profiles.block(runtime.engine, "en") == ""
