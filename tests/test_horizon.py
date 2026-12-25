"""Plan horizon guard."""

from __future__ import annotations

from datetime import date, timedelta

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import garmin_strength, horizon
from vibesynergy.store.schema import garmin_strength_delivery

TODAY = date(2026, 11, 5)


def _fake(monkeypatch, items):
    monkeypatch.setattr(
        horizon.plan_q,
        "plan",
        lambda *a, **k: {"items": items},
    )


def _item(day, title, sport, copies):
    return {
        "source": "vibesynergy",
        "kind": "plan_workout",
        "date": day,
        "title": title,
        "sport": sport,
        "garmin_copies": [{"match": m} for m in copies],
    }


def test_missing_and_double_sessions_are_reported(monkeypatch) -> None:
    _fake(
        monkeypatch,
        [
            _item(TODAY, "Duurloop Z2 40'", "running", ["name"]),
            _item(date(2026, 11, 7), "Zwemmen duur 40'", "swimming", []),
            _item(date(2026, 11, 8), "Lange rit", "cycling", ["name", "name"]),
            _item(date(2026, 11, 8), "Kracht AA 40'", "strength_training", ["name", "name"]),
            _item(date(2026, 11, 8), "Brick", "cycling", ["plan_tag", "name"]),
        ],
    )
    out = horizon.status(None, TODAY, 6)
    assert out["level"] == "warn" and out["checked"] == 5
    # Without an engine nothing is known about why: not sent (#232).
    assert out["missing"] == [
        {
            "date": "2026-11-07",
            "title": "Zwemmen duur 40'",
            "session_id": None,
            "cause": "not_sent",
            "error": None,
        }
    ]
    assert out["duplicates"] == [{"date": "2026-11-08", "title": "Lange rit"}]


def test_all_on_garmin_is_ok(monkeypatch) -> None:
    _fake(monkeypatch, [_item(TODAY, "Pilates 60'", "strength_training", ["name"])])
    assert horizon.status(None, TODAY, 6)["level"] == "ok"


def test_vibesynergy_sports_are_checked_further_and_may_have_two_copies(monkeypatch) -> None:
    _fake(
        monkeypatch,
        [
            _item(date(2026, 11, 12), "Duurloop", "running", []),  # day 8: VibeSynergy's window
            _item(date(2026, 11, 12), "Zwift rit", "virtual_ride", []),  # past the push window
            _item(date(2026, 11, 6), "Zwemmen", "swimming", ["name", "name"]),  # parallel week
        ],
    )
    out = horizon.status(None, TODAY, 9, ("run", "swim"))
    assert [(m["date"], m["title"]) for m in out["missing"]] == [("2026-11-12", "Duurloop")]
    assert out["duplicates"] == [] and out["checked"] == 2


def test_compare_tells_both_copies_apart(monkeypatch) -> None:
    # before the intervals.icu push goes off per sport, which copy is on the Garmin.
    from datetime import date

    from vibesynergy.query import horizon
    from vibesynergy.query import plan as plan_q

    day = date(2026, 11, 10)
    items = [
        {
            "source": plan_q.VIBESYNERGY,
            "kind": "workout",
            "date": day,
            "sport": "running",
            "title": "Duurloop Z2 30'",
            "garmin_copies": [{"title": "Duurloop Z2 30'"}, {"title": "🏃 Duurloop Z2 30'"}],
        },
        {
            "source": plan_q.VIBESYNERGY,
            "kind": "workout",
            "date": day,
            "sport": "cycling",
            "title": "Lange rit",
            "garmin_copies": [{"title": "🚴 Lange rit"}, {"title": "Brick handmade"}],
        },
        {
            # Since 7-11 VibeSynergy's copy has no emoji: the delivery ledger says it is ours.
            "source": plan_q.VIBESYNERGY,
            "kind": "workout",
            "date": day,
            "sport": "strength_training",
            "title": "Kracht MT-A",
            "garmin_copies": [{"title": "Kracht MT-A", "source_id": "workout:42"}],
        },
    ]
    monkeypatch.setattr(plan_q, "plan", lambda *a, **k: {"items": items})
    monkeypatch.setattr(horizon, "_delivered", lambda engine: {"workout:42"})
    rows = horizon.compare(None, day, 3)
    assert [(r["intervals"], r["vibesynergy"]) for r in rows] == [
        (True, True),
        (False, True),
        (False, True),
    ]
    assert rows[1]["other"] == ["Brick handmade"]


def test_an_optional_session_is_not_missing() -> None:
    # A choice day ("Vrijdag optie: ...", "Korte rit (optioneel)") need not be on the watch.
    from vibesynergy.query import horizon

    assert horizon.optional("Vrijdag optie: rust, pilates of zwemmen")
    assert horizon.optional("Korte rit Z1-Z2 30' (optioneel)")
    assert not horizon.optional("Duurloop Z2 30'")


def _sent(runtime, monkeypatch, *, ago, read_after=timedelta(hours=1), error=None, **item):
    """A session that was sent ``ago``; Garmin's calendar was read ``read_after`` later."""
    now = utc_now()
    with runtime.engine.begin() as conn:
        conn.execute(
            garmin_strength_delivery.insert().values(
                session_id="made-up:core",
                event_date=TODAY,
                state="delivered",
                scheduled_id=1234567,
                last_error=error,
                updated_at=now - ago,
            )
        )
    monkeypatch.setattr(
        garmin_strength, "_calendar_synced_at", lambda engine: now - ago + read_after
    )
    _fake(monkeypatch, [{**_item(TODAY, "Core 20'", "core", []), "session_id": "made-up:core"}])
    monkeypatch.setattr(horizon, "_off_watch", lambda *a: {})
    monkeypatch.setattr(horizon, "_outdated", lambda *a: [])
    return horizon.status(runtime.engine, TODAY, 6)


def test_a_sent_workout_is_on_its_way_before_it_is_a_problem(runtime, monkeypatch) -> None:
    found = _sent(runtime, monkeypatch, ago=timedelta(minutes=90))
    assert [p["title"] for p in found["pending"]] == ["Core 20'"] and not found["missing"]
    assert horizon.delivery_problems(found) == []


def test_a_sent_workout_that_garmin_does_not_list_is_a_problem(runtime, monkeypatch) -> None:
    found = _sent(runtime, monkeypatch, ago=timedelta(hours=3))
    assert [m["cause"] for m in found["missing"]] == ["sent"] and not found["pending"]
    assert len(horizon.delivery_problems(found)) == 1


def test_without_a_calendar_read_since_nothing_is_known(runtime, monkeypatch) -> None:
    ago = timedelta(hours=9)
    found = _sent(runtime, monkeypatch, ago=ago, read_after=-timedelta(hours=1))
    assert found["pending"] and not found["missing"]


def test_a_done_session_needs_no_workout_on_garmin(monkeypatch) -> None:
    _fake(monkeypatch, [{**_item(TODAY, "Core 20'", "core", []), "status": "done"}])
    assert horizon.status(None, TODAY, 6)["missing"] == []


def test_what_is_no_delivery_problem() -> None:
    def one(cause, day):
        return {"title": "Core", "date": day, "cause": cause}

    found = {
        "through": "2026-11-12",
        "missing": [
            one("copy_off", "2026-11-08"),
            one("not_sent", "2026-11-12"),  # came into the window today
            one("not_sent", "2026-11-09"),
            one("garmin_refused", "2026-11-12"),
        ],
        "outdated": [{"title": "Run", "date": "2026-11-07"}],
    }
    days = [p["date"] for p in horizon.delivery_problems(found)]
    assert days == ["2026-11-07", "2026-11-09", "2026-11-12"]
