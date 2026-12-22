# ruff: noqa: F811
"""Full AI mode (#844), step 5: what the settings card, the chat and the Coach page show.
All data is synthetic."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import insert
from test_coach_runner import enable
from test_full_ai import agent, save, set_token
from test_full_ai_changes import _data, _monday, _today, plan, rt, set_ride  # noqa: F401
from test_full_ai_season import concept, one, season, submit  # noqa: F401

from vibesynergy.coach_runner import full_ai
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat_approval, full_ai_page
from vibesynergy.store.schema import coach_run

WRITE = {"x-vibesynergy": "portal", "origin": "http://127.0.0.1"}


def view(rt):
    return full_ai_page.view(rt, runner_settings.load(rt))


def run(rt, job, cost, days_ago):
    at = utc_now() - timedelta(days=days_ago)
    with rt.engine.begin() as conn:
        conn.execute(
            insert(coach_run).values(
                run_key=f"{job}-{uuid4().hex}",
                job=job,
                for_date=at.date(),
                trigger="test",
                status="ok",
                started_at=at,
                updated_at=at,
                turns=1,
                input_tokens=0,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
                attempts=1,
                model="synthetic",
                cost_usd=cost,
            )
        )


def test_without_an_ai_coach_the_card_says_what_to_do_first(runtime):
    found = view(runtime)
    assert found["state"] == "off" and found["refusal"] == full_ai.RUNNER_OFF
    assert found["coach"] == {"app": False, "name": None}
    enable(runtime)
    assert view(runtime)["refusal"] is None


def test_the_card_names_the_app_that_has_it_or_would_get_it(runtime):
    agent(runtime)
    found = view(runtime)
    assert found["coach"]["app"] and found["coach"]["name"] and found["refusal"] is None
    assert found["estimate"] is None  # no API cost here
    set_token(runtime, revoked_at=utc_now())
    assert view(runtime)["refusal"] == full_ai.NO_CONNECTION


def test_the_estimate_comes_from_its_own_runs(runtime):
    enable(runtime)
    assert view(runtime)["estimate"]["monthly_usd"] is None
    # Ten days of runs: 10 dollars, of which four answers in the chat of half a dollar.
    run(runtime, "morning", 8.0, 9.999)
    for _ in range(4):
        run(runtime, "chat", 0.5, 1)
    run(runtime, "morning", 99.0, 40)  # too long ago
    found = full_ai_page.estimate(runtime, 2)
    assert found["runs"] == 5 and found["days"] == 10
    assert round(found["monthly_usd"]) == 60  # 30 for the runs, 30 for two answers a day
    assert round(full_ai_page.estimate(runtime, 0)["monthly_usd"]) == 30


def test_the_list_has_its_own_changes_only_and_says_when_one_is_undone(rt, plan):
    assert full_ai_page.changes(rt, _today(rt)) == {"on": True, "days": 28, "items": []}
    done = _data(set_ride(rt, plan[0], _monday(rt), 40))
    [item] = full_ai_page.changes(rt, _today(rt))["items"]
    assert item["kind"] == "change" and item["undo_available"] and item["why"]
    assert item["name"]
    chat_approval.undo(rt, done["change_id"])
    [item] = full_ai_page.changes(rt, _today(rt))["items"]
    assert item["status"] == "undone" and not item["undo_available"]
    save(rt, on=False)
    found = full_ai_page.changes(rt, _today(rt))
    assert not found["on"] and len(found["items"]) == 1  # what it did stays in sight
    assert not full_ai_page.changes(rt, _today(rt) + timedelta(days=40))["items"]


def test_a_season_change_is_one_line_with_its_weeks(rt, season):
    ident = concept(rt, season, sessions=[one(season + timedelta(days=2), 40)])
    assert submit(rt, ident)["status"] == "applied"
    [item] = full_ai_page.changes(rt, _today(rt))["items"]
    assert item["kind"] == "revision" and item["weeks"] and item["undo_available"]
    with TestClient(create_portal_app(rt), base_url="http://127.0.0.1") as client:
        assert client.post(
            f"/api/plan/revisions/{item['id']}/revert", json={}, headers=WRITE
        ).is_success
        [item] = client.get("/api/coach/full-ai/changes").json()["data"]["items"]
    assert item["status"] == "undone" and not item["undo_available"]


def test_the_main_chat_says_that_the_mode_is_on(rt):
    with TestClient(create_portal_app(rt), base_url="http://127.0.0.1") as client:
        assert client.get("/api/chat").json()["data"]["full_ai"] == "active"
        extra = client.post("/api/chat/sessions", json={}, headers=WRITE)
        session = extra.json()["data"]["session"]["id"]
        found = client.get("/api/chat", params={"session": session}).json()["data"]
        assert found["full_ai"] == "off"  # its messages are in the main chat only
        save(rt, on=False)
        assert client.get("/api/chat").json()["data"]["full_ai"] == "off"
