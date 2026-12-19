"""One search over everything."""

from __future__ import annotations

from datetime import UTC, date, datetime

from conftest import drop_workout_method
from fastapi.testclient import TestClient

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import search
from vibesynergy.store.schema import activity_unified, coach_decision_log, note


def _seed(runtime) -> None:
    now = datetime(2026, 11, 2, 9, tzinfo=UTC)
    with runtime.engine.begin() as conn:
        conn.execute(
            activity_unified.insert().values(
                group_id="g:1",
                subject_id=1,
                start_utc=now,
                local_date=date(2026, 11, 2),
                tz_offset_s=3600,
                sport="running",
                name="Rondje Synthetisch 100%",
                primary_source="garmin",
                sources=["garmin:1"],
                updated_at=now,
            )
        )
        conn.execute(
            note.insert().values(
                id="note_1",
                subject_id=1,
                start_date=date(2026, 11, 3),
                end_date=date(2026, 11, 3),
                text="Kuit wat stijf na het Synthetische rondje.",
                tags=[],
                source="portal",
                created_at=now,
                updated_at=now,
            )
        )
        conn.execute(
            coach_decision_log.insert().values(
                subject_id=1,
                at=now,
                kind="note",
                author="Claude",
                entry_type="morning",
                for_date=date(2026, 11, 3),
                text="Houd de synthetische duurloop rustig.",
                meta={},
            )
        )


def test_one_search_finds_activities_notes_and_coach_messages(runtime) -> None:
    drop_workout_method(runtime)
    _seed(runtime)
    out = search.search(runtime, "SYNTHET")
    kinds = {g["kind"]: g["hits"] for g in out["groups"]}
    assert kinds["activities"][0]["link"] == "#/activity/g:1"
    assert kinds["notes"][0]["link"] == "#/dashboard/2026-11-03?section=diary"
    assert kinds["coach"][0]["link"].startswith("#/coach/report/")
    assert search.search(runtime, "s")["groups"] == []  # too short
    # % and _ are letters here, not wildcards.
    assert [g["kind"] for g in search.search(runtime, "100%")["groups"]] == ["activities"]
    assert search.search(runtime, "_")["groups"] == []


def test_search_api(runtime) -> None:
    _seed(runtime)
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    data = api.get("/api/search", params={"q": "rondje"}).json()["data"]
    assert data["query"] == "rondje" and {g["kind"] for g in data["groups"]} >= {
        "activities",
        "notes",
    }


def test_diary_search_finds_notes_and_checkin_notes(runtime):
    from datetime import date

    from vibesynergy.query import journal
    from vibesynergy.query.periods import Window

    day = date(2026, 3, 2)
    journal.add_note(runtime.engine, text="Sore Hamstring after hills", start=day, tags=["stress"])
    journal.add_note(runtime.engine, text="Easy week", start=day)
    journal.set_checkin(runtime.engine, day, note="felt a HAMSTRING twinge")
    span = Window(date(2026, 1, 1), date(2026, 12, 31))
    both = journal.search_entries(runtime.engine, span, "hamstr")
    assert [n["text"] for n in both["notes"]] == ["Sore Hamstring after hills"]
    assert len(both["checkins"]) == 1
    assert journal.search_entries(runtime.engine, span, "hamstr", "note")["checkins"] == []
    assert journal.search_entries(runtime.engine, span, "STRESS")["notes"]
    assert journal.search_entries(runtime.engine, span, "  ") == {"notes": [], "checkins": []}
    from vibesynergy.query import search

    hits = search.search(runtime, "hamstring")["groups"][0]["hits"]
    assert len(hits) == 2


def test_diary_route_search(runtime):
    from vibesynergy.query import journal

    journal.add_note(runtime.engine, text="Cold since yesterday", start=date(2026, 3, 2))
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    ok = client.get("/api/diary", params={"period": "all", "q": "OLD sin"}).json()["data"]
    assert [n["text"] for n in ok["notes"]] == ["Cold since yesterday"]
    assert ok["query"] == "OLD sin" and ok["events"] == []
    bad = client.get("/api/diary", params={"period": "all", "q": "x", "kind": "zzz"})
    assert bad.status_code >= 400


def test_checkins_projection_is_shared(runtime) -> None:
    from vibesynergy.query import journal
    from vibesynergy.query.periods import Window

    first, second = date(2026, 3, 2), date(2026, 3, 3)
    journal.set_checkin(runtime.engine, first, note="one")
    journal.set_checkin(runtime.engine, second, note="two")
    span = Window(first, second)
    full = journal.checkins(runtime.engine, span)
    assert [c["date"] for c in full] == ["2026-03-02", "2026-03-03"]
    assert all("subject_id" not in c and "updated_at" in c for c in full)
    portal = journal.checkins(runtime.engine, span, newest_first=True, with_updated_at=False)
    assert [c["date"] for c in portal] == ["2026-03-03", "2026-03-02"]
    assert all("updated_at" not in c and "subject_id" not in c for c in portal)
