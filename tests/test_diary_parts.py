"""Today → Diary a month at a time: the parts hold exactly the whole period, an empty stretch is
skipped, and a caller without the new parameters gets the answer it always got; synthetic data."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from vibesynergy.api.app import create_app
from vibesynergy.portal import api, share
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal, thresholds
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import activity_load, activity_unified, daily_unified

TODAY = date(2026, 3, 31)
LONG_AGO = date(2024, 1, 1)
ALL = {"start": "2025-01-10", "end": str(TODAY)}


def zones(rt) -> None:
    """What fitness and form are worked out from."""
    for metric, value in (("max_hr", 190), ("lthr", 170)):
        thresholds.set_value(rt.engine, sport="run", metric=metric, value=value, today=LONG_AGO)


def workout(rt, day: date, n: int) -> str:
    group = f"garmin:{n}"
    start = datetime(day.year, day.month, day.day, 9, tzinfo=UTC)
    with rt.engine.begin() as conn:
        conn.execute(
            activity_unified.insert().values(
                group_id=group,
                subject_id=1,
                start_utc=start,
                local_date=day,
                sport="running",
                name="Made-up run",
                moving_s=3600.0,
                distance_m=10000.0,
                avg_hr=140.0,
                primary_source="garmin",
                sources=[group],
                updated_at=start,
            )
        )
        conn.execute(
            activity_load.insert().values(
                group_id=group, inputs="x", method="hr", load=60.0, computed_at=start
            )
        )
    return group


@pytest.fixture
def diary(runtime, monkeypatch):
    monkeypatch.setattr(api, "today_in", lambda zone=None: TODAY)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")

    def ask(**params):
        reply = client.get("/api/diary", params=params)
        assert reply.status_code == 200, reply.text
        return reply.json()["data"]

    ask.client = client
    return ask


def parts(ask, **period):
    found = [ask(**period, months=1)]
    while found[-1]["part"]["more"]:
        found.append(ask(**period, months=1, before=found[-1]["part"]["from"]))
        assert len(found) < 60
    return found


def ids(data):
    return (
        sorted(e["group_id"] for e in data["events"]),
        sorted(n["id"] for n in data["notes"]),
        sorted(c["date"] for c in data["checkins"]),
    )


def test_a_month_ends_and_the_next_begins_at_its_border(runtime, diary) -> None:
    for day in ("2026-03-31", "2026-03-01", "2026-02-28", "2026-01-29", "2026-01-28"):
        journal.set_checkin(runtime.engine, date.fromisoformat(day), mood=3)
    found = parts(diary, **ALL)
    assert [[c["date"] for c in p["checkins"]] for p in found] == [
        ["2026-03-01", "2026-03-31"],
        ["2026-01-29", "2026-02-28"],
        ["2026-01-28"],
    ]
    assert [p["part"] for p in found] == [
        {"from": "2026-03-01", "more": True},
        {"from": "2026-01-29", "more": True},
        {"from": "2025-01-10", "more": False},
    ]


def test_empty_months_are_skipped(runtime, diary) -> None:
    journal.set_checkin(runtime.engine, date(2026, 3, 20), mood=3)
    journal.add_note(runtime.engine, text="Made-up note.", start=date(2025, 6, 2))
    first, last = parts(diary, **ALL)
    assert first["checkins"] and first["part"]["more"]
    assert [n["text"] for n in last["notes"]] == ["Made-up note."] and not last["part"]["more"]
    # Nothing newer either: the first part is the newest month that holds something.
    only = diary(start="2025-01-10", end="2026-03-01", months=1)
    assert len(only["notes"]) == 1 and not only["part"]["more"]
    empty = diary(start="2025-07-01", end="2025-12-31", months=1)
    assert ids(empty) == ([], [], []) and not empty["part"]["more"]


def test_the_parts_are_the_whole_period_each_entry_once(runtime, diary) -> None:
    engine = runtime.engine
    zones(runtime)
    for back in range(0, 460, 3):
        workout(runtime, TODAY - timedelta(days=back), 1000 + back)
    for back in range(0, 460, 7):
        journal.set_checkin(engine, TODAY - timedelta(days=back), mood=3)
    # Over a border, from before the period, and written the day before its workout's month.
    journal.add_note(engine, text="Trip.", start=date(2026, 2, 20), end=date(2026, 3, 9))
    journal.add_note(engine, text="Began earlier.", start=date(2024, 12, 1), end=date(2025, 1, 12))
    border = workout(runtime, date(2026, 3, 1), 9)
    early = journal.add_note(
        engine, text="Legs.", start=date(2026, 2, 28), activity_id=border, source="garmin"
    )
    with engine.begin() as conn:
        conn.execute(
            daily_unified.insert(),
            [
                {
                    "subject_id": 1,
                    "date": TODAY - timedelta(days=back),
                    "metric": "hrv.night_avg",
                    "value": 50.0 + back % 9,
                    "unit": "ms",
                    "source": "garmin",
                }
                for back in range(460)
            ],
        )
    whole = diary(**ALL)
    found = parts(diary, **ALL)
    assert len(found) > 12
    together = {k: [x for p in found for x in p[k]] for k in ("events", "notes", "checkins")}
    assert ids(together) == ids(whole)
    # A note stands with its workout, in the same part.
    assert early["id"] in {n["id"] for n in found[0]["notes"]}
    # The day's numbers, fitness and form too, are those of the whole period.
    days = {day: numbers for p in found for day, numbers in p["days"].items()}
    assert any(numbers.get("ctl") for numbers in days.values())
    for day, numbers in days.items():
        assert numbers == pytest.approx(whole["days"][day], abs=0.11), day
    # What a page already shows, read again in one go.
    shown = diary(**ALL, since=found[2]["part"]["from"])
    assert ids(shown) == ids({k: [x for p in found[:3] for x in p[k]] for k in together})
    assert shown["part"] == found[2]["part"]


def test_a_short_period_is_one_part(runtime, diary) -> None:
    for back in range(40):
        journal.set_checkin(runtime.engine, TODAY - timedelta(days=back), mood=3)
    for period in ("last_7d", "last_28d", "last_1m", "this_month", "2026-01", "2026-02"):
        part = diary(period=period, months=1)
        assert not part["part"]["more"], period
        assert ids(part) == ids(diary(period=period)), period


def test_without_the_new_parameters_the_answer_is_as_before(runtime, diary) -> None:
    journal.set_checkin(runtime.engine, TODAY - timedelta(days=200), mood=3)
    whole = diary(**ALL)
    assert len(whole["checkins"]) == 1
    assert set(whole) == {
        "days", "notes", "checkins", "events", "injuries", "load", "choices", "note"
    }  # fmt: skip
    for bad in ({"months": 0}, {"before": "soon"}):
        assert diary.client.get("/api/diary", params=bad).status_code in (400, 422)


def test_what_was_shown_and_is_gone_gives_the_newest_month(runtime, diary) -> None:
    journal.set_checkin(runtime.engine, date(2025, 5, 5), mood=3)
    again = diary(**ALL, since="2026-03-01")
    assert len(again["checkins"]) == 1 and not again["part"]["more"]


def test_a_share_link_gets_the_parts_without_the_health_numbers(runtime, monkeypatch) -> None:
    host = "server.example.ts.net"
    monkeypatch.setattr(api, "today_in", lambda zone=None: TODAY)
    rt = Runtime.open(replace(runtime.settings, server={"public_url": f"https://{host}"}))
    try:
        zones(rt)
        for back in (1, 60):
            workout(rt, TODAY - timedelta(days=back), back)
        client = TestClient(create_app(rt, with_mcp=False), base_url=f"https://{host}")
        for pages, numbers in ((["diary"], False), (["diary", "metrics"], True)):
            code, _ = share.create(rt.engine, "person-a", pages)
            address = f"/vibesynergy/share/{code}/api/diary"
            first = client.get(address, params={**ALL, "months": 1}).json()["data"]
            older = {**ALL, "months": 1, "before": first["part"]["from"]}
            second = client.get(address, params=older).json()["data"]
            for part in (first, second):
                assert len(part["events"]) == 1 and bool(part["days"]) is numbers
            assert first["part"]["more"] and not second["part"]["more"]
    finally:
        rt.close()
