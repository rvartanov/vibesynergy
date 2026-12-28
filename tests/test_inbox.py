"""Waiting for you: decisions first, then notices."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import inbox, knowledge
from vibesynergy.store.schema import coach_decision_log


def test_proposals_count_and_a_missed_run_is_a_notice(runtime) -> None:
    assert inbox.count(runtime.engine) == 0
    # A morning run that happened once, then not: a notice, not a decision.
    with runtime.engine.begin() as conn:
        conn.execute(
            coach_decision_log.insert().values(
                subject_id=1,
                at=datetime(2026, 11, 1, 8, tzinfo=UTC),
                kind="note",
                author="Claude",
                entry_type="morning",
                idempotency_key="morning-2026-11-01",
                for_date=date(2026, 11, 1),
                text="x",
                meta={},
            )
        )
    out = inbox.inbox(runtime, date.today())
    assert out["count"] == 0 and out["decisions"] == []
    assert all(n["link"].startswith("#/") for n in out["notices"])

    knowledge.propose_change(
        runtime.engine,
        kind="article",
        target="evidence-synthetic",
        rationale="A new synthetic article",
        author="client:coach",
        changes={"title": "Synthetic", "body_md": "# Synthetic", "topic": "synthetic"},
    )
    out = inbox.inbox(runtime, date.today())
    # A text of the knowledge base is no decision for the bell: it waits with the methods.
    assert inbox.count(runtime.engine) == 0 and out["decisions"] == []


def test_portal_serves_the_inbox_and_the_count(runtime) -> None:
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    data = api.get("/api/inbox").json()["data"]
    assert set(data) == {
        "decisions",
        "notices",
        "count",
        "releases",
        "seen_at",
        "read",
        "now",
        "agreed",
    }
    bell = api.get("/api/inbox/count").json()["data"]
    assert bell == {"count": 0, "unread": len(data["notices"]), "seen_at": None, "read": []}


def test_the_bell_counts_unread_notices_until_they_are_read(runtime, monkeypatch) -> None:
    """The bell and the list agree: one read by itself, then all of them; what comes in
    after the list was made stays unread."""
    timed = {"kind": "model_fallback", "at": "2026-11-04T10:00:00+00:00", "link": "#/coach/tasks"}
    untimed = {"kind": "horizon_missing", "title": "Core", "date": "2026-11-05", "link": "#/x"}
    found = [timed, untimed]
    monkeypatch.setattr(inbox, "_notices", lambda rt, today: [dict(item) for item in found])
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    headers = {"X-VibeSynergy": "portal", "Origin": "http://localhost"}

    def look() -> tuple[list[bool], int]:
        rows = api.get("/api/inbox").json()["data"]["notices"]
        return [n["unread"] for n in rows], api.get("/api/inbox/count").json()["data"]["unread"]

    def seen(body: dict) -> int:
        return api.post("/api/inbox/seen", headers=headers, json=body).status_code

    assert look() == ([True, True], 2)
    page = api.get("/api/inbox").json()["data"]
    assert seen({"key": page["notices"][1]["key"]}) == 200
    assert look() == ([True, False], 1)
    assert seen({"until": "2026-11-04T10:00:00Z", "keys": [page["notices"][1]["key"]]}) == 200
    assert look() == ([False, False], 0)
    found.append({**timed, "at": "2026-11-04T10:00:01+00:00"})
    assert look() == ([False, False, True], 1)
    assert seen({"until": "yesterday"}) == 422
    assert seen({"key": "x" * 201}) == 400


def test_marking_as_read_sets_the_moment(runtime) -> None:
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    assert api.get("/api/inbox").json()["data"]["seen_at"] is None
    marked = api.post(
        "/api/inbox/seen",
        headers={"X-VibeSynergy": "portal", "Origin": "http://localhost"},
        json={},
    ).json()["data"]["seen_at"]
    assert datetime.fromisoformat(marked).tzinfo is not None
    assert api.get("/api/inbox").json()["data"]["seen_at"] == marked


def test_mark_seen_keeps_the_given_moment(runtime) -> None:
    now = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
    assert inbox.mark_seen(runtime.settings.data_dir, now) == now.isoformat()
    assert inbox.inbox(runtime, date(2026, 11, 4))["seen_at"] == now.isoformat()


def test_a_bad_seen_moment_is_refused() -> None:
    import pytest

    from vibesynergy.portal import prefs

    with pytest.raises(ValueError, match="inbox_seen_at"):
        prefs.save(Path("/nonexistent-never-written"), {"inbox_seen_at": "yesterday"})


def test_a_coach_task_is_a_notice_once_it_keeps_missing(runtime, monkeypatch) -> None:
    from vibesynergy.query import coach_tasks

    def tasks(*days):
        return lambda rt: [{"title": "Morning advice", "missing": list(days)}]

    def seen():
        found = inbox._notices(runtime, date(2026, 11, 9))
        return [n for n in found if n["kind"] == "coach_missed"]

    monkeypatch.setattr(coach_tasks, "status_for", tasks("2026-11-08"))
    assert seen() == []
    monkeypatch.setattr(coach_tasks, "status_for", tasks("2026-11-07", "2026-11-08"))
    (line,) = seen()
    assert line["count"] == 2 and line["date"] == "2026-11-08"


def test_a_workout_not_on_garmin_is_a_notice_the_day_before(runtime, monkeypatch) -> None:
    from vibesynergy.query import horizon

    wrong = [{"title": "Core", "date": f"2026-11-{d}", "cause": "not_sent"} for d in (10, 11)]
    monkeypatch.setattr(horizon, "status", lambda *a, **k: {"missing": wrong})
    found = inbox._notices(runtime, date(2026, 11, 9))
    assert [n["date"] for n in found if n["kind"] == "horizon_missing"] == ["2026-11-10"]


def test_your_own_revision_is_no_notice() -> None:
    from vibesynergy import alerts

    def own(author, **cause):
        return alerts._his_own({"author": author, "cause": cause})

    assert own("athlete") and own("portal")
    assert own("coach", request="Make Tuesday easier")
    assert not own("coach", kind="trigger")
    assert not own("portal", full_ai=True, request="x")
