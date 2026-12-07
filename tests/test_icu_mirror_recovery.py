"""#312: the intervals.icu mirror recovers from a crash between creating a copy and storing
its link, puts back a copy removed in intervals.icu, undoes a log entry only once, runs one
at a time, and refuses an undo when intervals.icu changed the session since."""

from __future__ import annotations

import threading
import time
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import delete, select
from test_icu_writes import DAY, EVENT, Api, _client, _seed

from vibesynergy.query import icu_plan, plan_model
from vibesynergy.store.schema import icu_event, plan_link

MONDAY = date(2026, 11, 2)


@pytest.fixture
def leading(runtime, monkeypatch):
    """A plan VibeSynergy leads with one session on Monday, seen from that Monday."""
    monkeypatch.setattr(plan_model, "utc_now", lambda: datetime(2026, 11, 2, 6, 0, tzinfo=UTC))
    _seed(runtime)  # the cached intervals.icu calendar the copies are kept in
    engine = runtime.engine
    plan_model.create_plan(
        engine, name="Lake 27", start=MONDAY, end=date(2026, 11, 29), reason="new", author="me"
    )
    saved = plan_model.set_session(
        engine,
        session_id=None,
        day=MONDAY,
        name="Duurloop Z2 40'",
        sport="Run",
        description="- 40m Z2 HR",
        reason="dag 1",
        author="Claude",
    )
    return runtime, saved["session_id"]


def _link(engine, sid: str):
    with engine.connect() as conn:
        return conn.execute(
            select(plan_link).where(
                plan_link.c.session_id == sid, plan_link.c.target == "intervals"
            )
        ).first()


def _drop_link(engine, sid: str) -> None:
    with engine.begin() as conn:
        conn.execute(delete(plan_link).where(plan_link.c.session_id == sid))


def test_a_copy_made_before_a_crash_is_adopted_not_made_twice(leading) -> None:
    runtime, sid = leading
    engine = runtime.engine
    api = Api(EVENT)
    first = plan_model.mirror(engine, _client(api))
    assert sid in first["created"] and first["errors"] == []
    made = _link(engine, sid).remote_id
    # The run stopped after intervals.icu made the copy but before its link was stored.
    _drop_link(engine, sid)
    posts = sum(1 for c in api.calls if c[0] == "POST")
    again = plan_model.mirror(engine, _client(api))
    assert again["errors"] == [] and again["adopted"] == [sid]
    assert sid not in again["created"]
    assert sum(1 for c in api.calls if c[0] == "POST") == posts
    assert _link(engine, sid).remote_id == made
    # Adopted: the next run sees it as unchanged.
    assert plan_model.mirror(engine, _client(api))["adopted"] == []


def test_an_adopted_copy_that_differs_is_updated_in_place(leading) -> None:
    runtime, sid = leading
    engine = runtime.engine
    api = Api(EVENT)
    plan_model.mirror(engine, _client(api))
    made = _link(engine, sid).remote_id
    _drop_link(engine, sid)
    plan_model.set_session(
        engine,
        session_id=sid,
        day=MONDAY,
        name="Duurloop Z2 45'",
        sport="Run",
        description="- 45m Z2 HR",
        reason="iets langer",
        author="Claude",
    )
    posts = sum(1 for c in api.calls if c[0] == "POST")
    out = plan_model.mirror(engine, _client(api))
    assert out["errors"] == [] and out["updated"] == [sid]
    assert sum(1 for c in api.calls if c[0] == "POST") == posts
    assert any(c[0] == "PUT" and c[1].endswith(f"/events/{made}") for c in api.calls)
    assert _link(engine, sid).remote_id == made


def test_a_copy_removed_in_intervals_is_made_again_and_linked(leading) -> None:
    runtime, sid = leading
    engine = runtime.engine
    api = Api(EVENT)
    plan_model.mirror(engine, _client(api))
    old = _link(engine, sid).remote_id
    # Removed in intervals.icu; the next sync no longer has it in the cache.
    api.events.pop(old)
    with engine.begin() as conn:
        conn.execute(delete(icu_event).where(icu_event.c.id == old))
    out = plan_model.mirror(engine, _client(api))
    assert out["errors"] == [] and out["created"] == [sid]
    assert out["put_back"] == [sid]
    new = _link(engine, sid).remote_id
    assert new != old and new in api.events
    assert api.events[new]["external_id"] == sid
    # Linked again: nothing more to do.
    again = plan_model.mirror(engine, _client(api))
    assert again["created"] == [] and again["put_back"] == []


def test_a_copy_only_missing_from_the_cache_is_left_for_the_next_sync(leading) -> None:
    runtime, sid = leading
    engine = runtime.engine
    api = Api(EVENT)
    plan_model.mirror(engine, _client(api))
    old = _link(engine, sid).remote_id
    with engine.begin() as conn:  # still in intervals.icu, only not cached
        conn.execute(delete(icu_event).where(icu_event.c.id == old))
    posts = sum(1 for c in api.calls if c[0] == "POST")
    out = plan_model.mirror(engine, _client(api))
    assert out["errors"] == [] and out["created"] == [] and out["put_back"] == []
    assert sum(1 for c in api.calls if c[0] == "POST") == posts
    assert _link(engine, sid).remote_id == old


def test_a_removed_copy_of_a_past_session_is_not_made_again(leading, monkeypatch) -> None:
    runtime, sid = leading
    engine = runtime.engine
    api = Api(EVENT)
    plan_model.mirror(engine, _client(api))
    old = _link(engine, sid).remote_id
    api.events.pop(old)
    with engine.begin() as conn:
        conn.execute(delete(icu_event).where(icu_event.c.id == old))
    monkeypatch.setattr(plan_model, "utc_now", lambda: datetime(2026, 11, 3, 6, 0, tzinfo=UTC))
    out = plan_model.mirror(engine, _client(api))
    assert out["created"] == [] and out["errors"] == []


def test_undoing_a_delete_twice_adds_the_session_once(runtime) -> None:
    version = _seed(runtime)
    api = Api(EVENT)
    client = _client(api)
    deleted = icu_plan.delete_event(
        runtime.engine,
        client,
        reason="Drop the easy run",
        expected_version=version,
        event_id="1001",
    )
    first = icu_plan.revert(
        runtime.engine, client, audit_id=deleted["audit_id"], reason="Put it back"
    )
    # The session is back under a new id, so the old id alone no longer stops a repeat.
    second = icu_plan.revert(
        runtime.engine, client, audit_id=deleted["audit_id"], reason="Put it back again"
    )
    assert sum(1 for c in api.calls if c[0] == "POST") == 1
    assert second["repeat"] is True
    assert second["event_id"] == first["event_id"] and second["audit_id"] == first["audit_id"]
    assert len(api.events) == 1


def test_undoing_a_create_twice_deletes_once(runtime) -> None:
    _seed(runtime)
    api = Api(EVENT)
    client = _client(api)
    created = icu_plan.create_event(
        runtime.engine,
        client,
        reason="Add strides",
        category="WORKOUT",
        start_date=DAY,
        name="Strides",
        sport="Run",
        external_id="2026-11-02:Run:strides",
    )
    icu_plan.revert(runtime.engine, client, audit_id=created["audit_id"], reason="Off")
    again = icu_plan.revert(runtime.engine, client, audit_id=created["audit_id"], reason="Off")
    assert again["repeat"] is True
    assert sum(1 for c in api.calls if c[0] == "DELETE") == 1


def test_undo_of_a_create_is_refused_when_intervals_changed_it(runtime) -> None:
    _seed(runtime)
    api = Api(EVENT)
    client = _client(api)
    created = icu_plan.create_event(
        runtime.engine,
        client,
        reason="Add strides",
        category="WORKOUT",
        start_date=DAY,
        name="Strides",
        sport="Run",
        external_id="2026-11-02:Run:strides",
    )
    eid = created["event_id"]
    api.events[eid].update(name="Strides x8", updated="2026-10-31T07:00:00.000Z")
    with pytest.raises(icu_plan.IcuWriteError, match="changed since"):
        icu_plan.revert(runtime.engine, client, audit_id=created["audit_id"], reason="Off")
    assert not any(c[0] == "DELETE" for c in api.calls)
    assert eid in api.events


def test_undo_of_a_move_is_refused_when_intervals_changed_it(runtime) -> None:
    version = _seed(runtime)
    api = Api(EVENT)
    client = _client(api)
    moved = icu_plan.move_event(
        runtime.engine,
        client,
        reason="Move it a day",
        expected_version=version,
        start_date=DAY + timedelta(days=1),
        event_id="1001",
    )
    puts = sum(1 for c in api.calls if c[0] == "PUT")
    api.events["1001"].update(
        start_date_local="2026-11-05T09:00:00", updated="2026-10-31T07:00:00.000Z"
    )
    with pytest.raises(icu_plan.IcuWriteError, match="changed since"):
        icu_plan.revert(runtime.engine, client, audit_id=moved["audit_id"], reason="Back")
    assert sum(1 for c in api.calls if c[0] == "PUT") == puts
    assert api.events["1001"]["start_date_local"] == "2026-11-05T09:00:00"


def test_a_second_mirror_run_waits_for_the_first(runtime, monkeypatch) -> None:
    engine = runtime.engine
    busy = 0
    most = 0
    guard = threading.Lock()

    def slow(engine, settings=None):
        nonlocal busy, most
        with guard:
            busy += 1
            most = max(most, busy)
        time.sleep(0.2)
        with guard:
            busy -= 1
        return {}

    monkeypatch.setattr(plan_model, "_run_mirror", slow)
    runs = [threading.Thread(target=plan_model.run_mirror, args=(engine,)) for _ in range(3)]
    for t in runs:
        t.start()
    for t in runs:
        t.join(timeout=10)
    assert most == 1


def test_a_mirror_gives_up_when_another_run_keeps_the_lock(runtime, monkeypatch) -> None:
    engine = runtime.engine
    path = plan_model._lock_path(engine)
    assert path is not None and path.parent.is_dir()
    monkeypatch.setattr(plan_model, "MIRROR_WAIT", 0.3)
    ran: list[bool] = []
    monkeypatch.setattr(plan_model, "_run_mirror", lambda *a, **k: ran.append(True))
    with plan_model.mirror_lock(engine):
        with pytest.raises(plan_model.MirrorBusy):
            plan_model.run_mirror(engine)  # the queued job: tried again later
        # After a sync the mirror never breaks the sync: it logs and goes on.
        assert plan_model.shadow_refresh(engine) is None
    assert ran == []
    plan_model.run_mirror(engine)
    assert ran == [True]
