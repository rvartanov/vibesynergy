"""Retracting a coach feed entry (#80): append-only, left out of the feed, brief and context,
kept in the history; own entries only over MCP; undo; the one-off removal of entry 779."""

from __future__ import annotations

from datetime import date

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import func, select, text

from vibesynergy.core.timeutil import Window
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import coach_brief, coach_retract, coach_tasks, coach_workouts, predictions
from vibesynergy.store import db
from vibesynergy.store.schema import coach_decision_log

DAY = date(2026, 10, 11)
SCOPES = frozenset({"read", "coach.write"})
PORTAL = {"x-vibesynergy": "portal"}


def _write(rt, key: str, author: str = "client:coach-a", entry_type: str = "note") -> int:
    return coach_workouts.coach_write(
        rt.engine,
        entry_type=entry_type,
        summary=f"Text {key}",
        idempotency_key=key,
        for_date=DAY,
        author=author,
    )["id"]


def _call(rt, client: str, tool: str, **arguments):
    async def go():
        tokens = set_connection(client, author=f"client:{client}", scopes=SCOPES, label=client)
        try:
            async with Client(build_server(rt)) as session:
                return await session.call_tool(tool, arguments)
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def _count(rt) -> int:
    with rt.engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(coach_decision_log)).scalar_one()


def _snapshot(rt) -> list[tuple]:
    with rt.engine.connect() as conn:
        return [tuple(r) for r in conn.execute(select(coach_decision_log).order_by("id"))]


def _ids(entries) -> list[int]:
    return [e["id"] for e in entries]


def test_retracting_appends_a_row_and_changes_nothing_else(runtime) -> None:
    ident = _write(runtime, "n1")
    before = _snapshot(runtime)
    row = coach_retract.retract(runtime.engine, ident, "Wrong place", author="user")
    after = _snapshot(runtime)
    assert after[: len(before)] == before  # no row changed or deleted
    assert len(after) == len(before) + 1
    new = after[-1]
    assert new[0] == row["id"]
    stored = (
        runtime.engine.connect()
        .execute(select(coach_decision_log).where(coach_decision_log.c.id == row["id"]))
        .mappings()
        .one()
    )
    assert stored["entry_type"] == "retraction"
    assert stored["meta"] == {"retracts": ident, "reason": "Wrong place"}
    assert stored["author"] == "user"


def test_a_reason_is_required(runtime) -> None:
    ident = _write(runtime, "n1")
    for reason in ("", "   "):
        with pytest.raises(ValueError):
            coach_retract.retract(runtime.engine, ident, reason, author="user")
    assert _count(runtime) == 1


def test_a_retracted_entry_is_gone_from_feed_brief_and_context_but_in_history(runtime) -> None:
    keep = _write(runtime, "keep")
    gone = _write(runtime, "gone")
    coach_retract.retract(runtime.engine, gone, "Mistake", author="user")

    feed = coach_workouts.coach_feed(runtime)
    assert _ids(feed) == [keep]
    assert "retraction" not in {e["entry_type"] for e in feed}

    tokens = set_connection("coach-a", author="client:coach-a", scopes=SCOPES)
    try:
        brief = coach_brief._coach_entries(runtime)
    finally:
        reset_connection(tokens)
    assert len(brief) == 1
    assert brief[0]["summary"] == "Text keep"

    window = Window(DAY, DAY)
    assert _ids(predictions.coach_entries(runtime.engine, window)) == [keep]

    history = predictions.coach_entries(runtime.engine, window, include_retracted=True)
    by_id = {e["id"]: e for e in history}
    assert set(by_id) == {keep, gone}
    assert by_id[keep]["retracted"] is None
    info = by_id[gone]["retracted"]
    assert info["by"] == "user" and info["reason"] == "Mistake" and info["at"]

    from vibesynergy.coach_runner import context

    reports = context._recent_reports(runtime, DAY, {})
    assert [r["text"] for r in reports] == ["Text keep"]


def test_a_retracted_morning_does_not_count_as_a_run(runtime) -> None:
    ident = _write(runtime, "morning-2026-10-11", entry_type="morning")
    tracked = coach_tasks.BY_TRACKED["morning"]
    last, ran = coach_tasks._runs(runtime.engine, "morning", "morning", date(2026, 10, 1))
    assert last is not None and DAY in ran
    coach_retract.retract(runtime.engine, ident, "Wrong day", author="user")
    last, ran = coach_tasks._runs(runtime.engine, "morning", "morning", date(2026, 10, 1))
    assert last is None and DAY not in ran
    assert tracked is not None


def test_retracting_twice_returns_the_first_retraction(runtime) -> None:
    ident = _write(runtime, "n1")
    first = coach_retract.retract(runtime.engine, ident, "One", author="user")
    second = coach_retract.retract(runtime.engine, ident, "Two", author="user")
    assert second["id"] == first["id"] and second["reason"] == "One"
    assert _count(runtime) == 2


def test_undo_appends_a_restore_row_and_brings_the_entry_back(runtime) -> None:
    ident = _write(runtime, "n1")
    coach_retract.retract(runtime.engine, ident, "Oops", author="user")
    assert coach_workouts.coach_feed(runtime) == []
    before = _snapshot(runtime)
    coach_retract.restore(runtime.engine, ident, author="user")
    after = _snapshot(runtime)
    assert after[: len(before)] == before and len(after) == len(before) + 1
    with runtime.engine.connect() as conn:
        meta = conn.execute(
            select(coach_decision_log.c.meta).order_by(coach_decision_log.c.id.desc()).limit(1)
        ).scalar_one()
    assert meta == {"restores": ident}
    assert _ids(coach_workouts.coach_feed(runtime)) == [ident]
    with pytest.raises(ValueError):
        coach_retract.restore(runtime.engine, ident, author="user")
    # Retracting again after a restore is a new retraction.
    again = coach_retract.retract(runtime.engine, ident, "Again", author="user")
    assert again["reason"] == "Again"
    assert coach_workouts.coach_feed(runtime) == []


def test_mcp_retracts_only_the_clients_own_entries(runtime) -> None:
    mine = _write(runtime, "mine", author="client:coach-a")
    other = _write(runtime, "other", author="client:coach-b")
    refused = _call(runtime, "coach-a", "vibesynergy_coach_retract", entry_id=other, reason="r")
    assert refused.is_error
    assert _ids(coach_workouts.coach_feed(runtime)) == [other, mine]
    done = _call(runtime, "coach-a", "vibesynergy_coach_retract", entry_id=mine, reason="Mine")
    assert not done.is_error
    again = _call(runtime, "coach-a", "vibesynergy_coach_retract", entry_id=mine, reason="Later")
    assert not again.is_error
    assert again.structured_content["data"]["id"] == done.structured_content["data"]["id"]
    assert _ids(coach_workouts.coach_feed(runtime)) == [other]
    missing = _call(runtime, "coach-a", "vibesynergy_coach_retract", entry_id=999, reason="r")
    assert missing.is_error
    blank = _call(runtime, "coach-a", "vibesynergy_coach_retract", entry_id=mine, reason=" ")
    assert blank.is_error


def test_mcp_retract_needs_the_coach_write_scope(runtime) -> None:
    ident = _write(runtime, "mine", author="client:coach-a")

    async def go():
        tokens = set_connection(
            "coach-a", author="client:coach-a", scopes=frozenset({"read"}), label="a"
        )
        try:
            async with Client(build_server(runtime)) as session:
                return await session.call_tool(
                    "vibesynergy_coach_retract", {"entry_id": ident, "reason": "r"}
                )
        finally:
            reset_connection(tokens)

    assert anyio.run(go).is_error
    assert _ids(coach_workouts.coach_feed(runtime)) == [ident]


def test_mcp_entries_include_retracted(runtime) -> None:
    ident = _write(runtime, "mine", author="client:coach-a")
    _call(runtime, "coach-a", "vibesynergy_coach_retract", entry_id=ident, reason="Mine")
    plain = _call(
        runtime, "coach-a", "vibesynergy_coach_entries", period="2026-10-11"
    ).structured_content["data"]["entries"]
    assert plain == []
    full = _call(
        runtime, "coach-a", "vibesynergy_coach_entries", period="2026-10-11", include_retracted=True
    ).structured_content["data"]["entries"]
    assert [e["id"] for e in full] == [ident]
    assert full[0]["retracted"]["reason"] == "Mine"


def test_the_athlete_retracts_and_undoes_from_the_portal(runtime) -> None:
    ident = _write(runtime, "n1", author="client:coach-b")  # another app's entry: fine for him
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    assert (
        client.post(f"/api/coach/retract/{ident}", json={"reason": " "}, headers=PORTAL).status_code
        == 400
    )
    assert (
        client.post("/api/coach/retract/999", json={"reason": "x"}, headers=PORTAL).status_code
        == 404
    )
    ok = client.post(
        f"/api/coach/retract/{ident}", json={"reason": "Not for the feed"}, headers=PORTAL
    )
    assert ok.status_code == 200
    feed = client.get("/api/coach/feed", headers=PORTAL).json()["data"]["entries"]
    assert feed == []
    history = client.get("/api/coach/feed?include_retracted=true", headers=PORTAL).json()["data"][
        "entries"
    ]
    assert [e["id"] for e in history] == [ident]
    assert history[0]["retracted"]["reason"] == "Not for the feed"
    assert history[0]["retracted"]["by"] == "user"
    undo = client.post(f"/api/coach/retract/{ident}/undo", headers=PORTAL)
    assert undo.status_code == 200
    feed = client.get("/api/coach/feed", headers=PORTAL).json()["data"]["entries"]
    assert [e["id"] for e in feed] == [ident]
    assert client.post(f"/api/coach/retract/{ident}/undo", headers=PORTAL).status_code == 400


# The one-off removal of entry 779 (migration 0086).
OPENING = "Voor de bouwsessie (17-11)"


def _insert(conn, **over) -> None:
    row = {
        "id": 779,
        "at": "2026-11-17 16:48:02.000000",
        "kind": "note",
        "author": "client:x",
        "entry_type": "note",
        "text": OPENING + ": a note about the build.",
    }
    row.update(over)
    conn.execute(
        text(
            "INSERT INTO coach_decision_log "
            "(id, subject_id, at, kind, author, entry_type, text, meta) "
            "VALUES (:id, 1, :at, :kind, :author, :entry_type, :text, '{}')"
        ),
        row,
    )


def _migrate(tmp_path, rows: list[dict]) -> list[int]:
    engine = db.create_db_engine(tmp_path / "m.db")
    try:
        db.upgrade(engine, "0085")
        with engine.begin() as conn:
            for over in rows:
                _insert(conn, **over)
        db.upgrade(engine, "0086")
        with engine.connect() as conn:
            return [
                r[0] for r in conn.execute(text("SELECT id FROM coach_decision_log ORDER BY id"))
            ]
    finally:
        engine.dispose()


def test_migration_deletes_779_when_every_condition_matches(tmp_path, caplog) -> None:
    import logging

    with caplog.at_level(logging.INFO, logger="vibesynergy.store.migrations"):
        left = _migrate(tmp_path, [{}, {"id": 780}])
    assert left == [780]  # only 779 went
    assert "Coach entry 779 deleted" in caplog.text
    assert "build" not in caplog.text  # the text is never logged


@pytest.mark.parametrize(
    "over",
    [
        {"at": "2026-11-18 16:48:02.000000"},
        {"entry_type": "morning"},
        {"text": "Voor de bouwsessie (18-11): other"},
        {"text": "Iets anders"},
        {"text": "voor de bouwsessie (17-11): lowercase"},
        {"id": 778},
    ],
)
def test_migration_leaves_the_row_on_any_mismatch(tmp_path, over) -> None:
    ident = over.get("id", 779)
    assert _migrate(tmp_path, [over]) == [ident]


def test_migration_on_a_database_without_the_row_does_nothing(tmp_path) -> None:
    assert _migrate(tmp_path, []) == []


def test_the_retracted_ids_are_looked_up_once_per_query(runtime) -> None:
    """Not once per entry: that reads the whole log again for each one."""
    query = select(coach_decision_log.c.id).where(coach_retract.not_retracted())
    sql = str(query.compile(runtime.engine, compile_kwargs={"literal_binds": True}))
    with runtime.engine.connect() as conn:
        plan = [r[3] for r in conn.exec_driver_sql(f"EXPLAIN QUERY PLAN {sql}")]
    outer = plan[: next(i for i, step in enumerate(plan) if "retraction" in step)]
    assert not [step for step in outer if step.startswith("CORRELATED")], plan


def test_a_retraction_without_a_target_hides_nothing(runtime) -> None:
    kept = _write(runtime, "note:a")
    odd = _write(runtime, "note:b")
    with runtime.engine.begin() as conn:
        conn.execute(
            coach_decision_log.update()
            .where(coach_decision_log.c.id == odd)
            .values(entry_type=coach_retract.ENTRY_TYPE, meta={})
        )
        found = conn.execute(
            select(coach_decision_log.c.id).where(coach_retract.not_retracted())
        ).scalars()
        assert set(found) == {kept, odd}
