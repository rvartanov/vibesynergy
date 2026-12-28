"""The small form "What you can use" under an answer of the AI coach on a phone (#256): the
period filled in, Save adapts the plan, Undo brings it back. Synthetic data; the model is a
scripted fake."""

from datetime import timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_chat import DAY, NOW, FakeModel, enable, said, tool_use
from test_chat_functions import freeze

from vibesynergy.coach_runner import chat
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    equipment_plan,
    plan_builder,
    plan_revision,
    workout_library,
    workout_method,
    workout_rerender,
)

pytestmark = pytest.mark.integration
CHAT = "dialog.chat-dialog[open]"
SWIM = DAY + timedelta(days=8)


def _plan(runtime) -> None:
    method = workout_method.load(None)
    swim = workout_library.render("swim_endurance", "nl", method, on=SWIM)
    plan_revision.apply(
        runtime.engine,
        reason="made-up plan",
        author="athlete",
        cause={"kind": "build"},
        today=DAY,
        horizon_end=DAY + timedelta(days=13),
        plan_id="made-up",
        new_plan={"name": "Made up", "start": DAY, "end": DAY + timedelta(days=27)},
        sessions=[
            {
                "date": SWIM,
                "name": swim["name"],
                "sport": swim["type"],
                "description": swim["text"],
                "template": workout_rerender.stamp(swim, method, "nl"),
            }
        ],
    )


@pytest.mark.parametrize("width", [375, 320])
def test_the_form_in_the_chat(runtime, monkeypatch, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    _plan(runtime)
    enable(runtime)
    first, last = (DAY + timedelta(days=n) for n in (7, 13))
    shorter = last - timedelta(days=2)
    ask = {"items": ["pool"], "from": first.isoformat(), "to": last.isoformat()}
    fake = FakeModel(
        tool_use("chat_equipment_form", ask), said("Dan vervalt je zwemtraining van die week.")
    )
    chat.send(runtime, "Volgende week geen zwembad", client=fake, background=False)
    assert SWIM.isoformat() in str(fake.requests[1]["messages"])  # the coach knows the day

    def away() -> list:
        choice = plan_builder.chosen_settings(runtime.settings.data_dir).get("equipment") or {}
        return choice.get("away") or []

    def planned() -> int:
        return len(equipment_plan._rows(runtime.engine, "made-up", SWIM, SWIM))

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": width, "height": 812}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            page.goto(f"{base}/#/planning")
            page.locator("header .chat-open").click()
            card = page.locator(f"{CHAT} .chat-equipment-slot .fn-card")
            card.wait_for(timeout=30000)
            assert "Niet beschikbaar: Zwembad" in card.inner_text()
            assert card.get_by_label("Van").input_value() == first.isoformat()
            until = card.get_by_label("Tot en met")
            assert until.input_value() == last.isoformat()
            layout_settled(page, width)
            assert run_axe(page) == []
            assert page.locator(CHAT).evaluate("el => el.scrollWidth <= el.clientWidth")
            until.fill(DAY.isoformat())
            card.get_by_role("button", name="Opslaan").tap()
            assert "laatste dag" in card.locator("[data-error]").inner_text()
            assert away() == []
            card.get_by_label("Van").fill((DAY - timedelta(days=9)).isoformat())
            until.fill((DAY - timedelta(days=2)).isoformat())
            card.get_by_role("button", name="Opslaan").tap()
            assert "voorbij" in card.locator("[data-error]").inner_text()
            assert away() == []
            card.get_by_label("Van").fill(first.isoformat())
            until.fill(shorter.isoformat())
            # A longer absence stored elsewhere since: shown first, and nothing saved.
            longer = [{"item": "pool", "from": ask["from"], "to": ask["to"]}]
            equipment_plan.save(runtime, [], longer, DAY)
            card.get_by_role("button", name="Opslaan").tap()
            card.get_by_text("intussen veranderd").wait_for()
            assert "Komt in de plaats van" in card.locator("[data-replaced]").inner_text()
            assert until.input_value() == shorter.isoformat()
            assert away() == longer
            assert run_axe(page) == []
            equipment_plan.save(runtime, [], [], DAY)
            card.get_by_role("button", name="Opslaan").tap()
            card.get_by_text("intussen veranderd").wait_for()
            card.get_by_role("button", name="Opslaan").tap()
            undo = card.get_by_role("button", name="Ongedaan maken")
            undo.wait_for()
            assert "1 zwemtraining vervalt." in card.inner_text()
            assert away() == [{"item": "pool", "from": ask["from"], "to": shorter.isoformat()}]
            assert planned() == 0
            assert run_axe(page) == []
            undo.tap()
            card.get_by_text("Ongedaan gemaakt.").wait_for()
            assert away() == [] and planned() == 1
            # Saved again and opened again: the period as he saved it, and no Save.
            card.get_by_role("button", name="Opslaan").tap()
            undo.wait_for()
            page.reload()  # the chat opens again by itself
            card.get_by_text("Opgeslagen.").wait_for()
            assert card.get_by_label("Tot en met").input_value() == shorter.isoformat()
            assert card.get_by_role("button", name="Opslaan").count() == 0
            card.get_by_role("link", name="Toon alles").tap()
            row = page.locator("[data-available]")
            row.locator("[type=submit]").wait_for()
            assert row.evaluate("(x) => x.open")
            assert not errors, errors
        finally:
            browser.close()
