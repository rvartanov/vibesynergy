"""Localisation (#436): one region fills every display part, each part can differ on its own,
and the server's formatters follow the active install's choice. Synthetic values only."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from vibesynergy.core import localisation as L
from vibesynergy.core import user_datetime as ud
from vibesynergy.core import weather_units as wu
from vibesynergy.portal import prefs

DAY = date(2026, 12, 9)
MOMENT = datetime(2026, 12, 9, 18, 30, tzinfo=UTC)  # 19:30 in Amsterdam


@pytest.fixture(autouse=True)
def _no_active_install():
    L.activate(None)
    yield
    L.activate(None)


def test_netherlands_is_the_default_and_keeps_todays_formats() -> None:
    nl = L.resolve()
    assert nl == L.REGION_DEFAULTS["nl"]
    assert ud.format_user_date(DAY) == "09-12-2026"
    assert ud.format_user_datetime(MOMENT) == "09-12-2026 19:30"
    assert ud.format_user_short_day(DAY, "nl") == "wo 09-12-2026"
    assert L.number(1234.5, 1) == "1.234,5"
    assert L.distance(12300) == "12,30 km"
    assert L.pace(1000 / 312) == "5:12/km"
    assert L.speed(7) == "25,2 km/h"
    assert L.elevation(120) == "120 m"
    assert L.weight(72.4) == "72,4 kg"
    assert L.height(180) == "180 cm"
    assert wu.temperature(11) == "11°C" and wu.wind(5) == "18 km/h"


def test_united_states() -> None:
    us = L.resolve({"region": "us"})
    assert ud.format_user_date(DAY, us) == "12/09/2026"
    assert ud.format_user_datetime(MOMENT, loc=us) == "12/09/2026 7:30 PM"
    assert ud.format_user_day_time(MOMENT, "en", loc=us) == "Wed 12/09/2026 7:30 PM"
    assert ud.format_user_time(datetime(2026, 1, 1, 0, 5), us) == "12:05 AM"
    assert ud.format_user_time(datetime(2026, 1, 1, 12, 0), us) == "12:00 PM"
    assert us.week_start == "sun"
    assert L.number(1234.5, 1, us) == "1,234.5"
    assert L.distance(1609.344 * 5, us) == "5.00 mi"
    assert L.pace(1609.344 / 502, us) == "8:22/mi"
    assert L.speed(7, us) == "15.7 mph"
    assert L.elevation(120, us) == "394 ft"
    assert L.weight(72.4, us) == "159.6 lb"
    assert L.height(180, us) == "71 in"
    assert (us.temperature, us.wind) == ("f", "mph")


def test_united_kingdom_and_germany() -> None:
    uk = L.resolve({"region": "uk"})
    assert ud.format_user_datetime(MOMENT, loc=uk) == "09-12-2026 19:30"
    assert (uk.week_start, uk.decimal, uk.distance, uk.elevation) == ("mon", "point", "mi", "m")
    assert (uk.weight, uk.height, uk.temperature) == ("kg", "cm", "c")
    de = L.resolve({"region": "de"})
    assert de.parts() == L.REGION_DEFAULTS["nl"].parts()
    assert L.number(2.5, 1, de) == "2,5"


def test_a_custom_part_wins_and_bad_input_is_refused() -> None:
    loc = L.resolve({"region": "us", "custom": {"clock": "24", "temperature": "c"}})
    assert (loc.clock, loc.temperature, loc.date_order) == ("24", "c", "mdy")
    # A custom part equal to the region's own is not kept as custom.
    assert L.validate({"region": "nl", "custom": {"clock": "24"}}) == {"region": "nl", "custom": {}}
    for bad in ({"region": "fr"}, {"custom": {"clock": "13"}}, {"custom": {"colour": "red"}}, "nl"):
        with pytest.raises(ValueError):
            L.validate(bad)
    # A damaged stored value falls back to the config, never an error on a page.
    assert L.resolve({"region": "fr"}, units="imperial").region == "us"


def test_older_config_keys_still_count() -> None:
    assert L.legacy("imperial", "f", "mph") == {"region": "us", "custom": {}}
    # Today's imperial install shows wind in km/h (the config default): that stays as it was.
    assert L.legacy("imperial", "f", "kmh") == {"region": "us", "custom": {"wind": "kmh"}}
    assert L.legacy("metric", "f", "bft") == {
        "region": "nl",
        "custom": {"temperature": "f", "wind": "bft"},
    }
    assert L.legacy("imperial", "c", "kmh") == {
        "region": "us",
        "custom": {"temperature": "c", "wind": "kmh"},
    }


def test_the_active_install_follows_the_saved_preference(tmp_path: Path) -> None:
    settings = SimpleNamespace(data_dir=tmp_path, units="metric", temperature="c", wind="kmh")
    L.activate(settings)
    assert ud.format_user_date(DAY) == "09-12-2026"
    assert L.for_portal(settings)["chosen"] is False
    prefs.save(tmp_path, {"localisation": {"region": "us", "custom": {"wind": "kn"}}})
    stored = json.loads((tmp_path / prefs.FILE).read_text())["localisation"]
    assert stored == {"region": "us", "custom": {"wind": "kn"}}
    assert ud.format_user_date(DAY) == "12/09/2026"
    assert wu.temperature(11) == "52°F" and wu.wind(5) == "10 kn"
    assert L.for_portal(settings)["chosen"] is True
    with pytest.raises(ValueError):
        prefs.save(tmp_path, {"localisation": {"region": "xx"}})
