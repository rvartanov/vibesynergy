"""A made-up clock of one test does not stay behind in modules imported during that test."""

import importlib
import sys
from datetime import UTC, datetime

from conftest import REAL_CLOCK, put_back_real_clock

from vibesynergy.core import timeutil

MODULE = "vibesynergy.query.own_workouts"


def test_a_module_imported_under_a_made_up_clock_gets_the_real_one_back(monkeypatch) -> None:
    package = importlib.import_module("vibesynergy.query")
    loaded = importlib.import_module(MODULE)
    monkeypatch.setattr(package, "own_workouts", loaded)  # put back after the test
    monkeypatch.setitem(sys.modules, MODULE, loaded)
    with monkeypatch.context() as clock:
        clock.setattr(timeutil, "utc_now", lambda: datetime(2026, 3, 2, tzinfo=UTC))
        del sys.modules[MODULE]
        fresh = importlib.import_module(MODULE)
    assert fresh.utc_now is not REAL_CLOCK["utc_now"]  # what monkeypatch leaves behind

    put_back_real_clock()

    assert fresh.utc_now is REAL_CLOCK["utc_now"]
    assert timeutil.utc_now is REAL_CLOCK["utc_now"]
