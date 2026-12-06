"""Limits (#332): lasting conditions the athlete trains around, next to the complaints.

One free text is the limit; VibeSynergy reads it ("Understood as …"), the athlete corrects
it by changing the wording and the AI coach by correcting the reading; every change is kept
with the plan revision it caused; ended limits stay. The builder and the workout library
leave out what a limit excludes. All texts, names and dates are made up.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import anyio
import pytest
from alembic import command
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import create_engine, inspect, select, text

from vibesynergy.i18n import Translator
from vibesynergy.mcp import roles
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    coach,
    limits,
    plan_builder,
    plan_changes,
    plan_model,
    plan_revision,
    workout_library,
    workout_method,
)
from vibesynergy.store import db
from vibesynergy.store.schema import athlete_limit_change, plan_session

TODAY = date(2026, 11, 9)  # a Monday
RACE = date(2027, 3, 7)
PORTAL = {"x-vibesynergy": "portal"}


# --- reading the athlete's words ------------------------------------------------------------


def test_the_parser_reads_exercises_sports_dates_and_kind() -> None:
    jumping = limits.parse("No jumping while the knee is sore", TODAY)
    assert jumping["exercises"] == [{"label": "jumping", "action": "exclude", "code": "PLYO"}]
    assert jumping["sports"] == [] and jumping["until"] is None and not jumping["temporary"]

    pressing = limits.parse("no overhead pressing for now, my shoulder needs rest", TODAY)
    assert pressing["exercises"][0]["code"] == "SHOULDER_PRESS"
    assert pressing["temporary"] and pressing["until"] is None

    # A kind of training (trail) pauses nothing: the AI coach reads it; the date is read.
    trail = limits.parse("no trail runs until the end of January, I prefer the road", TODAY)
    assert trail["sports"] == [] and trail["exercises"] == []
    assert trail["until"] == "2027-01-31" and trail["kind"] == "preference"

    # Dutch, a sport paused, a date without a year (the next one) and advised.
    swim = limits.parse("geen zwemmen tot 15 maart, advies van de fysio", TODAY)
    assert swim["sports"] == ["swim"] and swim["until"] == "2027-03-15"
    assert swim["kind"] == "advised"

    # "only" takes care, "no" leaves out; for n weeks gives the end.
    mixed = limits.parse("no box jumps, lunges only half depth for 3 weeks", TODAY)
    actions = {e["code"]: e["action"] for e in mixed["exercises"]}
    assert actions == {"PLYO": "exclude", "LUNGE": "adjust"}
    assert mixed["until"] == (TODAY + timedelta(days=21)).isoformat()


def test_understood_as_in_both_languages() -> None:
    reading = limits.parse("no box jumps, lunges only half depth until 1-2-2027", TODAY)
    assert limits.understood(reading) == (
        "Leave out jumping; take care with lunges; until 1-2-2027"
    )
    assert limits.understood(reading, Translator("nl")) == (
        "Laat springen weg; let op bij uitvalspassen; tot 1-2-2027"
    )
    nothing = limits.parse("I'd rather train in the morning", TODAY)
    assert "AI coach reads your words" in limits.understood(nothing)


def test_a_corrected_reading_is_checked() -> None:
    with pytest.raises(ValueError, match="Garmin exercise code"):
        limits.check_reading({"exercises": [{"code": "box jumps", "action": "exclude"}]})
    with pytest.raises(ValueError, match=r"reading\.sports"):
        limits.check_reading({"sports": ["trail"]})
    with pytest.raises(ValueError, match="unknown fields"):
        limits.check_reading({"severity": 3})
    ok = limits.check_reading(
        {"exercises": [{"label_contains": "box", "action": "exclude"}], "until": "2027-01-01"}
    )
    assert ok["temporary"] and ok["exercises"][0]["label"] == "box"


# --- add, change, end, with history ---------------------------------------------------------


def test_add_change_and_end_keep_every_version(runtime) -> None:
    engine = runtime.engine
    saved = limits.add(engine, "No jumping while the knee is sore", author="portal", today=TODAY)
    ident = saved["limit"]["id"]
    assert saved["limit"]["read_by"] == "parser" and saved["how"] == "added"

    changed = limits.change(
        engine, ident, author="client:made-up-app", today=TODAY, text="No jumping, no lunges"
    )
    assert changed["how"] == "changed"
    assert {e["code"] for e in changed["limit"]["reading"]["exercises"]} == {"PLYO", "LUNGE"}

    # The AI coach corrects the reading; the text stays the source.
    corrected = limits.change(
        engine,
        ident,
        author="client:coach-runner",
        today=TODAY,
        reading={"exercises": [{"code": "PLYO", "label": "jumping", "action": "exclude"}]},
        reason="lunges are fine with care, said the athlete",
    )
    assert corrected["limit"]["read_by"] == "ai"
    assert corrected["limit"]["text"] == "No jumping, no lunges"
    # Nothing new: no history row.
    assert (
        limits.change(engine, ident, author="portal", today=TODAY, text="No jumping, no lunges")[
            "change_id"
        ]
        is None
    )

    ended = limits.end(engine, ident, author="portal", today=TODAY + timedelta(days=30))
    item = ended["limit"]
    assert item["status"] == "ended" and item["ended_on"] == "2026-12-09"
    actions = [h["action"] for h in item["history"]]
    assert actions == ["end", "reading", "change", "add"]  # newest first
    change_row = item["history"][2]
    assert change_row["old_text"] == "No jumping while the knee is sore"
    assert change_row["new_text"] == "No jumping, no lunges"
    assert change_row["author"] == "client:made-up-app"
    # Ended stays, and cannot be changed or ended again.
    assert [i["id"] for i in limits.listing(engine, TODAY)] == [ident]
    assert limits.active_rows(engine) == []
    with pytest.raises(ValueError, match="has ended"):
        limits.change(engine, ident, author="portal", today=TODAY, text="again")
    with pytest.raises(ValueError, match="already ended"):
        limits.end(engine, ident, author="portal", today=TODAY)


def test_an_advised_limit_ended_early_asks_who_cleared_it(runtime) -> None:
    saved = limits.add(
        runtime.engine, "no runs until 1 March, my physio's advice", author="portal", today=TODAY
    )
    ident = saved["limit"]["id"]
    with pytest.raises(ValueError, match="who cleared it"):
        limits.end(runtime.engine, ident, author="portal", today=TODAY)
    done = limits.end(runtime.engine, ident, author="portal", today=TODAY, reason="my own decision")
    assert done["limit"]["end_reason"] == "my own decision"


def test_a_limit_shapes_only_its_period(runtime) -> None:
    saved = limits.add(runtime.engine, "no swimming for 2 weeks", author="portal", today=TODAY)
    rows = limits.active_rows(runtime.engine)
    assert "swim" in limits.paused_sports(rows, TODAY + timedelta(days=3))
    assert limits.paused_sports(rows, TODAY + timedelta(days=15)) == {}
    assert limits.paused_sports(rows, TODAY - timedelta(days=1)) == {}
    later = limits.get(runtime.engine, saved["limit"]["id"], TODAY + timedelta(days=15))
    assert later["past_until"] is True


# --- the workout library and the builder -----------------------------------------------------


def _strength_template(method) -> tuple[str, dict[str, Any]]:
    for template in workout_library.TEMPLATES:
        if template.sport == "strength" and method.has(template.id):
            codes = [e["code"] for e in method.values(template.id).get("exercises") or []]
            if any(c.startswith("SQUAT/") for c in codes):
                return template.id, workout_library.defaults(template.id, method)
    raise AssertionError("the seed has a strength workout with a squat")


def test_render_leaves_out_an_excluded_exercise_and_says_why() -> None:
    method = workout_method.seed_method()
    template, params = _strength_template(method)
    plain = workout_library.render(template, "nl", method, **params)
    assert "SQUAT/" in plain["text"] and "limits" not in plain
    rules = [
        {
            "id": "lim_x",
            "text": "geen squats",
            "exercises": [{"code": "SQUAT", "label": "squats", "action": "exclude"}],
        }
    ]
    limited = workout_library.render(template, "nl", method, limits=rules, **params)
    assert "SQUAT/" not in limited["text"]
    assert "Aangepast voor je beperking “geen squats”" in limited["text"]
    assert limited["limits"][0]["dropped"]
    assert limits.touched(limited["text"]) and not limits.touched(plain["text"])
    # A more specific rule to take care with keeps that one exercise.
    keep = next(
        e["code"]
        for e in method.values(template).get("exercises")
        if e["code"].startswith("SQUAT/")
    )
    rules[0]["exercises"].append({"code": keep, "label": "that squat", "action": "adjust"})
    careful = workout_library.render(template, "en", method, limits=rules, **params)
    assert keep in careful["text"] and "take care with" in careful["text"]


def _settings(rt) -> None:
    prefs.save(
        rt.settings.data_dir,
        {
            "plan_builder": {
                "goal": {"new": {"name": "Hometown 70.3", "date": RACE.isoformat()}},
                "sport": "triathlon",
                "distance": "middle",
                "type": "road",
                "hours_min": 6,
                "hours_max": 10,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": True,
            }
        },
    )


def _sessions(season: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for w in season["weeks"] for s in w["sessions"]]


def test_the_builder_leaves_out_an_excluded_exercise_and_a_paused_sport(runtime) -> None:
    _settings(runtime)
    before = _sessions(plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY))
    strength = [s for s in before if s["sport"] == "strength"]
    assert strength and any("SQUAT/" in s["description"] for s in strength)
    assert any(s["sport"] == "swim" for s in before)

    limits.add(runtime.engine, "no squats or lunges", author="portal", today=TODAY)
    until = TODAY + timedelta(days=28)
    limits.add(
        runtime.engine, f"no swimming until {until.isoformat()}", author="portal", today=TODAY
    )
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    after = _sessions(season)
    for s in after:
        if s["sport"] == "strength":
            assert "SQUAT/" not in s["description"] and "LUNGE/" not in s["description"]
            assert "Aangepast voor je beperking" in s["description"]
    swims = [date.fromisoformat(s["date"]) for s in after if s["sport"] == "swim"]
    assert swims and min(swims) > until  # paused for the period only
    assert any(n["kind"] == "limit" for n in season["notes"])


# --- the plan follows: one revision with cause, undo and the history's link ------------------


def _plan(rt) -> str:
    return plan_model.create_plan(
        rt.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 20),
        reason="new season",
        author="athlete",
    )["plan_id"]


def _strength_rows(rt) -> list[dict[str, Any]]:
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.status == "planned", plan_session.c.sport == "WeightTraining"
                )
            ).mappings()
            if not (r["slot"] or "").startswith("core")
        ]


def test_a_new_limit_is_one_revision_with_undo(runtime) -> None:
    _settings(runtime)
    _plan(runtime)
    plan_builder.apply(
        runtime.engine,
        runtime.settings.data_dir,
        TODAY,
        reason="build",
        author="client:coach-runner",
        cause={"kind": "build"},
        horizon_end=TODAY + timedelta(days=8),
    )
    assert any("SQUAT/" in plan_model.session_text(r) for r in _strength_rows(runtime))

    saved = limits.add(runtime.engine, "no squats", author="portal", today=TODAY)
    followed = limits.follow(runtime, saved, author="portal", today=TODAY)
    assert followed and followed["revision"] and not followed.get("error")
    rows = _strength_rows(runtime)
    assert rows and not any("SQUAT/" in plan_model.session_text(r) for r in rows)
    revision = plan_revision.get(runtime.engine, followed["revision"])
    assert revision["cause"]["kind"] == "limit"
    assert "Limit added" in revision["cause"]["text"] or "Beperking" in revision["cause"]["text"]
    assert revision["author"] == "athlete"  # never an agreement a later revision keeps
    with runtime.engine.connect() as conn:
        linked = conn.execute(
            select(athlete_limit_change.c.revision).where(
                athlete_limit_change.c.id == saved["change_id"]
            )
        ).scalar()
    assert linked == followed["revision"]

    # Undo brings the squats back.
    plan_revision.revert(
        runtime.engine, followed["revision"], author="athlete", today=TODAY, reason="undo"
    )
    assert any("SQUAT/" in plan_model.session_text(r) for r in _strength_rows(runtime))

    # Ending the limit rebuilds them as the method has them; the workout line goes.
    plan_revision_count = len(plan_revision.latest(runtime.engine, limit=50))
    limits.follow(
        runtime,
        limits.change(
            runtime.engine, saved["limit"]["id"], author="portal", today=TODAY, text="no squats now"
        ),
        author="portal",
        today=TODAY,
    )
    ended = limits.end(runtime.engine, saved["limit"]["id"], author="portal", today=TODAY)
    limits.follow(runtime, ended, author="portal", today=TODAY)
    rows = _strength_rows(runtime)
    assert any("SQUAT/" in plan_model.session_text(r) for r in rows)
    assert not any(limits.touched(plan_model.session_text(r)) for r in rows)
    assert len(plan_revision.latest(runtime.engine, limit=50)) > plan_revision_count


def test_follow_names_the_limit_in_the_cause(runtime) -> None:
    saved = limits.add(runtime.engine, "no planks", author="portal", today=TODAY)
    from vibesynergy.coach_runner import replan

    cause = replan.cause_of(runtime, {"limits": {"added": [saved["limit"]["id"]]}})
    assert cause["kind"] == "limit" and "no planks" in cause["text"]
    # Without a plan there is nothing to revise, and the limit stands.
    out = plan_changes.follow(
        runtime, limits={"added": [saved["limit"]["id"]]}, author="athlete", today=TODAY
    )
    assert out["revision"] is None


def test_the_replan_fingerprint_sees_a_limit_and_its_end(runtime) -> None:
    from vibesynergy.coach_runner import replan

    before = limits.fingerprint(runtime.engine, TODAY)
    saved = limits.add(runtime.engine, "no swimming for 1 week", author="portal", today=TODAY)
    now = limits.fingerprint(runtime.engine, TODAY)
    found = replan.limit_changes(before, now)
    assert found == {"added": [saved["limit"]["id"]], "sports": [saved["limit"]["id"]]}
    later = limits.fingerprint(runtime.engine, TODAY + timedelta(days=9))
    assert replan.limit_changes(now, later)["ended"] == [saved["limit"]["id"]]


# --- portal ------------------------------------------------------------------------------------


def test_the_complaints_page_shows_limits_understood_and_correctable(runtime) -> None:
    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    added = api.post(
        "/api/diary/limit?lang=nl",
        json={"text": "Geen springen zolang mijn knie zeurt"},
        headers=PORTAL,
    )
    assert added.status_code == 200, added.text
    item = added.json()["data"]
    assert item["understood"].startswith("Laat springen weg")
    # Corrected by changing the wording: read again.
    changed = api.post(
        f"/api/diary/limit/{item['id']}?lang=nl",
        json={"action": "change", "text": "Geen springen en geen uitvalspassen"},
        headers=PORTAL,
    )
    assert changed.status_code == 200, changed.text
    assert "uitvalspassen" in changed.json()["data"]["understood"]
    page = api.get("/api/injuries", params={"lang": "nl"}).json()["data"]
    (listed,) = page["limits"]
    assert [h["action"] for h in listed["history"]] == ["change", "add"]
    assert listed["history"][0]["author"] == "portal"
    ended = api.post(f"/api/diary/limit/{item['id']}", json={"action": "end"}, headers=PORTAL)
    assert ended.status_code == 200 and ended.json()["data"]["status"] == "ended"
    empty = api.post("/api/diary/limit", json={"text": "  "}, headers=PORTAL)
    assert empty.status_code == 400


def test_a_share_link_reads_limits_and_writes_only_with_write(runtime) -> None:
    from vibesynergy.portal.share import Share

    reader = Share("x", "physio", ("injuries",), can_write=False)
    writer = Share("y", "physio", ("injuries",), can_write=True)
    assert reader.allows("GET", "/injuries") and not reader.allows("POST", "/diary/limit")
    assert writer.allows("POST", "/diary/limit") and writer.allows("POST", "/diary/limit/lim_1")


# --- MCP: rights like the injury log, and the move out of coach memory ----------------------


def _call(rt, client: str, scopes: frozenset[str], tool: str, **arguments):
    async def go():
        tokens = set_connection(client, scopes=scopes, label=f"App {client}")
        try:
            async with Client(build_server(rt)) as session:
                return await session.call_tool(tool, arguments)
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def _data(result) -> dict:
    assert not result.is_error, result.content[0].text
    return result.structured_content["data"]


def test_mcp_limit_tools_have_the_rights_of_the_injury_log(runtime) -> None:
    roles.set_role(runtime.engine, "oa-advisor", roles.ADVISORY)
    read_only = _call(
        runtime, "oa-reader", frozenset({"read"}), "vibesynergy_limit_add", text="no planks"
    )
    assert read_only.is_error and "isn't allowed" in read_only.content[0].text
    # Every role may write the athlete's own words (OPEN), like vibesynergy_log_injury.
    diary = frozenset({"read", "diary.write"})
    added = _data(_call(runtime, "oa-advisor", diary, "vibesynergy_limit_add", text="no planks"))
    assert added["understood"].startswith("Leave out planks")
    corrected = _data(
        _call(
            runtime,
            "oa-advisor",
            diary,
            "vibesynergy_limit_change",
            limit_id=added["id"],
            reading={"exercises": [{"code": "PLANK", "label": "planks", "action": "adjust"}]},
        )
    )
    assert (
        corrected["read_by"] == "ai" and "take care with planks" in corrected["understood"].lower()
    )
    listed = _data(_call(runtime, "oa-reader", frozenset({"read"}), "vibesynergy_limits"))
    assert listed["limits"][0]["history"][0]["author"].startswith("client:")
    injuries = _data(_call(runtime, "oa-reader", frozenset({"read"}), "vibesynergy_injuries"))
    assert injuries["limits"][0]["text"] == "no planks"
    state = _data(_call(runtime, "oa-reader", frozenset({"read"}), "vibesynergy_coach_state"))
    assert state["limits"][0]["id"] == added["id"]
    ended = _data(
        _call(runtime, "oa-advisor", diary, "vibesynergy_limit_end", limit_id=added["id"])
    )
    assert ended["status"] == "ended"


def test_a_coach_memory_item_moves_into_limits_word_for_word(runtime) -> None:
    words = "No overhead pressing; my shoulder prefers it"
    coach.memory_write(
        runtime.engine,
        "add",
        reason="the athlete said so",
        actor="client:made-up-coach",
        kind="preference",
        text=words,
    )
    item = coach.state(runtime.engine, "context")["active"]["payload"]["constraints"][0]
    # An advisory AI coach may not move it, and coach.write is needed.
    roles.set_role(runtime.engine, "oa-advisor", roles.ADVISORY)
    refused = _call(
        runtime,
        "oa-advisor",
        frozenset({"read", "coach.write", "diary.write"}),
        "vibesynergy_limit_from_memory",
        item_id=item["id"],
        apply=True,
    )
    assert refused.is_error and "Refused by this connection's role" in refused.content[0].text
    roles.set_role(runtime.engine, "oa-own", roles.OWN)
    no_scope = _call(
        runtime,
        "oa-own",
        frozenset({"read", "diary.write"}),
        "vibesynergy_limit_from_memory",
        item_id=item["id"],
    )
    assert no_scope.is_error and "isn't allowed" in no_scope.content[0].text
    full = frozenset({"read", "coach.write", "diary.write"})
    shown = _data(
        _call(runtime, "oa-own", full, "vibesynergy_limit_from_memory", item_id=item["id"])
    )
    assert shown["applied"] is False and limits.listing(runtime.engine, TODAY) == []
    moved = _data(
        _call(
            runtime, "oa-own", full, "vibesynergy_limit_from_memory", item_id=item["id"], apply=True
        )
    )
    assert moved["applied"] and moved["limit"]["text"] == words
    assert moved["limit"]["origin"] == f"memory:{item['id']}"
    assert moved["limit"]["history"][0]["action"] == "from_memory"
    after = coach.state(runtime.engine, "context")["active"]["payload"]["constraints"]
    assert [r["active"] for r in after if r["id"] == item["id"]] == [False]
    again = _call(
        runtime, "oa-own", full, "vibesynergy_limit_from_memory", item_id=item["id"], apply=True
    )
    assert again.is_error


# --- migration ---------------------------------------------------------------------------------


def test_migration_0085_creates_and_drops_the_limit_tables(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'm.sqlite'}")
    try:
        db.upgrade(engine, "0084")
        assert "athlete_limit" not in inspect(engine).get_table_names()
        db.upgrade(engine, "0085")
        tables = set(inspect(engine).get_table_names())
        assert {"athlete_limit", "athlete_limit_change"} <= tables
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM athlete_limit")).scalar() == 0
        cfg = db._alembic_config()
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, "0084")
        tables = set(inspect(engine).get_table_names())
        assert not {"athlete_limit", "athlete_limit_change"} & tables
    finally:
        engine.dispose()
