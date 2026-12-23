"""#229 phase 4, the chain: the intervals.icu mirror of the whole season's week notes and
targets in one batch per revision (with put-backs counted, so no loop can start), the daily
advice after a revision that touches today or tomorrow, the season overview and the VS
calendar's "planned, can still change".

intervals.icu is an in-memory fake; nothing leaves the test. All names are synthetic."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from test_coach_runner import FakeModel, done, tool_use
from test_plan_model import _put
from test_race_events import FakeIcu
from test_replan_task import _next_monday, _season, _today
from test_replan_task import rt as rt
from tests_helpers import add_race

from vibesynergy.coach_runner import replan, runner, triggers
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    plan_conflict,
    plan_model,
    plan_revision,
    schedule,
    season_view,
)
from vibesynergy.store.schema import coach_run, icu_event, job, mirror_putback, plan_link

TODAY = date(2026, 11, 9)  # a Monday
HORIZON_END = TODAY + timedelta(days=8)
HEADERS = {"x-vibesynergy": "portal"}


def _plan(runtime) -> str:
    return plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 20 - 1),
        reason="new season",
        author="athlete",
    )["plan_id"]


def _week(runtime, n: int, **fields: Any) -> None:
    plan_model.set_week(runtime.engine, week=n, reason="season", author="athlete", **fields)


def _icu(runtime, external: str) -> dict[str, Any]:
    with runtime.engine.connect() as conn:
        return dict(
            conn.execute(select(icu_event).where(icu_event.c.external_id == external))
            .mappings()
            .one()
        )


def _outside_edit(runtime, client: FakeIcu, external: str, at: datetime, **values: Any) -> None:
    """Another app changes a copy in intervals.icu; the next sync caches it."""
    row = _icu(runtime, external)
    stamp = at.isoformat()
    client.events[row["id"]] = {**client.events[row["id"]], **values, "updated": stamp}
    with runtime.engine.begin() as conn:
        conn.execute(
            update(icu_event)
            .where(icu_event.c.id == row["id"])
            .values(
                **values,
                updated=at,
                raw={**(row["raw"] or {}), **values, "updated": stamp, "oauth_client_id": 77},
            )
        )


class Clock:
    def __init__(self, monkeypatch) -> None:
        self.at = datetime(2026, 11, 9, 19, 0, tzinfo=UTC)
        monkeypatch.setattr(plan_conflict, "utc_now", lambda: self.at)

    def later(self, **delta: float) -> datetime:
        self.at += timedelta(**delta)
        return self.at


# --- intervals.icu: the whole season's weeks, one batch, no put-back loop -----------------------


def test_week_notes_and_targets_of_the_whole_season_mirror_sessions_only_in_the_horizon(
    runtime,
) -> None:
    pid = _plan(runtime)
    _put(runtime, [])  # intervals.icu is synced: its calendar is in the cache
    _week(runtime, 1, note="Rustig begin.", phase="Base 1", kind="load", hours={"run": 5})
    _week(runtime, 18, note="Afbouw.", phase="Taper", kind="taper", hours={"run": 3})
    plan_model.set_target(
        runtime.engine, week=18, sport="run", time_s=10800, reason="season", author="athlete"
    )
    plan_revision.apply(
        runtime.engine,
        reason="season",
        author="athlete",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=HORIZON_END,
        sessions=[
            {
                "date": day,
                "name": "Duurloop 45'",
                "sport": "Run",
                "description": "Rustig.\n\nMain set\n- 45m Z2 HR",
                "layer": "season",
            }
            for day in (TODAY + timedelta(days=2), TODAY + timedelta(weeks=17, days=2))
        ],
    )
    client = FakeIcu()
    out = plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
    assert f"{pid}:week:18" in out["created"] and f"{pid}:target:18:run" in out["created"]
    assert f"{pid}:week:01" in out["created"]
    assert out["later"] == 1  # the session in week 18 waits for the horizon
    # Each copy remembers what it was, so an unchanged season writes nothing again.
    again = plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
    assert again["created"] == [] and again["updated"] == [] and again["put_back"] == []
    with runtime.engine.connect() as conn:
        links = {
            r.session_id
            for r in conn.execute(select(plan_link).where(plan_link.c.target == "intervals-week"))
        }
    assert {f"{pid}:week:01", f"{pid}:week:18", f"{pid}:target:18:run"} <= links
    # A new phase renames the week's note there; a new note alone keeps its name.
    _week(runtime, 18, phase="Race prep")
    plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
    copy = client.events[_icu(runtime, f"{pid}:week:18")["id"]]
    assert copy["name"].startswith("Wk 18 · Race prep")
    _week(runtime, 18, note="Afbouw, kort en scherp.")
    out = plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
    assert out["updated"] == [f"{pid}:week:18"]
    assert client.events[copy["id"]]["description"] == "Afbouw, kort en scherp."


def test_another_apps_change_to_a_week_note_is_put_back_counted_and_held(
    runtime, monkeypatch
) -> None:
    pid = _plan(runtime)
    _put(runtime, [])
    _week(runtime, 12, note="Opbouw.", phase="Build 2", kind="load", hours={"run": 6})
    client = FakeIcu()
    plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
    external = f"{pid}:week:12"
    clock = Clock(monkeypatch)
    for _ in range(3):
        _outside_edit(runtime, client, external, clock.at, description="Iets anders.")
        out = plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
        assert out["put_back"] == [external]
        assert client.events[_icu(runtime, external)["id"]]["description"] == "Opbouw."
        clock.later(minutes=20)
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(mirror_putback.c.item)).scalars().all()
    assert rows == [external] * 3
    # Three put-backs of the same note in one streak are a fight: the mirror stops.
    assert plan_conflict.held(runtime.engine, plan_conflict.INTERVALS)
    _outside_edit(runtime, client, external, clock.at, description="Weer anders.")
    out = plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
    assert out["held"] == [external] and out["put_back"] == []
    assert client.events[_icu(runtime, external)["id"]]["description"] == "Weer anders."
    # VibeSynergy's own change still goes out while held, and is no put-back.
    _week(runtime, 12, note="Opbouw, met heuvels.")
    out = plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
    assert out["updated"] == [external] and out["put_back"] == []


def test_a_copy_from_before_the_links_is_adopted_without_a_write(runtime) -> None:
    pid = _plan(runtime)
    _put(runtime, [])
    _week(runtime, 3, note="Basis.", phase="Base 1", kind="load")
    client = FakeIcu()
    plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
    with runtime.engine.begin() as conn:  # as an install from before phase 4 has it
        conn.execute(plan_link.delete().where(plan_link.c.target == "intervals-week"))
    client.calls.clear()
    out = plan_model.mirror(runtime.engine, client, plan_id=pid, horizon_end=HORIZON_END)
    assert out["updated"] == [] and client.calls == []
    with runtime.engine.connect() as conn:
        assert conn.execute(
            select(plan_link.c.session_id).where(plan_link.c.target == "intervals-week")
        ).scalars().all() == [f"{pid}:week:03"]


def _queued_mirrors(rt) -> int:
    with rt.engine.connect() as conn:
        return len(
            conn.execute(
                select(job.c.id).where(
                    job.c.kind == plan_model.MIRROR_JOB, job.c.status == "queued"
                )
            ).all()
        )


def test_a_replan_run_mirrors_its_revision_once_when_it_ends(rt, monkeypatch) -> None:
    _season(rt)
    today = _today(rt)
    b_day = _next_monday(today) + timedelta(weeks=8, days=6)
    b_race = add_race(rt.engine, "Hometown 10K", b_day, "B")
    payload = {"changes": {"races": {"added": [b_race]}}, "race_before": {}}
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        "vibesynergy.sources.intervals_icu.credentials.load", lambda *a, **k: object()
    )
    monkeypatch.setattr(
        "vibesynergy.sources.intervals_icu.client.IntervalsIcuClient.from_env",
        staticmethod(lambda: None),
    )
    monkeypatch.setattr("vibesynergy.query.race_mirror.mirror", lambda *a, **k: {"errors": []})

    def step(request):
        # While the run writes, the mirror waits, and nothing is queued per change.
        seen["in_progress"] = plan_model.revision_in_progress(rt.engine)
        seen["queued"] = _queued_mirrors(rt)
        seen["deferred"] = plan_model.run_mirror(rt.engine, rt.settings)
        found = plan_revision.latest(rt.engine, 1)[0]
        monday = max(w["monday"] for w in found["weeks"])
        return tool_use(
            "vibesynergy_revision_tune",
            {
                "reason": "Notitie bij de week.",
                "weeks": [{"monday": monday, "note": "Een rustige week."}],
            },
        )

    with rt.engine.begin() as conn:
        conn.execute(job.delete())
    result = runner.run(
        rt,
        "replan",
        "replan-batch",
        today,
        trigger="replan",
        payload=payload,
        client=FakeModel(step, done("Klaar.")),
    )
    assert result.status == "done", result.error
    assert seen["in_progress"] is True and seen["queued"] == 0
    assert (seen["deferred"] or {}).get("deferred") is True
    assert not plan_model.revision_in_progress(rt.engine)
    assert _queued_mirrors(rt) == 1  # one mirror for the builder's changes and the tuning


def test_a_failed_replan_run_still_queues_its_one_mirror(rt, monkeypatch) -> None:
    _season(rt)
    today = _today(rt)
    with rt.engine.begin() as conn:
        conn.execute(job.delete())
    monkeypatch.setattr(replan, "prepare", lambda *a, **k: (_ for _ in ()).throw(KeyError("x")))
    with pytest.raises(KeyError):
        runner.run(rt, "replan", "replan-fail", today, trigger="replan", payload={})
    assert _queued_mirrors(rt) == 1


# --- the daily advice after a revision -----------------------------------------------------------


def test_a_revision_that_touches_tomorrow_is_an_advice_change_and_waits_for_the_replan(
    rt,
) -> None:
    _season(rt)
    today = _today(rt)
    before = triggers.fingerprint(rt, today)
    far = plan_revision.apply(
        rt.engine,
        reason="Later in het seizoen",
        author="athlete",
        cause={"kind": "race"},
        today=today,
        horizon_end=today + timedelta(days=8),
        weeks=[{"monday": _next_monday(today) + timedelta(weeks=6), "note": "Ver weg."}],
    )
    assert far["revision"]
    assert triggers.fingerprint(rt, today)["revision"] == before["revision"]
    near = plan_revision.apply(
        rt.engine,
        reason="Morgen anders",
        author="athlete",
        cause={"kind": "race"},
        today=today,
        horizon_end=today + timedelta(days=8),
        weeks=[{"monday": today - timedelta(days=today.weekday()), "phase": "Taper"}],
    )
    after = triggers.fingerprint(rt, today)
    assert after["revision"] != before["revision"]
    # Undoing it is a change too.
    plan_revision.revert(rt.engine, near["revision"], author="portal", today=today)
    assert triggers.fingerprint(rt, today)["revision"] != after["revision"]
    # The advice of today made before the revision: the revision is what changed since.
    now = datetime.now(UTC)
    with rt.engine.begin() as conn:
        conn.execute(job.delete())
        conn.execute(
            coach_run.insert().values(
                job="morning",
                run_key=today.isoformat(),
                for_date=today,
                trigger="schedule",
                status="done",
                attempts=1,
                model="fake",
                started_at=now - timedelta(hours=1),
                updated_at=now - timedelta(hours=1),
                turns=1,
                input_tokens=0,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
                cost_usd=0.0,
                harness={"inputs": before},
            )
        )
    cfg = runner_settings.load(rt)
    found = triggers.check(rt, cfg, now)
    assert "revision" in found["changes"] and not found["busy"]
    # While a replan is queued, plan changes wait for it, so its tuning is in the advice too.
    rt.jobs.enqueue("coach_run", {"job": "replan", "run_key": "r1"}, dedupe_key="r1")
    assert triggers.check(rt, cfg, now)["busy"]


# --- the season overview and the calendar --------------------------------------------------------


def test_the_season_overview_has_every_week_races_events_and_the_latest_revision(rt) -> None:
    pid, race = _season(rt)
    today = _today(rt)
    b_day = _next_monday(today) + timedelta(weeks=8, days=6)
    add_race(rt.engine, "Hometown 10K", b_day, "B")
    horizon_end = today + timedelta(days=8)
    out = season_view.overview(rt.engine, today, horizon_end, data_dir=rt.settings.data_dir)
    weeks = out["weeks"]
    assert out["plan"]["id"] == pid
    assert weeks[0]["current"] and not any(w["current"] for w in weeks[1:])
    assert weeks[-1]["monday"] == (race - timedelta(days=race.weekday())).isoformat()
    assert out["goal"]["name"] == "Hometown Marathon" and out["goal"]["priority"] == "A"
    b_week = next(w for w in weeks if any(r["name"] == "Hometown 10K" for r in w["races"]))
    assert b_week["races"][0]["priority"] == "B"
    assert weeks[0]["horizon"] in ("within", "partly") and weeks[-1]["horizon"] == "beyond"
    assert any(w["phase"] for w in weeks) and any(w["hours"] for w in weeks)
    (latest,) = out["revisions"][:1]
    assert latest["subject"] == "plan_revision" and latest["diff"]["kind"] == "weeks"
    assert latest["link"] == f"#/planning/builder?revision={latest['id']}"
    # The portal reads it, and a share of Planning may too.
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    reply = client.get("/api/plan/season", headers=HEADERS)
    assert reply.status_code == 200
    data = reply.json()["data"]
    assert len(data["weeks"]) == len(weeks) and data["revisions"][0]["id"] == latest["id"]


def test_the_season_of_one_calendar_year_has_all_its_weeks(rt) -> None:
    """Calendar → Overview (#247) asks for the weeks of a year: every Monday whose week
    touches it, past weeks too, with this week still the current one."""
    _season(rt)
    today = _today(rt)
    horizon_end = today + timedelta(days=8)
    out = season_view.overview(
        rt.engine, today, horizon_end, data_dir=rt.settings.data_dir, year=today.year
    )
    mondays = [date.fromisoformat(w["monday"]) for w in out["weeks"]]
    first = date(today.year, 1, 1)
    assert mondays[0] == first - timedelta(days=first.weekday())
    assert mondays[-1] == date(today.year, 12, 31) - timedelta(
        days=date(today.year, 12, 31).weekday()
    )
    assert all(b - a == timedelta(weeks=1) for a, b in pairwise(mondays))
    (current,) = [w for w in out["weeks"] if w["current"]]
    assert current["monday"] == (today - timedelta(days=today.weekday())).isoformat()
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    reply = client.get("/api/plan/season", params={"year": today.year}, headers=HEADERS)
    assert reply.status_code == 200 and len(reply.json()["data"]["weeks"]) == len(mondays)
    assert client.get("/api/plan/season", params={"year": 1}, headers=HEADERS).status_code == 422


def test_the_calendar_marks_sessions_beyond_the_horizon(rt) -> None:
    _season(rt)
    today = _today(rt)
    horizon_end = today + timedelta(days=8)
    start = _next_monday(today)
    out = schedule.calendar(rt.engine, start, start + timedelta(days=20), today, horizon_end)
    planned = [(d["date"], p) for d in out["days"] for p in d["planned"]]
    assert planned
    for day, item in planned:
        assert item["tentative"] is (date.fromisoformat(day) > horizon_end)
    assert out["horizon_end"] == horizon_end.isoformat()
