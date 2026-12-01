"""Garmin delivery from VibeSynergy's own plan, independent of intervals.icu (#232)."""

from __future__ import annotations

import logging
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from test_garmin_strength import BLOCK, Garmin

from vibesynergy import i18n
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    dashboard,
    garmin_strength,
    horizon,
    icu_plan,
    plan_model,
    plan_proposals,
    sport_types,
)
from vibesynergy.store.schema import audit_log, garmin_strength_delivery, plan_link, plan_session

TODAY = date(2026, 11, 2)
DAY = date(2026, 11, 3)
RUN = "Rustig.\n\n- 40m Z2 HR"


def _plan(runtime) -> None:
    plan_model.create_plan(
        runtime.engine,
        name="Example 27",
        start=TODAY,
        end=date(2026, 11, 29),
        reason="new season",
        author="athlete",
    )


def _session(runtime, sport: str | None, *, name="Duurloop Z2 40'", text_=RUN, day=DAY) -> str:
    return plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name=name,
        sport=sport,
        description=text_,
        reason="plan",
        author="Claude",
    )["session_id"]


def _stored_sport(runtime, session_id: str) -> str | None:
    with runtime.engine.connect() as conn:
        return conn.execute(
            select(plan_session.c.sport).where(plan_session.c.id == session_id)
        ).scalar()


# One sport vocabulary ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ("running", "Run"),
        ("RUN", "Run"),
        ("trail", "TrailRun"),
        ("ride", "Ride"),
        ("cycling", "Ride"),
        ("mtb", "MountainBikeRide"),
        ("swimming", "Swim"),
        ("strength", "WeightTraining"),
        ("weight_training", "WeightTraining"),
        ("workout", "Workout"),
        ("Walk", "Walk"),
    ],
)
def test_a_sport_is_stored_as_intervals_type(given: str, stored: str) -> None:
    assert sport_types.normalise(given) == stored


def test_a_session_with_a_lowercase_sport_is_stored_normalised(runtime) -> None:
    _plan(runtime)
    ident = _session(runtime, "running")
    assert _stored_sport(runtime, ident) == "Run"
    assert ident.endswith(":run")  # the id follows the stored sport


def test_an_unknown_sport_is_refused_with_the_allowed_ones(runtime) -> None:
    _plan(runtime)
    with pytest.raises(ValueError, match=r"unknown sport 'jumping'.*Run, TrailRun"):
        _session(runtime, "jumping")
    # A proposal for one is refused when it is made, not when it is approved.
    with pytest.raises(ValueError, match="unknown sport"):
        plan_proposals.describe(
            runtime.engine,
            "vibesynergy_plan_session_set",
            {"date": DAY.isoformat(), "name": "X", "sport": "jumping", "description": RUN},
        )


# Delivery without intervals.icu ---------------------------------------------------------------


def test_with_the_mirror_failing_a_planned_run_still_reaches_garmin(runtime, monkeypatch) -> None:
    _plan(runtime)
    ident = _session(runtime, "running")
    strength = _session(runtime, "strength", name="Kracht AA 40'", text_=BLOCK)

    def refuse(engine, client, **kwargs):
        raise icu_plan.IcuWriteError("intervals.icu refused the event (422)")

    monkeypatch.setattr(icu_plan, "create_event", refuse)
    out = plan_model.mirror(runtime.engine, None)
    assert {e["session_id"] for e in out["errors"]} == {ident, strength}

    api = Garmin()
    result = garmin_strength.reconcile(runtime.engine, lambda: api, TODAY, ("run",))
    assert result["delivered"] == 2 and result["errors"] == 0
    uploads = sorted(c[1] for c in api.calls if c[0] == "upload")
    assert uploads == ["⚡ Duurloop Z2 40'", "⚡ Kracht AA 40'"]
    with runtime.engine.connect() as conn:
        keys = set(conn.execute(select(garmin_strength_delivery.c.session_id)).scalars())
    assert keys == {ident, strength}  # keyed by the plan session, not by a copy

    # Nothing changed: no second delivery.
    def no_login():
        raise AssertionError("logged in to Garmin without a reason")

    assert garmin_strength.reconcile(runtime.engine, no_login, TODAY, ("run",))["delivered"] == 0

    # Skipped in the plan: taken off Garmin again.
    plan_model.skip_session(runtime.engine, session_id=ident, reason="ziek", author="Claude")
    api.calls.clear()
    result = garmin_strength.reconcile(runtime.engine, lambda: api, TODAY, ("run",))
    assert result["withdrawn"] == 1
    assert [c[0] for c in api.calls] == ["unschedule", "delete"]


def test_without_intervals_set_up_the_plan_still_reaches_garmin(runtime) -> None:
    _plan(runtime)
    _session(runtime, "Run")
    api = Garmin()
    assert garmin_strength.reconcile(runtime.engine, lambda: api, TODAY, ("run",))["delivered"] == 1
    # Not switched on for direct delivery: left to intervals.icu, as before.
    assert garmin_strength.reconcile(runtime.engine, Garmin, TODAY, ())["withdrawn"] == 1


# Mirror errors are visible --------------------------------------------------------------------


def test_a_failed_mirror_write_is_logged_audited_and_listed(runtime, monkeypatch, caplog) -> None:
    _plan(runtime)
    ident = _session(runtime, "Run")

    def refuse(engine, client, **kwargs):
        raise icu_plan.IcuWriteError("intervals.icu refused: unknown type")

    monkeypatch.setattr(icu_plan, "create_event", refuse)
    with caplog.at_level(logging.WARNING, logger="vibesynergy.query.plan_model"):
        plan_model.mirror(runtime.engine, None)
        plan_model.mirror(runtime.engine, None)  # the same reason again: one audit row
    assert "not copied to intervals.icu: intervals.icu refused: unknown type" in caplog.text
    with runtime.engine.connect() as conn:
        audited = conn.execute(
            select(audit_log.c.target, audit_log.c.outcome).where(
                audit_log.c.action == plan_model.COPY_FAILED
            )
        ).all()
    assert audited == [(ident, "error")]
    assert plan_model.copy_errors(runtime.engine) == [
        {
            "session_id": ident,
            "date": DAY.isoformat(),
            "name": "Duurloop Z2 40'",
            "sport": "Run",
            "error": "intervals.icu refused: unknown type",
        }
    ]
    # The failure is no copy: the "last copy" line does not count it.
    assert plan_model.last_copy(runtime.engine) is None

    # The settings line: Settings → Connections → intervals.icu.
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    sources = api.get("/api/settings").json()["data"]["sources"]
    icu = next(s for s in sources if s["id"] == "intervals_icu")
    assert [e["session_id"] for e in icu["plan_copy_errors"]] == [ident]

    # A copy that works clears the reason.
    monkeypatch.setattr(
        icu_plan, "create_event", lambda engine, client, **k: {"event_id": "77", "version": "v1"}
    )
    assert plan_model.mirror(runtime.engine, None)["errors"] == []
    assert plan_model.copy_errors(runtime.engine) == []


# The horizon card names the cause and offers "Try again" --------------------------------------


def _calendar(monkeypatch, sessions: list[tuple[str, tuple[str, str]]]) -> None:
    """The calendar merge as ``plan.plan`` gives it: these sessions, none on Garmin."""
    items = [
        {
            "source": "vibesynergy",
            "kind": "workout",
            "date": DAY,
            "title": title,
            "sport": sport,
            "session_id": ident,
            "garmin_copies": [],
        }
        for ident, (title, sport) in sessions
    ]
    monkeypatch.setattr(horizon.plan_q, "plan", lambda *a, **k: {"items": items})


def test_the_card_names_the_cause_and_a_fresh_change_is_pending(runtime, monkeypatch) -> None:
    _plan(runtime)
    run = _session(runtime, "Run")
    ride = _session(runtime, "Ride", name="Lange rit", text_="- 60m 65%")
    _calendar(
        monkeypatch, [(run, ("Duurloop Z2 40'", "running")), (ride, ("Lange rit", "cycling"))]
    )
    # Just changed: on its way, not a warning.
    fresh = horizon.status(runtime.engine, TODAY, 9, ("run",))
    assert {p["session_id"] for p in fresh["pending"]} == {run, ride}
    assert fresh["missing"] == []

    # intervals.icu refused the ride's copy (it delivers rides here); Garmin refused the run.
    with runtime.engine.begin() as conn:
        conn.execute(
            plan_link.insert().values(
                session_id=ride, target="intervals", last_error="422 unknown type"
            )
        )
        conn.execute(
            garmin_strength_delivery.insert().values(
                session_id=run,
                event_date=DAY,
                state=None,
                last_error="Garmin: invalid step",
                updated_at=utc_now(),
            )
        )
    later = utc_now() + timedelta(hours=1)
    out = horizon.status(runtime.engine, TODAY, 9, ("run",), now=later)
    causes = {m["session_id"]: (m["cause"], m["error"]) for m in out["missing"]}
    assert causes == {
        run: ("garmin_refused", "Garmin: invalid step"),
        ride: ("mirror_refused", "422 unknown type"),
    }
    assert out["pending"] == [] and out["level"] == "warn"

    # The start page says why, in the reader's language.
    tr = i18n.translator("nl")
    monkeypatch.setattr(dashboard, "_attention", lambda *a, **k: [])
    monkeypatch.setattr(dashboard, "_plan_checks", lambda *a, **k: [])
    attention = dashboard._attention_block(
        runtime.engine, TODAY, {}, {}, {}, [], tr, [], (9, ("run",), later)
    )
    lines = [a["message"] for a in attention if a["area"] == "plan"]
    assert any("Garmin nam hem niet aan." in line for line in lines)
    assert any("intervals.icu nam hem niet aan" in line for line in lines)


def test_try_again_queues_the_delivery_now(runtime) -> None:
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    write = {"x-vibesynergy": "portal", "origin": "http://localhost"}
    reply = api.post("/api/garmin/deliver_now", json={}, headers=write)
    assert reply.status_code == 200 and reply.json()["data"]["queued"] is True
    with runtime.engine.connect() as conn:
        kinds = set(conn.execute(text("SELECT kind FROM job")).scalars())
    assert {garmin_strength.JOB, plan_model.MIRROR_JOB} <= kinds


# Migrations -----------------------------------------------------------------------------------


def _downgrade(engine, revision: str) -> None:
    from alembic import command

    from vibesynergy.store import db

    cfg = db._alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, revision)


def test_migration_0071_moves_deliveries_to_their_session(tmp_path) -> None:
    from vibesynergy.store import db

    engine = db.create_db_engine(tmp_path / "deliver.db")
    try:
        db.upgrade(engine, "0070")
        now = "2026-11-01 08:00:00"
        with engine.begin() as conn:
            for ident, sport in (("p:2026-11-03:run", "Run"), ("p:2026-11-03:ride", "Ride")):
                conn.execute(
                    text(
                        "INSERT INTO plan_session (id, plan_id, date, sport, workout, status, "
                        "version) VALUES (:id, 'p', '2026-11-03', :sport, '{}', 'planned', 1)"
                    ),
                    {"id": ident, "sport": sport},
                )
            for ident, remote in (("p:2026-11-03:run", "101"), ("p:2026-11-03:ride", "102")):
                conn.execute(
                    text(
                        "INSERT INTO plan_link (session_id, target, remote_id) "
                        "VALUES (:id, 'intervals', :remote)"
                    ),
                    {"id": ident, "remote": remote},
                )
            for key in ("101", "brick:102+101", "999"):
                conn.execute(
                    text(
                        "INSERT INTO garmin_strength_delivery (icu_event_id, fingerprint, "
                        "state, updated_at) VALUES (:key, 'fp', 'delivered', :now)"
                    ),
                    {"key": key, "now": now},
                )
        db.upgrade(engine)
        with engine.connect() as conn:
            keys = set(
                conn.execute(text("SELECT session_id FROM garmin_strength_delivery")).scalars()
            )
        assert keys == {
            "p:2026-11-03:run",
            "brick:p:2026-11-03:ride+p:2026-11-03:run",
            "999",  # no session: kept as it was
        }
        _downgrade(engine, "0070")
        with engine.connect() as conn:
            keys = set(
                conn.execute(text("SELECT icu_event_id FROM garmin_strength_delivery")).scalars()
            )
        assert keys == {"101", "brick:102+101", "999"}
    finally:
        engine.dispose()


def test_migration_0072_fixes_lowercase_sports(tmp_path) -> None:
    from vibesynergy.store import db

    engine = db.create_db_engine(tmp_path / "sport.db")
    try:
        db.upgrade(engine, "0071")
        with engine.begin() as conn:
            for ident, sport in (("a", "running"), ("b", "strength"), ("c", "Ride"), ("d", "odd")):
                conn.execute(
                    text(
                        "INSERT INTO plan_session (id, plan_id, date, sport, workout, status, "
                        "version) VALUES (:id, 'p', '2026-11-03', :sport, '{}', 'planned', 1)"
                    ),
                    {"id": ident, "sport": sport},
                )
        db.upgrade(engine)
        with engine.connect() as conn:
            stored = dict(conn.execute(text("SELECT id, sport FROM plan_session")).all())
        assert stored == {"a": "Run", "b": "WeightTraining", "c": "Ride", "d": "odd"}
    finally:
        engine.dispose()
