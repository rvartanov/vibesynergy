"""The internal review of a season plan: judges apart from each other, one chair, one proposal.
The models are a scripted fake that answers by role; data is synthetic."""

from __future__ import annotations

import json
import os
from datetime import timedelta
from typing import Any

import pytest
from browser_helpers import AXE_TAGS, axe_script, portal_server, require_browser
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_coach_runner import KEY
from test_plan_review import DAY, MODEL, answer, at, finding, session  # noqa: F401
from test_strength_baseline_browser import AXE, PHONE, WIDTH

from vibesynergy.coach_runner import plan_panel, replan, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model, plan_revision
from vibesynergy.query import plan_panel as panel_q
from vibesynergy.query import plan_review as review_q
from vibesynergy.store.schema import coach_run, job

MONDAY = (DAY - timedelta(days=1)).isoformat()
ROLES = {
    "brengt dit schema de atleet bij zijn doel": "panel_goal",
    "is dit schema verantwoord op te bouwen": "panel_safety",
    "volgt dit schema de gekozen methode": "panel_method",
    "Je bent de voorzitter": "plan_panel",
}


class Panel:
    """Answers each call by the role its prompt gives it; the judges run at the same time."""

    def __init__(self, **answers: Any):
        self.answers = answers
        self.requests: dict[str, list[dict[str, Any]]] = {}

    def create(self, request):
        said = json.dumps(request["system"], ensure_ascii=False)
        role = next(r for words, r in ROLES.items() if words in said)
        self.requests.setdefault(role, []).append(request)
        reply = self.answers[role]
        if isinstance(reply, Exception):
            raise reply
        return reply


def chair(points=(), dropped=(), differ=(), summary="De opbouw naar het doel is te kort."):
    said = {
        "summary": summary,
        "points": list(points),
        "dropped": list(dropped),
        "differ": list(differ),
    }
    return answer(text=json.dumps(said))


@pytest.fixture
def rt(runtime):
    runner_settings.set_api_key(runtime, KEY)
    tasks = {t: MODEL for t in ("plan_panel", *panel_q.JUDGES)}
    runner_settings.save(runtime, {"enabled": True, "tasks": tasks})
    return runtime


@pytest.fixture
def use(monkeypatch):
    def install(**answers):
        fake = Panel(**answers)
        monkeypatch.setattr(runner, "_client", lambda rt, client=None, provider="": fake)
        return fake

    return install


def go(rt, key="revision-1"):
    return runner.run(rt, "plan_panel", key, DAY, trigger="event")


def test_every_judge_has_its_own_question_and_does_not_see_the_others(rt, use, session):  # noqa: F811
    fake = use(
        panel_goal=answer(finding(monday=MONDAY, found="De lange rit blijft te kort.")),
        panel_safety=answer(finding(session_id=session, level="look", found="Zware dag.")),
        panel_method=answer(),
        plan_panel=chair(
            [
                {
                    "from": [1],
                    "level": "problem",
                    "found": "Te korte ritten.",
                    "fix": "Verleng ze.",
                },
                {"from": [2], "level": "look", "found": "Een zware dag.", "fix": "Verplaats hem."},
            ],
            differ=["De een wil meer uren, de ander niet."],
        ),
    )
    result = go(rt)
    assert result.status == "done", result.error
    for judge in panel_q.JUDGES:
        (request,) = fake.requests[judge]
        assert "tools" not in request
        sent = request["messages"][0]["content"]
        assert session in sent and "blijft te kort" not in sent
    found = panel_q.outcome(rt.engine, DAY)
    assert found is not None
    assert found["verdict"] == "adjust" and not found["changed"] and not found["missing"]
    assert [p["found"] for p in found["points"]] == ["Te korte ritten.", "Een zware dag."]
    assert [p["by"] for p in found["points"]] == [["panel_goal"], ["panel_safety"]]
    assert found["points"][1]["name"] == "Duurrit Z2 60'"
    assert found["differ"] == ["De een wil meer uren, de ander niet."]
    with rt.engine.connect() as conn:
        rows = {r["job"]: r for r in conn.execute(select(coach_run)).mappings()}
    assert set(rows) >= {"plan_panel", *panel_q.JUDGES}  # each call its own cost
    assert all(rows[j]["cost_usd"] > 0 for j in ("plan_panel", *panel_q.JUDGES))


def test_the_plan_itself_stays_and_a_problem_becomes_work_for_one_proposal(
    rt,
    use,
    session,  # noqa: F811
    monkeypatch,
):
    before = plan_model.view(rt.engine, DAY, DAY + timedelta(days=20))
    handed: list[list[str]] = []
    monkeypatch.setattr(replan, "enabled", lambda rt: True)
    monkeypatch.setattr(replan, "queue_review", lambda rt, refs: handed.append(refs))
    monkeypatch.setattr(replan, "queue_now", lambda rt: pytest.fail("it waits like the others"))
    use(
        panel_goal=answer(finding(monday=MONDAY)),
        panel_safety=answer(),
        panel_method=answer(finding(session_id=session, level="look")),
        plan_panel=chair([{"from": [1]}, {"from": [2]}]),
    )
    result = go(rt)
    assert handed == [[f"{result.run_id}-0"]]  # the point to look at is not work
    assert plan_model.view(rt.engine, DAY, DAY + timedelta(days=20)) == before


def test_the_proposal_run_reads_the_finding_until_it_is_turned_down(rt, use, session):  # noqa: F811
    use(
        panel_goal=answer(finding(session_id=session)),
        panel_safety=answer(),
        panel_method=answer(),
        plan_panel=chair([{"from": [1]}]),
    )
    ref = f"{go(rt).run_id}-0"
    changes = {"plan_review": {"findings": [ref]}}
    (item,) = replan.cause_of(rt, changes, today=DAY)["items"]
    assert [f["session_id"] for f in item["findings"]] == [session]
    review_q.ignore(rt.engine, DAY, ref, "plan_panel")
    assert replan.cause_of(rt, changes, today=DAY)["items"] == []


def test_the_chair_cannot_add_a_point_nor_lose_a_problem_in_silence():
    goal = {"level": "problem", "found": "a", "fix": "b", "by": ["panel_goal"]}
    safe = {"level": "problem", "found": "c", "fix": "d", "by": ["panel_safety"]}
    look = {"level": "look", "found": "e", "fix": "f", "by": ["panel_method"]}
    said = {
        "points": [
            {"from": [9], "level": "problem", "found": "Verzonnen.", "fix": "Niets."},
            {"found": "Zonder bevinding.", "fix": "Niets."},
        ],
        "dropped": [{"number": 1, "why": "De uren kiest de atleet zelf."}, {"number": 2}],
    }
    found = plan_panel.merge(json.dumps(said), [goal, safe, look])
    assert [p["found"] for p in found["findings"]] == ["c"]  # dropped without a reason: back
    assert found["dropped"][0]["why"] == "De uren kiest de atleet zelf."


def test_two_judges_with_the_same_point_become_one_with_both_names():
    both = [
        {"level": "look", "found": "a", "fix": "b", "by": ["panel_goal"]},
        {"level": "problem", "found": "c", "fix": "d", "by": ["panel_method"]},
    ]
    (point,) = plan_panel.merge('{"points": [{"from": [1, 2]}]}', both)["findings"]
    assert point["by"] == ["panel_goal", "panel_method"] and point["level"] == "problem"


def test_a_problem_stays_a_problem_and_each_place_stays_a_point():
    one = {"level": "problem", "found": "a", "fix": "b", "by": ["panel_goal"], "monday": "x"}
    two = {"level": "problem", "found": "c", "fix": "d", "by": ["panel_safety"], "monday": "y"}
    said = {"points": [{"from": [1, 2], "level": "look", "found": "Samen.", "fix": "Zo."}]}
    found = plan_panel.merge(json.dumps(said), [one, two])["findings"]
    assert [(p["level"], p["monday"], p["found"]) for p in found] == [
        ("problem", "x", "Samen."),
        ("problem", "y", "c"),
    ]


@pytest.mark.parametrize("text", ["", "geen json", '{"points": 3}', "[]"])
def test_an_answer_in_another_form_fails_the_run(text):
    with pytest.raises(ValueError):
        plan_panel.merge(text, [])


def test_one_silent_judge_is_named_and_two_stop_the_review(rt, use, session):  # noqa: F811
    use(
        panel_goal=answer(),
        panel_safety=answer(text="dit is geen antwoord"),
        panel_method=answer(),
        plan_panel=chair(summary="Goed zoals het is."),
    )
    assert go(rt).status == "done"
    found = panel_q.outcome(rt.engine, DAY)
    assert found is not None
    assert found["missing"] == ["panel_safety"] and found["verdict"] == "good"
    use(
        panel_goal=answer(text="x"),
        panel_safety=answer(text="x"),
        panel_method=answer(),
        plan_panel=RuntimeError("the chair is not asked"),
    )
    assert go(rt, "revision-2").status == "failed"
    kept = panel_q.outcome(rt.engine, DAY)
    assert kept is not None and kept["at"] == found["at"]  # the last good one stays


def test_it_waits_for_models_and_can_be_switched_off(rt):
    cfg = runner_settings.load(rt)
    assert plan_panel.why_not(rt, cfg) is None
    runner_settings.save(rt, {"tasks": {"plan_panel": {**MODEL, "on": False}}})
    assert plan_panel.why_not(rt, runner_settings.load(rt)) == "off"


def test_without_a_choice_nothing_runs(runtime):
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(runtime, {"enabled": True, "tasks": {}})
    assert plan_panel.why_not(runtime, runner_settings.load(runtime)) == "models"


def _revise(rt, days: int, cause: str = "settings") -> int:
    """A revision that puts a session on each of ``days`` weeks."""
    plan_id = plan_model.current_plan_id(rt.engine)
    end = DAY + timedelta(days=7 * days)
    sessions = [
        {
            "id": f"{plan_id}:{n}:{cause}",
            "date": DAY + timedelta(days=3 + 7 * n),
            "name": "Duurloop",
            "sport": "Run",
            "description": "Main set\n- 40m 65-75%",
            "slot": "run",
        }
        for n in range(days)
    ]
    return plan_revision.apply(
        rt.engine,
        reason="made",
        author="athlete",
        cause={"kind": cause},
        today=DAY,
        horizon_end=end,
        plan_id=plan_id,
        sessions=sessions,
    )["revision"]


@pytest.mark.parametrize(
    ("weeks", "cause", "wanted"),
    [(8, "settings", True), (1, "settings", False), (8, "plan_review", False)],
)
def test_only_a_rebuilt_plan_is_reviewed_once(rt, session, weeks, cause, wanted):  # noqa: F811
    revision = _revise(rt, weeks, cause)
    cfg = runner_settings.load(rt)
    from vibesynergy.core.timeutil import utc_now

    now = utc_now()
    assert plan_panel.due(rt, cfg, now) is None  # it may still be fine-tuned
    found = plan_panel.due(rt, cfg, now + timedelta(minutes=11))
    assert (found is not None) is wanted
    if found:
        assert found["run_key"] == f"revision-{revision}"
        assert plan_panel.due(rt, cfg, now + timedelta(days=2)) is None


def test_a_small_change_after_a_rebuild_does_not_hide_it(rt, session):  # noqa: F811
    from vibesynergy.core.timeutil import utc_now

    revision = _revise(rt, 8)
    _revise(rt, 1, "group")
    found = plan_panel.due(rt, runner_settings.load(rt), utc_now() + timedelta(minutes=11))
    assert found is not None and found["run_key"] == f"revision-{revision}"


def test_a_plan_reviewed_on_request_is_not_reviewed_again(rt, use, session):  # noqa: F811
    from vibesynergy.core.timeutil import utc_now

    _revise(rt, 8)
    use(
        panel_goal=answer(),
        panel_safety=answer(),
        panel_method=answer(),
        plan_panel=chair(summary="Goed zoals het is."),
    )
    assert go(rt, "asked-1").status == "done"
    later = utc_now() + timedelta(minutes=11)
    assert plan_panel.due(rt, runner_settings.load(rt), later) is None


def test_only_training_counts_as_a_changed_week():
    def week(n: int, **after: Any) -> dict[str, Any]:
        day = (DAY + timedelta(days=7 * n)).isoformat()
        return {"monday": day, "before": {"note": "a", "kind": "load"}, "after": after}

    notes = [week(n, note="b", kind="load") for n in range(6)]
    assert plan_panel._touched({"weeks": notes}) == 0
    assert plan_panel._touched({"weeks": [*notes, week(1, note="b", kind="recovery")]}) == 1


def test_the_page_promises_no_proposal_while_the_plan_revision_is_off(rt, monkeypatch):
    monkeypatch.setattr(replan, "enabled", lambda rt: True)
    assert plan_panel.state(rt, DAY)["proposes"]
    runner_settings.save(rt, {"tasks": {"replan": {"on": False}}})
    assert not plan_panel.state(rt, DAY)["proposes"]


def test_the_button_queues_one_review_and_says_why_it_cannot(rt, session):  # noqa: F811
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    head = {"x-vibesynergy": "portal"}
    panel = client.get("/api/plan/panel").json()["data"]["panel"]
    assert panel["blocked"] is None and panel["outcome"] is None and panel["asks"] == 4
    started = client.post("/api/plan/panel", json={}, headers=head)
    assert started.status_code == 200 and started.json()["data"]["panel"]["running"]
    assert schedule.waiting(rt, "plan_panel")
    again = client.post("/api/plan/panel", json={}, headers=head)
    assert again.status_code == 409
    runner_settings.save(rt, {"tasks": {"plan_panel": {**MODEL, "on": False}}})
    assert client.get("/api/plan/panel").json()["data"]["panel"]["blocked"] == "off"


def test_a_point_you_turn_down_stays_away(rt, use, session):  # noqa: F811
    use(
        panel_goal=answer(finding(session_id=session)),
        panel_safety=answer(),
        panel_method=answer(),
        plan_panel=chair([{"from": [1]}]),
    )
    go(rt)
    (point,) = review_q.open_findings(rt.engine, DAY, "plan_panel")
    review_q.ignore(rt.engine, DAY, point["ref"], "plan_panel")
    found = panel_q.outcome(rt.engine, DAY)
    assert found is not None and not found["points"][0]["open"]
    # The same finding again, twice: it stays turned down and is no point any more.
    for key in ("revision-2", "revision-3"):
        use(
            panel_goal=answer(finding(session_id=session)),
            panel_safety=answer(),
            panel_method=answer(),
            plan_panel=chair(summary="Goed zoals het is."),
        )
        assert go(rt, key).status == "done"
        found = panel_q.outcome(rt.engine, DAY)
        assert found is not None and found["points"] == [] and found["verdict"] == "good"
        assert all(f.get("ignored") for f in review_q.open_findings(rt.engine, DAY, "plan_panel"))


def test_asked_again_after_a_failed_chair_the_judges_are_not_paid_twice(rt, use, session):  # noqa: F811
    judges = {
        "panel_goal": answer(finding(session_id=session)),
        "panel_safety": answer(),
        "panel_method": answer(),
    }
    fake = use(**judges, plan_panel=answer(text="geen antwoord"))
    assert go(rt).status == "failed"
    plan_panel.request(rt)
    with rt.engine.connect() as conn:
        (payload,) = conn.execute(select(job.c.payload)).scalars()
    assert payload["run_key"] == "revision-1"
    fake.answers["plan_panel"] = chair([{"from": [1]}])
    assert go(rt).status == "done"
    assert [len(fake.requests[j]) for j in panel_q.JUDGES] == [1, 1, 1]


def test_at_the_monthly_limit_the_chair_waits_and_goes_on_later(rt, use, session, monkeypatch):  # noqa: F811
    fake = use(
        panel_goal=answer(finding(session_id=session)),
        panel_safety=answer(),
        panel_method=answer(),
        plan_panel=chair([{"from": [1]}]),
    )
    judged = lambda: len(fake.requests) == 3  # noqa: E731
    monkeypatch.setattr(runner, "over_budget", lambda *a, **k: judged() and not raised)
    raised: list[bool] = []
    assert go(rt).status == "budget" and "plan_panel" not in fake.requests
    raised.append(True)
    assert go(rt).status == "done"
    assert [len(r) for r in fake.requests.values()] == [1, 1, 1, 1]


def test_the_review_on_a_phone(rt, use, session):  # noqa: F811
    """The closed row says how it stands; open it has the points, who said them and the button,
    which is greyed with its reason while no model is chosen."""
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    use(
        panel_goal=answer(finding(monday=MONDAY)),
        panel_safety=answer(finding(session_id=session, level="look")),
        panel_method=answer(),
        plan_panel=chair(
            [
                {"from": [1], "found": "The long rides stay short.", "fix": "Let them grow."},
                {"from": [2], "found": "A hard day.", "fix": "Move it."},
            ],
            differ=["One asks for more hours, the other does not."],
        ),
    )
    assert go(rt).status == "done"
    shots = os.environ.get("VS_SHOTS")
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def look(name: str) -> None:
            assert page.evaluate(WIDTH) <= PHONE["width"], name
            assert page.evaluate(AXE, ["[data-plan-panel]", AXE_TAGS]) == [], name
            if shots:
                page.locator("[data-plan-panel]").screenshot(path=f"{shots}/{name}.png")

        page.goto(f"{base}/#/planning/builder")
        card = page.locator("[data-panel]")
        card.wait_for(timeout=15000)
        assert not card.evaluate("e => e.open")
        card.locator("summary").click()
        expect(card).to_contain_text("The long rides stay short.")
        expect(card).to_contain_text("Where the judges disagree")
        look("1-outcome")
        card.locator("[data-panel-start]").click()
        expect(card.locator("[data-panel-start]")).to_be_disabled()
        expect(card.locator("[data-panel-status]")).to_contain_text("The judges are looking")
        assert schedule.waiting(rt, "plan_panel")
        look("2-running")
        runner_settings.save(rt, {"tasks": {"plan_panel": {**MODEL, "on": False}}})
        page.reload()
        card.wait_for(timeout=15000)
        card.locator("summary").click()
        expect(card.locator("#panel-why a")).to_have_attribute("href", "#/coach/settings")
        look("3-off")
        assert errors == []
        browser.close()
