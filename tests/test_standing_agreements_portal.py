"""The standing agreements on Build a plan: the routes, the chat's typed yes, an AI app's setting,
and the list in a phone-sized Chrome. Made-up data."""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from typing import Any

import pytest
from browser_helpers import AXE_TAGS, axe_script, portal_server, require_browser
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_chat import rt, said, tool_use  # noqa: F401
from test_chat_app import _send, _told
from test_strength_baseline_browser import AXE, PHONE, WIDTH

from vibesynergy.coach_runner import chat_app
from vibesynergy.core.timeutil import user_today
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    plan_model,
    plan_revision,
    standing_agreements,
    workout_library,
    workout_method,
    workout_rerender,
)
from vibesynergy.store.schema import plan_session

WRITE = {"x-vibesynergy": "portal"}
RDL = "DEADLIFT/ROMANIAN_DEADLIFT"
SINGLE = "DEADLIFT/SINGLE_LEG_ROMANIAN_DEADLIFT_WITH_DUMBBELL"
CHANGE = {"set": {"replace": RDL, "with": SINGLE, "workouts": ["strength_mt_b"]}}


def _plan(runtime: Any, lang: str = "en") -> list[date]:
    today = user_today()
    engine = runtime.engine
    plan_id = plan_model.create_plan(
        engine,
        name="Made up",
        start=today - timedelta(days=7),
        end=today + timedelta(days=60),
        reason="test",
        author="test",
    )["plan_id"]
    method = workout_method.load(engine)
    days, sessions = [today + timedelta(days=2 + 7 * n) for n in range(3)], []
    for day in days:
        done = workout_library.render("strength_mt_b", lang, method, on=day)
        sessions.append(
            {
                "id": f"{plan_id}:{day}:strength",
                "date": day,
                "name": done["name"],
                "sport": "WeightTraining",
                "description": done["text"],
                "slot": "strength",
                "template": workout_rerender.stamp(done, method, lang),
            }
        )
    plan_revision.apply(
        engine,
        reason="made",
        author="client:coach-runner",
        cause={"kind": "settings"},
        today=today,
        horizon_end=today + timedelta(days=60),
        plan_id=plan_id,
        sessions=sessions,
    )
    return days


def _with_single(runtime: Any) -> int:
    with runtime.engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(select(plan_session)).mappings()]
    return sum(SINGLE in plan_model.session_text(r) for r in rows)


def test_the_routes_preview_save_and_undo(runtime) -> None:
    _plan(runtime)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost", headers=WRITE)
    page = client.get("/api/plan/agreements").json()["data"]
    assert page["swaps"] == [] and page["vary"] == {}
    assert any(RDL in w["exercises"] for w in page["workouts"])
    found = client.post("/api/plan/agreements/preview", json={"change": CHANGE}).json()["data"]
    assert found["changed"] == 3 and _with_single(runtime) == 0
    done = client.post("/api/plan/agreements", json={"change": CHANGE}).json()["data"]
    assert done["changed"] == 3 and _with_single(runtime) == 3
    assert done["swaps"][0]["with_name"]["en"]
    assert client.post(f"/api/plan/revisions/{done['revision']}/revert", json={}).status_code == 200
    assert client.get("/api/plan/agreements").json()["data"]["swaps"] == []
    assert _with_single(runtime) == 0
    wrong = client.post("/api/plan/agreements", json={"change": {"stop": "a9"}})
    assert wrong.status_code == 400 and "not there" in wrong.json()["error"]


def test_the_chat_previews_first_and_saves_after_a_typed_yes(rt) -> None:  # noqa: F811
    _plan(rt)
    save = {"action": "agreement_save", "params": {"change": CHANGE}}
    look = {"action": "agreement_preview", "params": {"change": CHANGE}}
    model, _ = _send(
        rt,
        "Doe op kracht B voortaan de eenbenige deadlift",
        tool_use(chat_app.TOOL, look),
        tool_use(chat_app.TOOL, save, 2),
        said("Dit verandert 3 trainingen. Zal ik deze afspraak opslaan?"),
    )
    assert json.loads(_told(model))["data"]["changed"] == 3
    assert _with_single(rt) == 0
    _send(rt, "Ja", tool_use(chat_app.TOOL, save), said("Opgeslagen."))
    assert _with_single(rt) == 3
    assert standing_agreements.chosen(rt.settings.data_dir)["swaps"][0]["with"] == SINGLE


@pytest.mark.integration
def test_the_list_on_a_phone(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    _plan(runtime)
    shots = os.environ.get("VS_SHOTS")
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder?agreements=1")
        card = page.locator("[data-agreements]")
        card.wait_for(timeout=15000)

        def look(name: str) -> None:
            assert page.evaluate(WIDTH) <= PHONE["width"], name
            assert page.evaluate(AXE, ["[data-agreements]", AXE_TAGS]) == [], name
            if shots:
                card.screenshot(path=f"{shots}/{name}.png")

        assert "None yet" in card.locator("summary").first.inner_text()
        look("1-empty")
        card.locator("[data-sa-new]").click()
        card.locator("[name=workout]").select_option("strength_mt_b")
        card.locator("[name=was]").select_option(RDL)
        assert card.locator("[name=now] optgroup").first.locator("option").count() == 1
        card.locator("[name=now]").select_option(SINGLE)
        look("2-form")
        card.locator("[data-sa-form] [type=submit]").click()
        expect(card.locator("#sa-preview-title")).to_have_text("This changes 3 trainings")
        expect(card.locator("[data-sa-form]")).to_be_hidden()
        look("3-preview")
        card.locator("[data-sa-back]").click()
        expect(card.locator("[name=now]")).to_have_value(SINGLE)
        card.locator("[data-sa-form] [type=submit]").click()
        card.locator("[data-sa-save]").click()
        expect(card.locator("[data-sa-status]")).to_contain_text("3 trainings changed")
        assert _with_single(runtime) == 3
        look("4-saved")
        # Variation has its own question, and a change of the agreement keeps its id.
        card.locator("[name=vary][value=core]").check()
        card.locator("[data-sa-vary] [type=submit]").click()
        expect(card.locator("#sa-preview-title")).to_have_text("No planned training changes now")
        card.locator("[data-sa-save]").click()
        expect(card.locator("summary").first).to_contain_text("Variation in core")
        card.locator("[data-sa-edit]").click()
        card.locator("[name=weeks][value=other]").check(force=True)
        card.locator("[data-sa-form] [type=submit]").click()
        card.locator("[data-sa-save]").click()
        expect(card.locator("[data-sa-status]")).to_contain_text("changed")
        chosen = standing_agreements.chosen(runtime.settings.data_dir)
        assert [(s["id"], s["weeks"]) for s in chosen["swaps"]] == [("a1", "other")]
        card.locator("[data-sa-stop]").click()
        card.locator("[data-sa-save]").click()
        expect(card.locator("[data-sa-status]")).to_contain_text("changed")
        assert _with_single(runtime) == 0
        card.locator("[data-sa-status] button").click()  # undo
        expect(card.locator("[data-sa-edit]")).to_have_count(1)
        assert _with_single(runtime) > 0
        assert not errors
        browser.close()
