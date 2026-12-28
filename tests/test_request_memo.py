"""The per-request memo (#594): a value asked for many times while one page is built is
worked out once, and the answer is the same as without it. Counts statements, not time, so
it does not depend on the machine."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from tests_helpers import add_public_url

from vibesynergy.core.config import load_settings
from vibesynergy.core.timeutil import Window
from vibesynergy.portal.app import create_portal_app, warm_up
from vibesynergy.query import journal, request_memo, training, views
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import dataset_state

DAY = date(2026, 3, 10)


@pytest.fixture
def web(env):
    add_public_url(env)
    rt = Runtime.open(load_settings())
    rt.migrate()
    yield rt
    rt.close()


@pytest.fixture
def statements(runtime):
    seen: list[str] = []

    def record(_conn, _cursor, statement, _params, _context, _many):
        seen.append(re.sub(r"\s+", " ", statement))

    event.listen(runtime.engine, "before_cursor_execute", record)
    yield seen
    event.remove(runtime.engine, "before_cursor_execute", record)


def from_note(seen: list[str]) -> list[str]:
    return [s for s in seen if re.search(r"FROM note\b", s)]


def test_once_computes_per_scope_and_forget_drops_it() -> None:
    calls: list[int] = []

    def compute() -> int:
        calls.append(1)
        return len(calls)

    assert request_memo.once("k", compute) == 1 and request_memo.once("k", compute) == 2  # no scope
    calls.clear()
    with request_memo.scope():
        assert request_memo.once("k", compute) == request_memo.once("k", compute) == 1
        request_memo.forget()
        assert request_memo.once("k", compute) == 2
    with request_memo.scope():
        assert request_memo.once("k", compute) == 3  # a new request starts empty
    assert not request_memo.active()


def test_tagged_days_are_the_same_with_and_without_the_memo(runtime) -> None:
    engine = runtime.engine
    journal.add_note(
        engine, text="Synthetic", start=DAY, end=DAY + timedelta(days=4), tags=["sick"]
    )
    journal.add_note(engine, text="Synthetic", start=DAY - timedelta(days=30), tags=["Sick"])
    journal.add_note(engine, text="Synthetic", start=DAY - timedelta(days=60), tags=["travel"])
    windows = [
        Window(DAY - timedelta(days=2), DAY),
        Window(DAY + timedelta(days=3), DAY + timedelta(days=20)),
        Window(DAY - timedelta(days=90), DAY + timedelta(days=90)),
        Window(DAY + timedelta(days=50), DAY + timedelta(days=60)),
    ]
    for tags in (["sick"], ["travel"], ["sick", "travel"], ["nothing"], []):
        plain = [journal.tagged_days(engine, w, tags) for w in windows]
        with request_memo.scope():
            memo = [journal.tagged_days(engine, w, tags) for w in windows]
        assert memo == plain
    assert len(journal.tagged_days(engine, windows[2], ["sick"])) == 6


def test_tagged_days_read_the_notes_once_per_request(runtime, statements) -> None:
    journal.add_note(runtime.engine, text="Synthetic", start=DAY, tags=["sick"])
    statements.clear()
    with request_memo.scope():
        for back in range(10):
            journal.tagged_days(
                runtime.engine, Window(DAY - timedelta(days=back * 7), DAY), ["sick"]
            )
    assert len(from_note(statements)) == 1


def test_a_note_written_in_the_request_is_seen_after(runtime) -> None:
    window = Window(DAY, DAY)
    with request_memo.scope():
        assert journal.tagged_days(runtime.engine, window, ["sick"]) == set()
        journal.add_note(runtime.engine, text="Synthetic", start=DAY, tags=["sick"])
        assert journal.tagged_days(runtime.engine, window, ["sick"]) == {DAY}


def test_the_timeline_is_built_once_per_request(runtime, statements) -> None:
    engine = runtime.engine
    first = training.threshold_timeline(engine)
    assert training.threshold_timeline(engine) is not first  # outside a request: always new
    with request_memo.scope():
        statements.clear()
        a = training.threshold_timeline(engine)
        built = len(statements)
        assert training.threshold_timeline(engine) is a and len(statements) == built
        assert training.threshold_timeline(engine, {"max_hr": 190}) is not a
        assert training.threshold_timeline(engine, {"max_hr": 190}) is training.threshold_timeline(
            engine, {"max_hr": 190}
        )


# Statements a page may spend on the diary notes and on the threshold zones. Before the memo
# the dashboard read the notes 10 times and the zones 8 times, Today read the notes 13 times.
BUDGET = {"/api/dashboard": (3, 4), "/api/today": (2, 0)}


@pytest.mark.parametrize("path", list(BUDGET))
def test_a_page_does_not_repeat_the_notes_and_zone_reads(web, path) -> None:
    seen: list[str] = []

    def record(_conn, _cursor, statement, _params, _context, _many):
        seen.append(re.sub(r"\s+", " ", statement))

    journal.add_note(web.engine, text="Synthetic", start=date.today(), tags=["sick"])
    client = TestClient(create_portal_app(web), base_url="https://server.example.ts.net:8447")
    client.get(path)  # the first call fills caches that are not this memo's business
    event.listen(web.engine, "before_cursor_execute", record)
    assert client.get(path).status_code == 200
    notes, zones = BUDGET[path]
    assert len(from_note(seen)) <= notes
    assert len([s for s in seen if "FROM zone_set" in s]) <= zones


def test_warm_up_asks_the_first_pages_and_never_fails() -> None:
    asked: list[str] = []
    queries: dict[str, bytes] = {}

    async def app(scope, receive, send) -> None:
        asked.append(scope["path"])
        queries[scope["path"]] = scope["query_string"]
        if scope["path"] == "/api/day":
            raise RuntimeError("synthetic failure")

    warm_up(app)
    first_pages = ["/api/dashboard", "/api/today", "/api/day", "/api/planning"]
    assert asked == [*first_pages, "/api/daily-coaching", "/api/bests"]
    assert queries["/api/bests"] == b"sport=all&period=last_365d"  # what the start page asks


def test_warm_up_runs_behind_the_login_gate(web, monkeypatch) -> None:
    """With a login required the warm-up would only get "Log in first": it calls the app
    behind the gate, in process (no address serves that)."""
    from vibesynergy.portal import app as portal_app

    called: list[object] = []
    monkeypatch.setattr(portal_app, "warm_up", called.append)
    create_portal_app(web)
    web.portal_warm_up()
    assert [type(app) for app in called] == [portal_app.RequestMemo]


def test_the_sync_status_is_read_once_per_request(runtime, statements) -> None:
    """The same answers as without the memo, whole, per source and per dataset."""
    now = datetime(2026, 3, 10, tzinfo=UTC)
    with runtime.engine.begin() as conn:
        for source, dataset in (("garmin", "sleep"), ("garmin", "hrv"), ("withings", "weight")):
            conn.execute(
                dataset_state.insert().values(
                    source=source, dataset=dataset, last_attempt_at=now, last_error="x"
                )
            )
    one = {("garmin", "hrv")}

    def ask() -> list:
        return [
            views.sync_status(runtime.engine, datasets=one),
            views.sync_status(runtime.engine, "garmin"),
            views.sync_status(runtime.engine),
            views.sync_status(runtime.engine, datasets=one),
            views.sync_status(runtime.engine, "withings", datasets=one),
        ]

    plain = ask()
    assert [len(x["problems"]) for x in plain] == [1, 2, 3, 1, 0]
    statements.clear()
    with request_memo.scope():
        assert ask() == plain
    # A few datasets asked before anything else are a small question of their own.
    assert len([s for s in statements if "FROM dataset_state" in s]) == 2
    assert not [s for s in statements if "FROM raw_item" in s]  # counted before (#931)
