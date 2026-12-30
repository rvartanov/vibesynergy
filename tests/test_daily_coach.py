"""Morning and evening coaching reads the coach feed and the fixed safety rules."""

from dataclasses import replace
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from test_evidence import START, put

from vibesynergy import alerts
from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.model import DailyMetric
from vibesynergy.portal import prefs
from vibesynergy.query import coach_workouts, journal
from vibesynergy.query import daily_coach as q
from vibesynergy.store.schema import coach_decision_log

DAY = START.date()
_TZ = ZoneInfo("Europe/Amsterdam")


def inputs(**changes):
    base = {
        "injuries": [],
        "tags": [],
        "recovery": {},
        "hrv_baseline": None,
        "checkin": None,
        "week": {"volume_ramp_pct": None},
    }
    return {**base, **changes}


def test_safety_rules_are_deterministic():
    assert q.safety(inputs()) == {"level": "ok", "rules": []}
    flag = {
        "short_sleep": inputs(recovery={"sleep.duration": 4 * 3600}),
        "low_readiness": inputs(recovery={"recovery.readiness": 20}),
        "low_hrv": inputs(hrv_baseline={"z": -2.0}),
        "sore": inputs(checkin={"soreness": 4}),
        "load_spike": inputs(week={"volume_ramp_pct": 60}),
        "pain_worsening": inputs(
            injuries=[{"latest_pain": 4, "flags": [{"level": "warn", "rule": "worsening"}]}]
        ),
    }
    for rule, data in flag.items():
        out = q.safety(data)
        assert out["level"] == "flag" and rule in out["rules"]
    refuse = {
        "affects_movement": inputs(
            injuries=[{"latest_pain": 2, "flags": [{"level": "stop", "rule": "affects_movement"}]}]
        ),
        "pain_7": inputs(injuries=[{"latest_pain": 7, "flags": []}]),
        "red_flag_note": inputs(tags=["fever"]),
        "sick": inputs(tags=["sick"]),
    }
    for rule, data in refuse.items():
        out = q.safety(data)
        assert out["level"] == "refuse" and rule in out["rules"]
    assert q.safety(inputs(injuries=[{"latest_pain": 2, "flags": []}]))["level"] == "ok"
    assert q.safety(inputs(recovery={}))["level"] == "ok"


def test_safety_partial_checkin(runtime):
    """A check-in with a null soreness score must not crash coaching for that day."""
    import anyio
    from fastapi.testclient import TestClient
    from mcp import Client
    from sqlalchemy.dialects.sqlite import insert

    from vibesynergy.mcp.identity import reset_connection, set_connection
    from vibesynergy.mcp.server import build_server
    from vibesynergy.portal.app import create_portal_app
    from vibesynergy.store.schema import checkin

    assert q.safety(inputs(checkin={"mood": 3})) == {"level": "ok", "rules": []}
    assert q.safety(inputs(checkin={"note": "x"})) == {"level": "ok", "rules": []}
    assert q.safety(inputs(checkin={})) == {"level": "ok", "rules": []}
    assert q.safety(inputs(checkin={"soreness": None, "mood": 3}))["level"] == "ok"
    assert "sore" in q.safety(inputs(checkin={"soreness": 4}))["rules"]

    day = today_in(runtime.settings.timezone)
    journal.set_checkin(runtime.engine, day, mood=3)
    assert q.capture(runtime, day, "morning")["inputs"]["safety"]["level"] == "ok"
    note_day = day - timedelta(days=1)
    journal.set_checkin(runtime.engine, note_day, note="x")
    assert q.capture(runtime, note_day, "morning")["inputs"]["safety"]["level"] == "ok"
    empty_day = day - timedelta(days=2)
    with runtime.engine.begin() as conn:
        conn.execute(insert(checkin).values(subject_id=1, date=empty_day, updated_at=utc_now()))
    assert q.capture(runtime, empty_day, "morning")["inputs"]["safety"]["level"] == "ok"

    client = TestClient(create_portal_app(runtime), base_url="http://127.0.0.1:8447")
    headers = {"x-vibesynergy": "portal"}
    saved = client.post(
        "/api/diary/checkin",
        json={"date": day.isoformat(), "mood": 3},
        headers=headers,
    )
    assert saved.status_code == 200
    coaching = client.get("/api/daily-coaching", params={"date": day.isoformat()})
    assert coaching.status_code == 200
    assert coaching.json()["data"]["automatic"] is False
    assert coaching.json()["data"]["narrative_enabled"] is False
    feed = client.get("/api/coach/feed")
    assert feed.status_code == 200

    async def call():
        tokens = set_connection("user", "user")
        try:
            async with Client(build_server(runtime)) as mcp:
                return await mcp.call_tool(
                    "vibesynergy_coach_write",
                    {
                        "entry_type": "morning",
                        "summary": "Easy 40 minutes.",
                        "idempotency_key": "partial-checkin-morning",
                        "for_date": day.isoformat(),
                        "safety": {"level": "ok", "colour": "green", "reasons": ["synthetic"]},
                    },
                )
        finally:
            reset_connection(tokens)

    result = anyio.run(call)
    assert result.structured_content["data"]["entry_type"] == "morning"
    morning = client.get("/api/daily-coaching", params={"date": day.isoformat()}).json()["data"]
    assert morning["morning"]["advice"]["interpretation"]["summary"] == "Easy 40 minutes."


def test_read_uses_safety_until_a_coach_writes(runtime):
    put(
        runtime,
        "garmin",
        DailyMetric(DAY, "sleep.duration", 4 * 3600, "s"),
    )
    for rid in runtime.raw.current_ids("garmin"):
        runtime.raw.mark_normalised(rid)
    snapshot = q.read(runtime, DAY)
    assert snapshot["automatic"] is False
    assert snapshot["narrative_enabled"] is False
    assert snapshot["morning"]["state"] == "no_coach"
    assert snapshot["morning"]["advice"] is None
    assert snapshot["morning"]["safety"]["level"] in {"ok", "flag", "refuse"}


def test_new_morning_coach_write_raises_an_alert(runtime):
    assert alerts._daily(runtime, None) == []
    since = utc_now() - timedelta(seconds=2)
    coach_workouts.coach_write(
        runtime.engine,
        entry_type="evening",
        summary="Evening only.",
        idempotency_key="alert-evening",
        for_date=DAY,
        author="client:coach",
    )
    assert alerts._daily(runtime, since) == []
    coach_workouts.coach_write(
        runtime.engine,
        entry_type="morning",
        summary="Keep today easy.",
        idempotency_key="alert-morning",
        for_date=DAY,
        author="client:coach",
    )
    found = alerts._daily(runtime, since)
    assert len(found) == 1
    assert found[0].kind == "daily_coach"
    assert found[0].text == "Messages from your AI coach: Keep today easy."
    assert found[0].detail == "Keep today easy."
    # The notice links to exactly the stored entry (#115).
    assert found[0].link == f"#/coach/report/{found[0].entry_id}"
    assert found[0].event is True
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    dutch = alerts._daily(runtime, since)
    assert dutch[0].text == "Berichten van je AI-coach: Keep today easy."
    assert dutch[0].detail == "Keep today easy."
    view = q.read(runtime, DAY)
    assert view["morning"]["source"] == "coach_decision_log"
    assert view["morning"]["advice"]["interpretation"]["summary"] == "Keep today easy."
    assert "daily_coach" in alerts.KINDS
    assert "ai_report" not in alerts.KINDS


def test_daily_coach_alert_quotes_each_note_and_skips_blanks(runtime):
    since = utc_now() - timedelta(seconds=2)
    prefix = "Take it easy today. " * 20
    alpha = f"{prefix}End alpha."
    beta = f"{prefix}End beta."
    with runtime.engine.begin() as conn:
        conn.execute(
            coach_decision_log.insert().values(
                subject_id=1,
                at=utc_now(),
                kind="note",
                author="client:coach",
                entry_type="morning",
                text=" \n\t ",
                meta={},
            )
        )
    first = coach_workouts.coach_write(
        runtime.engine,
        entry_type="morning",
        summary=alpha,
        idempotency_key="alert-alpha",
        for_date=DAY,
        author="client:coach",
    )
    second = coach_workouts.coach_write(
        runtime.engine,
        entry_type="morning",
        summary=beta,
        idempotency_key="alert-beta",
        for_date=DAY,
        author="client:coach",
    )
    found = alerts._daily(runtime, since)
    assert [item.detail for item in found] == [first["text"], second["text"]]
    assert found[0].detail.endswith("End alpha.")
    assert found[1].detail.endswith("End beta.")
    for item in found:
        heading, _, excerpt = item.text.partition(": ")
        assert heading == "Messages from your AI coach"
        assert 280 <= len(excerpt) <= 300
        assert excerpt.startswith("Take it easy today.")
        assert "End alpha." not in excerpt and "End beta." not in excerpt
        assert item.link == f"#/coach/report/{item.entry_id}"
        assert item.kind == "daily_coach"


def test_daily_coach_email_keeps_each_note_and_links_to_coach(runtime, monkeypatch):
    runtime.settings = replace(
        runtime.settings, server={"public_url": "https://server.example.ts.net"}
    )
    prefs.save(
        runtime.settings.data_dir,
        {"language": "nl", "alert_routes": {"daily_coach": ["email"]}},
    )
    monkeypatch.setattr(alerts, "channels", lambda settings, engine=None: {"email": True})
    monkeypatch.setattr(alerts, "collect", lambda rt, today, since=None: alerts._daily(rt, since))
    sent: list[tuple[str, str]] = []
    assert (
        alerts.check(runtime, send=lambda subject, body, channel: sent.append((subject, body)))[
            "new"
        ]
        == []
    )
    same = "Same words, two messages."
    coach_workouts.coach_write(
        runtime.engine,
        entry_type="morning",
        summary=same,
        idempotency_key="alert-same-1",
        for_date=DAY,
        author="client:coach",
    )
    coach_workouts.coach_write(
        runtime.engine,
        entry_type="morning",
        summary=same,
        idempotency_key="alert-same-2",
        for_date=DAY,
        author="client:coach",
    )
    alerts.check(runtime, send=lambda subject, body, channel: sent.append((subject, body)))
    assert len(sent) == 1
    subject, body = sent[0]
    # a short subject, and each note once, without label and excerpt in front.
    assert subject.startswith("VibeSynergy coach: ") and len(subject) <= 90
    assert "Note:" not in body and "Berichten van je AI-coach:" not in body
    assert body.count(same) == 2
    assert "https://server.example.ts.net:8447/#/coach" in body
    assert "#/dashboard" not in body


def test_a_load_only_flag_says_load_and_keeps_the_coach_advice(runtime):
    """a load spike is no reported complaint: no physio text, and a coach's advice stays."""
    text = q.fixed_safety_summary(runtime, "morning", "flag", ["load_spike"])
    assert "load" in text and "physiotherapist" not in text
    pain = q.fixed_safety_summary(runtime, "morning", "flag", ["pain"])
    assert "physiotherapist" in pain
    # Sore legs alone are no complaint either.
    legs = q.fixed_safety_summary(runtime, "morning", "flag", ["sore"])
    assert "sore" in legs and "physiotherapist" not in legs
    today = today_in(runtime.settings.timezone)
    ready = {
        "safety": {"level": "flag", "rules": ["load_spike"]},
        "interpretation": {"summary": "x"},
    }
    assert q.display_for(runtime, today, "morning", ready)["mode"] == "advice"
    sore = {"safety": {"level": "flag", "rules": ["load_spike", "sore"]}, "interpretation": {}}
    assert q.display_for(runtime, today, "morning", sore)["mode"] == "safety"


def test_a_rise_within_the_planned_hours_is_no_load_spike():
    """a build week that follows the plan does not flag, even after quiet weeks."""
    planned = inputs(
        week={
            "volume_ramp_pct": 80,
            "last_7d_moving_s": 7 * 3600,
            "planned_7d_moving_s": 6.5 * 3600,
        }
    )
    assert "load_spike" not in q.safety(planned)["rules"]
    over = inputs(
        week={
            "volume_ramp_pct": 80,
            "last_7d_moving_s": 9 * 3600,
            "planned_7d_moving_s": 6.5 * 3600,
        }
    )
    assert "load_spike" in q.safety(over)["rules"]
    no_plan = inputs(week={"volume_ramp_pct": 80, "last_7d_moving_s": 7 * 3600})
    assert "load_spike" in q.safety(no_plan)["rules"]


def test_a_training_you_give_is_no_hard_session_on_an_amber_day():
    """'Training geven …, Ext. interval kort' with you running along easy."""
    from vibesynergy.query import dashboard

    plan = {
        "today": [
            {
                "title": "Training geven Dorp, Ext. interval kort",
                "status": "today",
                "coached": True,
            }
        ],
        "next_race": None,
        "plan_phase": None,
    }
    text = dashboard._advice("amber", plan)
    assert "fine at an easy effort" in text and "swap" not in text


def test_an_archived_review_shows_no_safety_text(runtime):
    """an old block review with mixed rules is history, not advice for today."""
    today = today_in(runtime.settings.timezone)
    old = today - timedelta(days=30)
    ready = {"safety": {"level": "flag", "rules": ["load_spike", "low_hrv"]}}
    shown = q.display_for(runtime, old, "block", ready)
    assert shown["archive"] is True and shown["mode"] == "advice" and shown["safety_text"] is None


def test_mail_headline_cuts_at_a_clause_not_mid_word():
    from vibesynergy.alerts import _headline

    note = "Wo 4-11 ochtend: herstel goed (HRV 47 in band 42-56, RHR 45 vs 44,7). Zwemmen houden."
    assert _headline(note) == "Wo 4-11 ochtend: herstel goed"
    long = "Ochtend: " + "heel lange zin zonder haakje of punt " * 4
    out = _headline(long)
    assert out.endswith("…") and len(out) <= 70 and not out[:-1].endswith(" ")


def test_mail_headline_prefers_a_whole_clause_over_an_ellipsis():
    from vibesynergy.alerts import _headline

    text = (
        "Je rusthartslag ligt 5 bpm boven je gebruikelijke, vaak een vroeg teken van ziekte "
        "of overbelasting. Neem het rustig aan."
    )
    assert _headline(text) == "Je rusthartslag ligt 5 bpm boven je gebruikelijke"
    assert _headline("Kort, maar het past.") == "Kort, maar het past."


def test_measurements_alone_say_recovery_not_physiotherapist(runtime):
    """#54: low HRV, readiness and a short night are no reported complaint."""
    rules = ["low_hrv", "low_readiness", "short_sleep"]
    for kind in ("morning", "evening", "weekly", "block"):
        text = q.fixed_safety_summary(runtime, kind, "flag", rules)
        assert "physiotherapist" not in text and "reported" not in text
        assert "measurements" in text
        deep = q.fixed_safety_summary(runtime, kind, "refuse", ["deep_fatigue"])
        assert "physiotherapist" not in deep and "measurements" in deep
    # A reported complaint with them keeps the physio text.
    pain = q.fixed_safety_summary(runtime, "morning", "flag", [*rules, "sore", "pain"])
    assert "physiotherapist" in pain
    sick = q.fixed_safety_summary(runtime, "morning", "refuse", ["sick", "low_hrv"])
    assert "physiotherapist" in sick
    # Load alone keeps its own text.
    assert "load" in q.fixed_safety_summary(runtime, "morning", "flag", ["load_spike"])


# #684: the daily advice reads the dashboard's own load numbers, so the same ACWR flag
# (no hard work, never a refusal) shows in the morning and evening advice.
_LOAD = {"tsb": -5.0, "form": -8.0, "form_bands": None}


def test_acwr_alone_flags_above_the_boundary_and_never_refuses():
    over = q.safety(inputs(load={**_LOAD, "acwr": 1.51}))
    assert over == {"level": "flag", "rules": ["acwr_high"]}
    # The boundary itself (1.5) is not above it.
    assert q.safety(inputs(load={**_LOAD, "acwr": 1.5})) == {"level": "ok", "rules": []}


def test_acwr_with_complaints_keeps_the_stricter_level():
    high = {**_LOAD, "acwr": 1.8}
    sore = q.safety(inputs(load=high, checkin={"soreness": 4}))
    assert sore["level"] == "flag" and {"acwr_high", "sore"} <= set(sore["rules"])
    sick = q.safety(inputs(load=high, tags=["sick"]))
    assert sick["level"] == "refuse" and {"acwr_high", "sick"} <= set(sick["rules"])


def test_no_load_history_stays_ok():
    assert q.safety(inputs(load={"acwr": None, "tsb": None, "form": None, "form_bands": None})) == {
        "level": "ok",
        "rules": [],
    }
    assert q.safety(inputs()) == {"level": "ok", "rules": []}  # an older capture, no load block


def test_a_capture_carries_the_dashboard_load_and_its_flag(runtime, monkeypatch):
    from vibesynergy.query import dashboard

    block = {"acwr": 1.62, "tsb": -3.0, "form": -4.0, "form_bands": None}
    monkeypatch.setattr(dashboard, "_load", lambda engine, day, rt: {**block, "ctl": 40})
    for kind in q.KINDS:
        captured = q.capture(runtime, DAY, kind)
        assert captured["inputs"]["load"] == block
        assert captured["inputs"]["schema_version"] == q.SCHEMA_VERSION == 2
        assert captured["inputs"]["safety"] == {"level": "flag", "rules": ["acwr_high"]}
    # The load is part of the input digest.
    flagged = q.capture(runtime, DAY, "morning")["input_version"]
    monkeypatch.setattr(dashboard, "_load", lambda engine, day, rt: {**block, "acwr": 1.2})
    again = q.capture(runtime, DAY, "morning")
    assert again["input_version"] != flagged
    assert again["inputs"]["safety"] == {"level": "ok", "rules": []}


def test_a_capture_without_history_has_an_empty_load_and_stays_ok(runtime):
    captured = q.capture(runtime, DAY, "morning")
    assert captured["inputs"]["load"]["acwr"] is None
    assert captured["inputs"]["safety"]["level"] == "ok"


def test_the_load_is_read_from_the_snapshot_of_the_capture(runtime, monkeypatch):
    """An activity that lands during a capture is in none of its numbers, the load included."""
    from vibesynergy.query import dashboard, snapshot
    from vibesynergy.store.schema import activity_unified

    runtime.settings.athlete.update(max_hr=190, resting_hr=50)

    def add(ident: str, day) -> None:
        with runtime.engine.begin() as conn:
            conn.execute(
                activity_unified.insert().values(
                    group_id=ident, subject_id=1, sport="running", local_date=day,
                    start_utc=START + (day - DAY), moving_s=3600.0, elapsed_s=3600.0, avg_hr=150.0,
                    primary_source="files", sources=[ident], updated_at=utc_now(),
                )
            )  # fmt: skip

    add("first", DAY - timedelta(days=40))  # four weeks of training: load is judged
    add("earlier", DAY - timedelta(days=10))
    with runtime.engine.connect() as conn:
        conn.exec_driver_sql("BEGIN")
        reader = snapshot.SnapshotReader(conn)
        before = dashboard.coach_load(reader, DAY, runtime)
        add("landed-during-the-capture", DAY)
        assert dashboard.coach_load(reader, DAY, runtime) == before
    assert dashboard.coach_load(runtime.engine, DAY, runtime)["acwr"] > before["acwr"]
    # The capture hands its own reader over.
    seen = []
    real = dashboard.coach_load
    monkeypatch.setattr(
        dashboard,
        "coach_load",
        lambda engine, day, rt: seen.append(engine) or real(engine, day, rt),
    )
    q.capture(runtime, DAY, "morning")
    assert [type(e) for e in seen] == [snapshot.SnapshotReader]


def test_today_asks_once_for_its_own_days_without_week_and_block(runtime, monkeypatch) -> None:
    """The Today page asked for two whole days, each with week and block, to show at most two
    of their advices."""
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    day, before = DAY, DAY - timedelta(days=1)

    def write(when: date, kind: str) -> None:
        coach_workouts.coach_write(
            runtime.engine,
            entry_type=kind,
            summary=f"{kind} {when}",
            for_date=when,
            idempotency_key=f"{kind}-{when}",
            meta=coach_workouts.write_meta(runtime, entry_type=kind, for_date=when),
        )

    client = TestClient(create_portal_app(runtime), base_url="http://127.0.0.1:8447")

    def ask(when: date, **params) -> dict:
        reply = client.get("/api/daily-coaching", params={"date": when.isoformat(), **params})
        assert reply.status_code == 200
        return reply.json()["data"]

    assert ask(day, days_only=True)["evening_previous"] is None  # nothing written yet
    write(before, "evening")
    found = ask(day, days_only=True)
    assert not {"weekly", "weekly_previous", "block"} & set(found)
    # No advice today yet: last evening's, exactly as that day itself gives it.
    assert (
        found["evening_previous"]["advice"] and found["evening_previous"] == ask(before)["evening"]
    )
    # Yesterday failing to read does not take today away.
    real = q._view

    def broken(rt, when, kind, **kw):
        if when == before:
            raise RuntimeError("synthetic failure")
        return real(rt, when, kind, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(q, "_view", broken)
        found = ask(day, days_only=True)
        assert found["evening_previous"] is None and "morning" in found
    write(day, "morning")
    found, whole = ask(day, days_only=True), ask(day)
    assert found["evening_previous"] is None
    assert found["morning"]["advice"] and {k: found[k] for k in ("morning", "evening")} == {
        k: whole[k] for k in ("morning", "evening")
    }
